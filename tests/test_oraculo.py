import asyncio
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app import main
from app.config import settings


client = TestClient(main.app)


def _sesion() -> None:
    client.cookies.set(settings.session_cookie, "jwt-del-usuario")


def test_accion_oraculo_requiere_cookie() -> None:
    client.cookies.clear()

    response = client.post(
        "/api/oraculo/accion",
        json={
            "event": "integrarse.templo-interior.pilar.activo.in",
            "payload": {},
        },
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Sesión requerida"}


def test_accion_oraculo_limita_eventos() -> None:
    _sesion()

    response = client.post(
        "/api/oraculo/accion",
        json={"event": "integrarse.templo-interior.oraculo.borrar.in", "payload": {}},
    )

    assert response.status_code == 422


def test_accion_oraculo_admite_eventos_de_revelacion() -> None:
    schema = main.AccionOraculoPayload.model_json_schema()
    eventos = set(schema["properties"]["event"]["enum"])

    assert "integrarse.templo-interior.oraculo.pendiente.in" in eventos
    assert "integrarse.templo-interior.oraculo.activar.in" in eventos


def test_accion_oraculo_valida_payloads_de_revelacion() -> None:
    main.AccionOraculoPayload.model_validate(
        {
            "event": "integrarse.templo-interior.oraculo.pendiente.in",
            "payload": {},
        }
    )
    main.AccionOraculoPayload.model_validate(
        {
            "event": "integrarse.templo-interior.oraculo.activar.in",
            "payload": {"consulta_id": "consulta-1"},
        }
    )

    for payload in ({"consulta_id": 1}, {"otra": "consulta-1"}):
        try:
            main.AccionOraculoPayload.model_validate(
                {
                    "event": "integrarse.templo-interior.oraculo.activar.in",
                    "payload": payload,
                }
            )
        except ValueError:
            pass
        else:
            raise AssertionError("El contrato de oraculo.activar debe rechazarse")


def test_accion_oraculo_reenvia_bearer_sin_contexto(
    monkeypatch: Any,
) -> None:
    _sesion()
    recibido: dict[str, Any] = {}
    sobre = {
        "success": True,
        "message": "OK",
        "data": {"activo": None},
    }

    async def fake_authorize(token: str | None) -> None:
        recibido["autorizado"] = token

    async def fake_request(
        method: str,
        path: str,
        *,
        token: str | None = None,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        recibido.update(method=method, path=path, token=token, json=json, params=params)
        return httpx.Response(200, json=sobre)

    monkeypatch.setattr(main, "_authorize", fake_authorize)
    monkeypatch.setattr(main, "_request", fake_request)

    response = client.post(
        "/api/oraculo/accion",
        json={
            "event": "integrarse.templo-interior.pilar.activo.in",
            "payload": {},
            "context": {
                "user_id": "usuario-forjado",
                "tenant_id": "tenant-forjado",
                "role": "Admin",
            },
        },
    )

    assert response.status_code == 200
    assert response.json() == sobre
    assert recibido == {
        "method": "POST",
        "path": "/action",
        "token": "jwt-del-usuario",
        "autorizado": "jwt-del-usuario",
        "json": {
            "event": "integrarse.templo-interior.pilar.activo.in",
            "payload": {},
        },
        "params": None,
    }


def test_accion_oraculo_conserva_codigo_y_json_de_error(
    monkeypatch: Any,
) -> None:
    _sesion()
    error = {
        "success": False,
        "message": "El número debe estar entre 1 y 64",
        "data": None,
        "code": "HEXAGRAMA_INVALIDO",
    }

    async def fake_request(*args: Any, **kwargs: Any) -> httpx.Response:
        return httpx.Response(422, json=error)

    async def fake_authorize(token: str | None) -> None:
        return None

    monkeypatch.setattr(main, "_authorize", fake_authorize)
    monkeypatch.setattr(main, "_request", fake_request)

    response = client.post(
        "/api/oraculo/accion",
        json={
            "event": "integrarse.templo-interior.hexagrama.obtener.in",
            "payload": {"numero": 65},
        },
    )

    assert response.status_code == 422
    assert response.json() == error


def _auth_status(role_name: str | None, *, email_verified: bool = True) -> dict[str, Any]:
    memberships = []
    if role_name:
        memberships.append(
            {
                "tenant_id": "tenant-integrarse",
                "tenant_slug": "InTeGrArSe",
                "role_name": role_name,
            }
        )
    return {
        "email_verified": email_verified,
        "access_approved": bool(memberships),
        "memberships": memberships,
    }


def test_finalize_acepta_cualquier_rol_activo_de_integrarse(
    monkeypatch: Any,
) -> None:
    recibido: dict[str, Any] = {}

    async def fake_request(
        method: str,
        path: str,
        *,
        token: str | None = None,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        recibido.update(method=method, path=path, token=token, json=json)
        return httpx.Response(200, json={"access_token": "jwt-seleccionado"})

    monkeypatch.setattr(main, "_request", fake_request)

    token, status = asyncio.run(
        main._finalize_if_ready("jwt-original", _auth_status("Adeptus Minor"))
    )

    assert token == "jwt-seleccionado"
    assert status["ready"] is True
    assert recibido == {
        "method": "POST",
        "path": "/auth/select-tenant",
        "token": "jwt-original",
        "json": {"tenant_id": "tenant-integrarse"},
    }


def test_capabilities_se_revalidan_con_status(monkeypatch: Any) -> None:
    _sesion()
    llamadas: list[str | None] = []

    async def fake_status(token: str) -> dict[str, Any]:
        llamadas.append(token)
        return _auth_status("Adeptus Minor")

    monkeypatch.setattr(main, "_target_status", fake_status)

    response = client.get("/api/templo-auth/capabilities")

    assert response.status_code == 200
    assert response.json() == {
        "can_consult_oracle": True,
        "can_lift_veil": False,
    }
    assert llamadas == ["jwt-del-usuario"]


def test_capabilities_permiten_velo_a_otro_rol_activo(monkeypatch: Any) -> None:
    _sesion()

    async def fake_status(token: str) -> dict[str, Any]:
        return _auth_status("Adeptus Minor")

    monkeypatch.setattr(main, "_target_status", fake_status)

    assert client.get("/api/templo-auth/capabilities").json() == {
        "can_consult_oracle": True,
        "can_lift_veil": True,
    }
    response = client.post("/api/templo-auth/veil/authorize")
    assert response.status_code == 204
    assert response.content == b""


def test_velo_rechaza_probacionista_y_status_anexa_capabilities(
    monkeypatch: Any,
) -> None:
    _sesion()

    async def fake_target_status(token: str) -> dict[str, Any]:
        return _auth_status("PROBACIONISTA")

    async def fake_finalize(token: str, status: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return token, status

    monkeypatch.setattr(main, "_target_status", fake_target_status)
    monkeypatch.setattr(main, "_finalize_if_ready", fake_finalize)

    response = client.post("/api/templo-auth/veil/authorize")
    status_response = client.get("/api/templo-auth/status")

    assert response.status_code == 403
    assert status_response.status_code == 200
    assert status_response.json()["capabilities"] == {
        "can_consult_oracle": True,
        "can_lift_veil": False,
    }


def test_capabilities_rechazan_membresia_no_autorizada() -> None:
    assert main._capabilities(_auth_status(None)) == {
        "can_consult_oracle": False,
        "can_lift_veil": False,
    }

