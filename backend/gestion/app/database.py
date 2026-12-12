"""Persistance des données des demandes dans PostgreSQL."""
import logging

import psycopg
from psycopg.types.json import Jsonb

from .config import settings

logger = logging.getLogger(__name__)


def save_request(kind: str, params: dict, status_code: int, result_count: int | None = None) -> None:
    """Enregistre une demande. Une panne de la base ne bloque pas la réponse à l'utilisateur."""
    try:
        with psycopg.connect(settings.database_url, connect_timeout=3) as connection:
            connection.execute(
                "INSERT INTO demandes (kind, params, status_code, result_count) VALUES (%s, %s, %s, %s)",
                (kind, Jsonb(params), status_code, result_count),
            )
    except psycopg.Error:
        logger.warning("Demande non enregistrée : base de données indisponible.", exc_info=True)
