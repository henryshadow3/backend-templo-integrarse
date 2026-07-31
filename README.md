# Backend Templo Integrarse

Frontera de autenticación para el Templo Integrarse. Delega identidad,
verificación de correo, solicitudes y membresías a TURING API; conserva el JWT
en una cookie HttpOnly y sirve el recorrido interior y la Cámara He únicamente a miembros
activos y con correo verificado del tenant `integrarse`. El BFF expone las
capacidades revalidadas por TURING API; `Probacionista` puede consultar, pero no
levantar el velo.

## Desarrollo

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8010
pytest
```
