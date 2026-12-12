from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Configuration lue dans les variables d'environnement injectées par Compose."""

    service_name: str = "SciLens Analyse"
    log_level: str = "INFO"


settings = Settings()
