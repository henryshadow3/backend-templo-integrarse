from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    turing_api_url: str = "http://turing-api:8000"
    interior_dist: Path = Path("/app/interior-dist")
    camara_he_dist: Path = Path("/app/camara-he-dist")
    session_cookie: str = "templo_integrarse_session"
    session_max_age: int = 3600
    cookie_secure: bool = True
    intent: str = "integrarse"
    required_role: str = "Probacionista"


settings = Settings()
