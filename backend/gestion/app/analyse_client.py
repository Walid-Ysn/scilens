"""Appel REST vers le service Analyse : HTTPX (délais d'attente) et aiobreaker (circuit breaker)."""
import logging
from datetime import timedelta

import httpx
from aiobreaker import CircuitBreaker, CircuitBreakerError
from fastapi import HTTPException

from .config import settings

logger = logging.getLogger(__name__)

breaker = CircuitBreaker(
    fail_max=settings.breaker_fail_max,
    timeout_duration=timedelta(seconds=settings.breaker_reset_seconds),
)


async def _post_analysis(client: httpx.AsyncClient, payload: dict) -> dict:
    response = await client.post("/analyse", json=payload)
    response.raise_for_status()
    return response.json()


async def request_analysis(client: httpx.AsyncClient, payload: dict) -> dict:
    try:
        return await breaker.call_async(_post_analysis, client, payload)
    except CircuitBreakerError as exc:
        logger.warning("Circuit ouvert vers le service Analyse.")
        raise HTTPException(status_code=503, detail="Le service d’analyse est temporairement indisponible. Réessayez dans quelques instants.") from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Le service d’analyse a mis trop de temps à répondre.") from exc
    except httpx.HTTPError as exc:
        logger.warning("Échec de l'appel au service Analyse : %s", exc)
        raise HTTPException(status_code=502, detail="Le service d’analyse n’a pas pu traiter la demande.") from exc
