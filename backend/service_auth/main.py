from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import asyncpg
import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, EmailStr, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from pwdlib import PasswordHash


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    service_name: str = "service-auth"
    database_url: str = "postgresql://scilens:scilens@postgres:5432/scilens"
    jwt_secret: SecretStr = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = Field(default=30, ge=5, le=1440)


settings = Settings()
password_hasher = PasswordHash.recommended()
db_pool: asyncpg.Pool | None = None
bearer_scheme = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global db_pool
    db_pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    async with db_pool.acquire() as connection:
        await connection.execute("""
            CREATE TABLE IF NOT EXISTS app_users (
                id UUID PRIMARY KEY,
                email VARCHAR(320) NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                disabled BOOLEAN NOT NULL DEFAULT FALSE
            )
        """)
    yield
    if db_pool:
        await db_pool.close()


app = FastAPI(title="SciLens — service d’authentification", version="0.2.0", lifespan=lifespan)
Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


def issue_token(user_id: str, email: str) -> TokenResponse:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    token = jwt.encode(
        {"sub": user_id, "email": email, "iat": datetime.now(timezone.utc), "exp": expires},
        settings.jwt_secret.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    return TokenResponse(access_token=token, expires_in=settings.jwt_expire_minutes * 60)


@app.get("/api/auth/health")
async def health() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.post("/api/auth/register", response_model=TokenResponse, status_code=201)
async def register(body: Credentials) -> TokenResponse:
    if db_pool is None:
        raise HTTPException(status_code=503, detail="Le stockage des comptes est momentanément indisponible.")
    email = str(body.email).strip().lower()
    password_hash = await asyncio.to_thread(password_hasher.hash, body.password)
    user_id = str(uuid4())
    try:
        async with db_pool.acquire() as connection:
            row = await connection.fetchrow(
                "INSERT INTO app_users(id, email, password_hash) VALUES($1,$2,$3) RETURNING id::text, email",
                user_id, email, password_hash,
            )
    except asyncpg.UniqueViolationError as exc:
        raise HTTPException(status_code=409, detail="Un compte existe déjà avec cette adresse e-mail.") from exc
    return issue_token(row["id"], row["email"])


@app.post("/api/auth/login", response_model=TokenResponse)
async def login(body: Credentials) -> TokenResponse:
    if db_pool is None:
        raise HTTPException(status_code=503, detail="Le stockage des comptes est momentanément indisponible.")
    async with db_pool.acquire() as connection:
        row = await connection.fetchrow(
            "SELECT id::text, email, password_hash, disabled FROM app_users WHERE email=$1",
            str(body.email).strip().lower(),
        )
    valid = bool(row and not row["disabled"] and await asyncio.to_thread(password_hasher.verify, body.password, row["password_hash"]))
    if not valid:
        raise HTTPException(status_code=401, detail="Adresse e-mail ou mot de passe incorrect.")
    return issue_token(row["id"], row["email"])


async def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> dict:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Jeton Bearer requis.", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Jeton invalide ou expiré.", headers={"WWW-Authenticate": "Bearer"}) from exc
    return {"id": payload["sub"], "email": payload["email"]}


@app.get("/api/auth/verify")
async def verify_token(user: dict = Depends(current_user)) -> dict:
    return {"valid": True, "user": user}


@app.get("/api/auth/me")
async def me(user: dict = Depends(current_user)) -> dict:
    return user
