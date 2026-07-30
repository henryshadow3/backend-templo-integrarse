# Backend Templo Integrarse

Frontera de autenticación para el Templo Integrarse. Delega identidad,
verificación de correo, solicitudes y membresías a TURING API; conserva el JWT
en una cookie HttpOnly y sirve el recorrido interior y la Cámara He únicamente a miembros
activos del tenant `integrarse` con rol `Probacionista`.

## Desarrollo

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8010
pytest
```
