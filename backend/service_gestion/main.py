from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Literal

import asyncpg
import httpx
from aiobreaker import CircuitBreaker, CircuitBreakerError
from fastapi import FastAPI, Header, HTTPException, Query
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    service_name: str = "service-gestion"
    analysis_service_url: str = "http://service-analyse:8001"
    auth_service_url: str = "http://service-auth:8002"
    auth_required: bool = False
    database_url: str = "postgresql://scilens:scilens@postgres:5432/scilens"
    http_timeout_seconds: float = Field(default=20.0, gt=0, le=60)
    breaker_fail_max: int = Field(default=5, ge=1, le=100)
    breaker_timeout_seconds: float = Field(default=20.0, gt=0, le=300)


settings = Settings()
http_client: httpx.AsyncClient | None = None
db_pool: asyncpg.Pool | None = None
breaker = CircuitBreaker(
    fail_max=settings.breaker_fail_max,
    timeout_duration=timedelta(seconds=settings.breaker_timeout_seconds),
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global http_client, db_pool
    http_client = httpx.AsyncClient(timeout=settings.http_timeout_seconds)
    try:
        db_pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
        async with db_pool.acquire() as connection:
            await connection.execute("""
                CREATE TABLE IF NOT EXISTS search_requests (
                    id BIGSERIAL PRIMARY KEY,
                    query TEXT NOT NULL,
                    domain VARCHAR(40) NOT NULL,
                    year_min SMALLINT NOT NULL,
                    year_max SMALLINT NOT NULL,
                    source VARCHAR(20) NOT NULL,
                    result_limit SMALLINT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
    except Exception:
        # Le service reste disponible en mode dégradé si PostgreSQL n'est pas configuré.
        db_pool = None
    yield
    if http_client:
        await http_client.aclose()
    if db_pool:
        await db_pool.close()


app = FastAPI(title="SciLens — service de gestion", version="0.2.0", lifespan=lifespan)
Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)


async def call_analysis(path: str, *, method: str = "GET", params: dict | None = None, json_body: dict | None = None) -> dict:
    if http_client is None:
        raise HTTPException(status_code=503, detail="Le service d’analyse n’est pas prêt.")

    async def send_request():
        return await http_client.request(method, f"{settings.analysis_service_url.rstrip('/')}{path}", params=params, json=json_body)

    try:
        response = await breaker.call_async(send_request)
        response.raise_for_status()
        return response.json()
    except CircuitBreakerError as exc:
        raise HTTPException(status_code=503, detail="Le service d’analyse est temporairement protégé après plusieurs échecs. Réessayez plus tard.") from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Le service d’analyse n’a pas répondu dans le délai prévu.") from exc
    except httpx.HTTPStatusError as exc:
        try:
            detail = exc.response.json().get("detail", "La requête d’analyse a échoué.")
        except Exception:
            detail = "La requête d’analyse a échoué."
        raise HTTPException(status_code=exc.response.status_code, detail=detail) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Le service d’analyse est momentanément indisponible.") from exc


async def require_auth(authorization: str | None) -> None:
    if not settings.auth_required:
        return
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Connexion requise.", headers={"WWW-Authenticate": "Bearer"})
    if http_client is None:
        raise HTTPException(status_code=503, detail="Le service d’authentification n’est pas prêt.")
    try:
        response = await http_client.get(f"{settings.auth_service_url.rstrip('/')}/api/auth/verify", headers={"Authorization": authorization})
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 401:
            raise HTTPException(status_code=401, detail="Jeton invalide ou expiré.", headers={"WWW-Authenticate": "Bearer"}) from exc
        raise HTTPException(status_code=503, detail="La vérification de connexion a échoué.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Le service d’authentification est momentanément indisponible.") from exc


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok", "service": settings.service_name, "database": "connected" if db_pool else "degraded"}


@app.get("/api/ready")
async def ready() -> dict:
    """Readiness : le service d’analyse doit exposer un bundle ML disponible."""
    payload = await call_analysis("/ready")
    return {**payload, "service": settings.service_name}


@app.get("/api/domains")
async def domains() -> dict:
    return await call_analysis("/api/domains")


@app.get("/api/search")
async def search(
    q: str = Query(min_length=2, max_length=240),
    domain: str = "ai",
    year_min: int = Query(default=2018, ge=1900, le=2035),
    year_max: int = Query(default=2026, ge=1900, le=2035),
    year: int | None = Query(default=None, ge=1900, le=2035),
    open_access_only: bool = False,
    source: Literal["openalex", "crossref"] = "openalex",
    limit: int = Query(default=10, ge=1, le=50),
    authorization: str | None = Header(default=None),
) -> dict:
    await require_auth(authorization)
    if year_min > year_max:
        raise HTTPException(status_code=422, detail="L’année minimale doit être inférieure ou égale à l’année maximale.")
    if year is not None:
        year_min = year_max = year
    params = {
        "q": q.strip(), "domain": domain, "year_min": year_min, "year_max": year_max,
        "source": source, "limit": limit, "open_access_only": open_access_only,
    }
    if year is not None:
        params["year"] = year
    if db_pool:
        try:
            async with db_pool.acquire() as connection:
                await connection.execute(
                    "INSERT INTO search_requests(query, domain, year_min, year_max, source, result_limit) VALUES($1,$2,$3,$4,$5,$6)",
                    q.strip(), domain, year_min, year_max, source, limit,
                )
        except Exception:
            pass
    return await call_analysis("/api/search", params=params)


class SummaryRequest(BaseModel):
    articles: list[dict] = Field(min_length=1, max_length=50)
    mode: Literal["individual", "synthesis", "trends"] = "individual"
    query: str | None = Field(default=None, max_length=240)
    lang: Literal["en", "fr"] = "en"


@app.post("/api/summarize")
async def summarize(body: SummaryRequest, authorization: str | None = Header(default=None)) -> dict:
    await require_auth(authorization)
    return await call_analysis("/api/summarize", method="POST", json_body=body.model_dump())


class OutlookRequest(BaseModel):
    query: str = Field(min_length=2, max_length=240)
    articles: list[dict] = Field(default_factory=list, max_length=50)
    lang: Literal["en", "fr"] = "en"


@app.post("/api/outlook")
async def outlook(body: OutlookRequest, authorization: str | None = Header(default=None)) -> dict:
    await require_auth(authorization)
    query = body.query.strip()
    if len(query) < 2:
        raise HTTPException(status_code=422, detail="Saisissez au moins deux caractères.")
    return await call_analysis("/api/outlook", method="POST", json_body={"query": query, "articles": body.articles, "lang": body.lang})


class TranslateRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=100)
    source: Literal["en", "fr"] = "en"
    target: Literal["fr", "en"] = "fr"


@app.post("/api/translate")
async def translate(body: TranslateRequest, authorization: str | None = Header(default=None)) -> dict:
    await require_auth(authorization)
    return await call_analysis("/api/translate", method="POST", json_body=body.model_dump())


class ForecastRequest(BaseModel):
    query: str = Field(min_length=2, max_length=240)


@app.post("/api/forecast")
async def forecast(body: ForecastRequest, authorization: str | None = Header(default=None)) -> dict:
    await require_auth(authorization)
    query = body.query.strip()
    if len(query) < 2:
        raise HTTPException(status_code=422, detail="Saisissez au moins deux caractères.")
    return await call_analysis("/api/forecast", method="POST", json_body={"query": query})
