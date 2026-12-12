"""Service Analyse : interne, appelé uniquement par le service Gestion."""
import logging
import socket

from fastapi import FastAPI
from pydantic import BaseModel, Field

from .analysis import analyse
from .config import settings

logging.basicConfig(level=settings.log_level)

app = FastAPI(title=settings.service_name, version="0.1.0")


class AnalysisRequest(BaseModel):
    results: list[dict] = Field(max_length=200)
    year_min: int
    year_max: int
    require_pdf: bool = True
    limit: int = Field(default=10, ge=1, le=50)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": settings.service_name, "instance": socket.gethostname()}


@app.post("/analyse")
def analyse_publications(body: AnalysisRequest) -> dict:
    return analyse(body.results, body.year_min, body.year_max, body.require_pdf, body.limit)
