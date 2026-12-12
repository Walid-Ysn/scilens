from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Configuration lue dans les variables d'environnement injectées par Compose."""

    service_name: str = "SciLens API"
    log_level: str = "INFO"
    database_url: str = "postgresql://scilens:scilens@postgres:5432/scilens"
    # "analyse" est résolu par le DNS interne de Docker Compose.
    analyse_url: str = "http://analyse:8000"
    analyse_timeout_seconds: float = 10.0
    breaker_fail_max: int = 3
    breaker_reset_seconds: int = 30


settings = Settings()
