"""Service Gestion : point d'entrée métier exposé derrière Traefik."""
from __future__ import annotations

import logging
import socket
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from .analyse_client import request_analysis
from .config import settings
from .database import save_request
from .sources import search_crossref, search_openalex

logging.basicConfig(level=settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(base_url=settings.analyse_url, timeout=settings.analyse_timeout_seconds) as client:
        app.state.analyse_client = client
        yield


app = FastAPI(title=settings.service_name, version="0.1.0", description="Recherche de publications scientifiques en PDF.", lifespan=lifespan)

DOMAINS = {
    "ai": "Intelligence artificielle",
    "medicine": "Médecine",
    "computer_science": "Informatique",
    "biology": "Biologie",
    "engineering": "Ingénierie",
    "social_sciences": "Sciences sociales",
    "other": "Toutes disciplines",
}


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": settings.service_name, "version": "0.1.0", "instance": socket.gethostname()}


@app.get("/api/domains")
def domains() -> dict:
    return {"domains": DOMAINS}


@app.get("/api/search")
async def search(
    request: Request,
    q: str = Query(min_length=2, max_length=240),
    domain: str = "ai",
    year_min: int = Query(default=2018, ge=1900, le=2035),
    year_max: int = Query(default=2026, ge=1900, le=2035),
    source: Literal["openalex", "crossref"] = "openalex",
    limit: int = Query(default=10, ge=1, le=50),
) -> dict:
    if year_min > year_max:
        raise HTTPException(status_code=422, detail="L’année minimale doit être inférieure ou égale à l’année maximale.")
    if domain not in DOMAINS:
        raise HTTPException(status_code=422, detail="Domaine inconnu.")
    search_query = q.strip()
    if not search_query:
        raise HTTPException(status_code=422, detail="Saisissez un sujet ou des mots-clés.")
    params = {"q": search_query, "domain": domain, "year_min": year_min, "year_max": year_max, "source": source, "limit": limit}
    fetch = search_openalex if source == "openalex" else search_crossref
    try:
        results = await run_in_threadpool(fetch, search_query, year_min, year_max)
        analysis = await request_analysis(request.app.state.analyse_client, {
            "results": results, "year_min": year_min, "year_max": year_max,
            "require_pdf": source == "openalex", "limit": limit,
        })
    except HTTPException as exc:
        await run_in_threadpool(save_request, "search", params, exc.status_code)
        raise
    await run_in_threadpool(save_request, "search", params, 200, len(analysis["results"]))
    return {"query": search_query, "domain": domain, "source": source, "total": analysis["total"], "limit": limit, "results": analysis["results"]}
