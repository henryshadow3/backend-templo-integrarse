from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import Cookie, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from .config import settings


app = FastAPI(title="Backend Templo Integrarse", docs_url=None, redoc_url=None)


class LoginPayload(BaseModel):
    email: EmailStr
    password: str


class RegisterPayload(LoginPayload):
    firstName: str
    lastName: str


class CodePayload(BaseModel):
    code: str


EventoOraculo = Literal[
    "integrarse.templo-interior.oraculo.consultar.in",
    "integrarse.templo-interior.oraculo.historial.in",
    "integrarse.templo-interior.oraculo.pendiente.in",
    "integrarse.templo-interior.hexagrama.obtener.in",
    "integrarse.templo-interior.pilar.activo.in",
    "integrarse.templo-interior.oraculo.activar.in",
]


class AccionOraculoPayload(BaseModel):
    """Única forma aceptada desde el navegador; el contexto nunca cruza el BFF."""

    model_config = ConfigDict(extra="ignore")

    event: EventoOraculo
    payload: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_revelation_events(self) -> "AccionOraculoPayload":
        if (
            self.event == "integrarse.templo-interior.oraculo.pendiente.in"
            and self.payload
        ):
            raise ValueError("oraculo.pendiente no acepta payload")
        if self.event == "integrarse.templo-interior.oraculo.activar.in":
            if set(self.payload) != {"consulta_id"} or not isinstance(
                self.payload.get("consulta_id"), str
            ):
                raise ValueError(
                    "oraculo.activar requiere payload con consulta_id de tipo string"
                )
        return self


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _set_session(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.session_cookie,
        value=token,
        max_age=settings.session_max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


def _clear_session(response: Response) -> None:
    response.delete_cookie(
        key=settings.session_cookie,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


async def _request(
    method: str,
    path: str,
    *,
    token: str | None = None,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> httpx.Response:
    headers = _auth_headers(token) if token else {}
    async with httpx.AsyncClient(base_url=settings.turing_api_url, timeout=15.0) as client:
        try:
            return await client.request(method, path, headers=headers, json=json, params=params)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="TURING API no está disponible") from exc


def _json_or_error(upstream: httpx.Response) -> dict[str, Any]:
    try:
        data = upstream.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Respuesta inválida de TURING API") from exc
    if upstream.is_error:
        raise HTTPException(
            status_code=upstream.status_code,
            detail=data.get("detail", "Error de autenticación"),
        )
    return data


def _integrarse_membership(status: dict[str, Any]) -> dict[str, Any] | None:
    """`/auth/status` devuelve únicamente membresías activas de TURING."""
    return next(
        (
            item
            for item in status.get("memberships", [])
            if item.get("tenant_slug", "").casefold() == settings.intent.casefold()
        ),
        None,
    )


async def _target_status(token: str) -> dict[str, Any]:
    upstream = await _request(
        "GET",
        "/auth/status",
        token=token,
        params={"intent": settings.intent},
    )
    return _json_or_error(upstream)


async def _finalize_if_ready(token: str, status: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if not status.get("email_verified") or not status.get("access_approved"):
        return token, status

    membership = _integrarse_membership(status)
    if not membership:
        raise HTTPException(status_code=403, detail="La membresía de Integrarse no es válida")

    upstream = await _request(
        "POST",
        "/auth/select-tenant",
        token=token,
        json={"tenant_id": membership["tenant_id"]},
    )
    selected = _json_or_error(upstream)
    status = {**status, "ready": True, "redirect_to": "/interior/"}
    return selected["access_token"], status


def _session_required(token: str | None) -> str:
    if not token:
        raise HTTPException(status_code=401, detail="Sesión requerida")
    return token


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/templo-auth/login")
async def login(payload: LoginPayload, response: Response) -> dict[str, Any]:
    upstream = await _request("POST", "/auth/login", json=payload.model_dump(mode="json"))
    data = _json_or_error(upstream)
    token = data["access_token"]

    status = await _target_status(token)
    if not status.get("access_approved") and not status.get("has_pending_request"):
        requested = await _request(
            "POST",
            "/auth/request-access",
            token=token,
            json={"intent": settings.intent},
        )
        _json_or_error(requested)
        status = await _target_status(token)

    token, status = await _finalize_if_ready(token, status)
    _set_session(response, token)
    return {"user": data.get("user"), **status}


@app.post("/api/templo-auth/register")
async def register(payload: RegisterPayload, response: Response) -> dict[str, Any]:
    body = {**payload.model_dump(mode="json"), "intent": settings.intent}
    upstream = await _request("POST", "/auth/register", json=body)
    data = _json_or_error(upstream)
    token = data["access_token"]
    _set_session(response, token)
    status = await _target_status(token)
    return {"user": data.get("user"), **status, "ready": False}


@app.post("/api/templo-auth/verify-email")
async def verify_email(
    payload: CodePayload,
    response: Response,
    token: str | None = Cookie(default=None, alias=settings.session_cookie),
) -> dict[str, Any]:
    current = _session_required(token)
    upstream = await _request(
        "POST",
        "/auth/verify-email",
        token=current,
        json=payload.model_dump(),
    )
    _json_or_error(upstream)
    status = await _target_status(current)
    current, status = await _finalize_if_ready(current, status)
    _set_session(response, current)
    return status


@app.post("/api/templo-auth/resend")
async def resend(
    token: str | None = Cookie(default=None, alias=settings.session_cookie),
) -> dict[str, Any]:
    current = _session_required(token)
    upstream = await _request(
        "POST",
        "/auth/resend-verification",
        token=current,
        json={"intent": settings.intent},
    )
    return _json_or_error(upstream)


@app.get("/api/templo-auth/status")
async def status(
    response: Response,
    token: str | None = Cookie(default=None, alias=settings.session_cookie),
) -> dict[str, Any]:
    current = _session_required(token)
    current_status = await _target_status(current)
    current, current_status = await _finalize_if_ready(current, current_status)
    _set_session(response, current)
    return {**current_status, "capabilities": _capabilities(current_status)}


@app.post("/api/templo-auth/logout")
async def logout(response: Response) -> dict[str, bool]:
    _clear_session(response)
    return {"ok": True}


def _capabilities(status: dict[str, Any]) -> dict[str, bool]:
    membership = _integrarse_membership(status)
    member = bool(status.get("email_verified") and status.get("access_approved") and membership)
    role = str(membership.get("role_name", "")) if membership else ""
    return {
        "can_consult_oracle": member,
        "can_lift_veil": member and role.casefold() != settings.required_role.casefold(),
    }


async def _authorize(token: str | None) -> dict[str, Any]:
    status = await _target_status(_session_required(token))
    membership = _integrarse_membership(status)
    if not status.get("email_verified") or not status.get("access_approved") or not membership:
        raise HTTPException(status_code=403, detail="Acceso al interior no autorizado")
    return membership


@app.get("/api/templo-auth/authorize", status_code=204)
async def authorize(
    token: str | None = Cookie(default=None, alias=settings.session_cookie),
) -> Response:
    await _authorize(token)
    return Response(status_code=204)


@app.get("/api/templo-auth/capabilities")
async def capabilities(
    token: str | None = Cookie(default=None, alias=settings.session_cookie),
) -> dict[str, bool]:
    return _capabilities(await _target_status(_session_required(token)))


@app.post("/api/templo-auth/veil/authorize", status_code=204)
async def authorize_veil(
    token: str | None = Cookie(default=None, alias=settings.session_cookie),
) -> Response:
    membership = await _authorize(token)
    if str(membership.get("role_name", "")).casefold() == settings.required_role.casefold():
        raise HTTPException(status_code=403, detail="Tu grado no permite levantar el velo")
    return Response(status_code=204)


@app.post("/api/oraculo/accion")
async def accion_oraculo(
    accion: AccionOraculoPayload,
    token: str | None = Cookie(default=None, alias=settings.session_cookie),
) -> JSONResponse:
    current = _session_required(token)
    await _authorize(current)
    upstream = await _request(
        "POST",
        "/action",
        token=current,
        json={"event": accion.event, "payload": accion.payload},
    )
    try:
        data = upstream.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Respuesta inválida de TURING API") from exc

    # /action ya devuelve el sobre de TURING. También sus errores son parte
    # del contrato, por lo que no pasan por _json_or_error ni se reescriben.
    return JSONResponse(status_code=upstream.status_code, content=data)


def _protected_asset(root_setting: Path, asset_path: str) -> Response:
    root = root_setting.resolve()
    relative = asset_path or "index.html"
    target = (root / relative).resolve()
    if root not in target.parents and target != root:
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    if target.is_dir():
        target = target / "index.html"
    if not target.is_file():
        fallback = root / "index.html"
        if "." not in Path(relative).name and fallback.is_file():
            target = fallback
        else:
            raise HTTPException(status_code=404, detail="Archivo no encontrado")
    return FileResponse(target)


@app.get("/interior/{asset_path:path}")
async def interior(
    asset_path: str,
    token: str | None = Cookie(default=None, alias=settings.session_cookie),
) -> Response:
    await _authorize(token)
    return _protected_asset(settings.interior_dist, asset_path)


@app.get("/camara-he/{asset_path:path}")
async def camara_he(
    asset_path: str,
    token: str | None = Cookie(default=None, alias=settings.session_cookie),
) -> Response:
    await _authorize(token)
    return _protected_asset(settings.camara_he_dist, asset_path)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
