from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter
from collections import defaultdict
from math import exp, log, sqrt
from typing import Literal

import mlflow
from fastapi import FastAPI, HTTPException, Query
from mlflow.entities import SpanType
from langdetect import DetectorFactory, LangDetectException, detect_langs
from prometheus_client import Counter as PrometheusCounter, Histogram
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DetectorFactory.seed = 0

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    service_name: str = "service-analyse"
    openalex_api_url: str = "https://api.openalex.org/works"
    crossref_api_url: str = "https://api.crossref.org/works"
    source_timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    forecast_bundle_path: Path = Path(__file__).resolve().parents[1] / "models" / "forecast_bundle.json"
    forecast_prediction_db: Path = Path(__file__).resolve().parents[2] / "data" / "predictions" / "forecast.db"
    openalex_api_key: str | None = None
    mlflow_tracking_uri: str = "http://localhost:5000"
    mlflow_experiment_name: str = "scilens-annual-forecast"


settings = Settings()
logger = logging.getLogger(__name__)
tracing_enabled = False


class _NoopSpan:
    def set_inputs(self, *args, **kwargs) -> None:
        return None

    def set_outputs(self, *args, **kwargs) -> None:
        return None


@contextmanager
def trace_span(name: str, span_type: str):
    if not tracing_enabled:
        yield _NoopSpan()
        return
    with mlflow.start_span(name=name, span_type=span_type) as span:
        yield span


@asynccontextmanager
async def lifespan(_: FastAPI):
    global tracing_enabled
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.autolog()
    try:
        mlflow.set_experiment(experiment_name=settings.mlflow_experiment_name)
    except Exception:
        logger.warning(
            "MLflow indisponible au démarrage (%s, expérience %s) ; les traces seront exportées dès que possible.",
            settings.mlflow_tracking_uri,
            settings.mlflow_experiment_name,
        )
    tracing_enabled = True
    yield
    mlflow.flush_trace_async_logging()


app = FastAPI(
    title=f"SciLens — {settings.service_name}",
    version="0.2.0",
    description="Recherche scientifique et synthèses bibliographiques.",
    lifespan=lifespan,
)
Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

FORECAST_REQUESTS = PrometheusCounter(
    "scilens_forecast_requests_total",
    "Requêtes de prévision traitées par le service d’analyse.",
    ["model", "mode", "result"],
)
FORECAST_LATENCY = Histogram(
    "scilens_forecast_duration_seconds",
    "Durée du calcul de prévision dans le service d’analyse.",
    ["mode"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

DOMAINS = {
    "ai": "Intelligence artificielle",
    "medicine": "Médecine",
    "computer_science": "Informatique",
    "biology": "Biologie",
    "engineering": "Ingénierie",
    "social_sciences": "Sciences sociales",
    "other": "Toutes disciplines",
}
STOPWORDS = set("the and for with from this that into using based study studies article research results method methods we our their they these those are was were have has can may show shows found findings about between among through over under than then also not but les des une dans pour avec par sur aux cette cet ces qui que est sont leur leurs cette étude études résultats résultat méthode méthodes nous notre leurs été entre dans comme plus moins selon ainsi aussi peut peuvent article articles recherche de du la le un une et en au aux d l".split())


def fetch_json(url: str, attempts: int = 1) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "SciLensMVP/0.1 (educational literature search)"})
    for attempt in range(attempts):
        retry = attempt + 1 < attempts
        try:
            with urllib.request.urlopen(request, timeout=settings.source_timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if retry and exc.code in {429, 503}:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise HTTPException(status_code=502, detail=f"La source documentaire a répondu avec le code {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            if retry:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise HTTPException(status_code=502, detail="La source est momentanément indisponible. Réessayez dans quelques instants.") from exc


def detect_article_language(title: str, abstract: str) -> str | None:
    """Classify the article text locally; provider language metadata can be wrong or missing."""
    text = clean_markup(f"{title or ''}. {abstract or ''}")
    if len(re.findall(r"[A-Za-zÀ-ÿ]", text)) < 60:
        return None
    try:
        candidate = detect_langs(text)[0]
    except (LangDetectException, IndexError):
        return None
    if candidate.prob < 0.80 or candidate.lang not in {"en", "fr"}:
        return None
    return candidate.lang


def reconstruct_abstract(inverted: dict | None) -> str:
    if not inverted:
        return ""
    positions: dict[int, str] = {}
    for word, indexes in inverted.items():
        for index in indexes:
            positions[index] = word
    return " ".join(positions[index] for index in sorted(positions))


def authors_openalex(authorships: list[dict] | None) -> list[str]:
    return [a.get("author", {}).get("display_name", "") for a in (authorships or []) if a.get("author", {}).get("display_name")][:8]


def search_openalex(
    query: str,
    year_min: int | None = None,
    year_max: int | None = None,
    *,
    limit: int = 50,
    year: int | None = None,
    open_access_only: bool = False,
    attempts: int = 3,
) -> list[dict]:
    filters = []
    if year is not None:
        filters.append(f"publication_year:{int(year)}")
    elif year_min is not None and year_max is not None:
        filters.append(f"from_publication_date:{int(year_min)}-01-01,to_publication_date:{int(year_max)}-12-31")
    filters.append("language:en|fr")
    if open_access_only:
        filters.append("is_oa:true")
    params = urllib.parse.urlencode({
        "search": query,
        "filter": ",".join(filters),
        "per_page": max(1, min(int(limit), 200)),
        "sort": "relevance_score:desc",
    })
    payload = fetch_json(f"{settings.openalex_api_url}?{params}", attempts=attempts)
    output = []
    for item in payload.get("results", []):
        locations = item.get("locations") or []
        location = item.get("primary_location") or {}
        source = (location.get("source") or {}).get("display_name") or "OpenAlex"
        best_oa = next((loc for loc in locations if loc.get("is_oa") and (loc.get("pdf_url") or loc.get("landing_page_url"))), None)
        doi = item.get("doi") or ""
        title = item.get("title") or "Titre indisponible"
        abstract = reconstruct_abstract(item.get("abstract_inverted_index")) or None
        language = detect_article_language(title, abstract or "")
        output.append({
            "id": item.get("id", ""), "doi": doi, "title": title,
            "authors": authors_openalex(item.get("authorships")), "year": item.get("publication_year"),
            "abstract": abstract, "source": source, "provider": "OpenAlex",
            "url": (best_oa or {}).get("landing_page_url") or doi or item.get("id"),
            "pdf_url": (best_oa or {}).get("pdf_url"), "is_open_access": bool((item.get("open_access") or {}).get("is_oa")),
            "cited_by_count": item.get("cited_by_count", 0), "type": item.get("type", "publication"),
            "language": language,
        })
    return output


def clean_markup(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def search_crossref(query: str, year_min: int, year_max: int) -> list[dict]:
    params = urllib.parse.urlencode({
        "query.bibliographic": query,
        "filter": f"from-pub-date:{year_min}-01-01,until-pub-date:{year_max}-12-31",
        "rows": 50,
        "select": "DOI,title,author,published,container-title,abstract,URL,type",
    })
    payload = fetch_json(f"{settings.crossref_api_url}?{params}")
    output = []
    for item in payload.get("message", {}).get("items", []):
        date_parts = (item.get("published") or {}).get("date-parts") or [[]]
        year = date_parts[0][0] if date_parts and date_parts[0] else None
        names = []
        for author in item.get("author", [])[:8]:
            name = " ".join(filter(None, [author.get("given"), author.get("family")])).strip()
            if name:
                names.append(name)
        doi = item.get("DOI", "")
        title = (item.get("title") or ["Titre indisponible"])[0]
        abstract = clean_markup(item.get("abstract", ""))
        language = detect_article_language(title, abstract)
        output.append({
            "id": doi or item.get("URL", ""), "doi": f"https://doi.org/{doi}" if doi else "",
            "title": title, "authors": names, "year": year,
            "abstract": abstract,
            "source": (item.get("container-title") or ["Crossref"])[0], "provider": "Crossref",
            "url": item.get("URL") or (f"https://doi.org/{doi}" if doi else ""), "pdf_url": None,
            "is_open_access": False, "cited_by_count": 0, "type": item.get("type", "publication"),
            "language": language,
        })
    return output


def _compact_documents(documents: list[dict]) -> list[dict]:
    """Keep bibliographic metadata in traces and leave abstracts out of span payloads."""
    fields = ("id", "doi", "title", "year", "language", "provider", "cited_by_count")
    return [{field: document.get(field) for field in fields} for document in documents]


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "SciLens API", "version": "0.2.0"}


@app.get("/api/domains")
def domains() -> dict:
    return {"domains": DOMAINS}


@app.get("/api/search")
def search(
    q: str = Query(min_length=2, max_length=240),
    domain: str = "ai",
    year_min: int = Query(default=2018, ge=1900, le=2035),
    year_max: int = Query(default=2026, ge=1900, le=2035),
    year: int | None = Query(default=None, ge=1900, le=2035),
    open_access_only: bool = False,
    source: Literal["openalex", "crossref"] = "openalex",
    limit: int = Query(default=10, ge=1, le=50),
) -> dict:
    if year_min > year_max:
        raise HTTPException(status_code=422, detail="L’année minimale doit être inférieure ou égale à l’année maximale.")
    if year is not None:
        year_min = year_max = year
    if domain not in DOMAINS:
        raise HTTPException(status_code=422, detail="Domaine inconnu.")
    search_query = q.strip()
    if not search_query:
        raise HTTPException(status_code=422, detail="Saisissez un sujet ou des mots-clés.")
    with trace_span("search", SpanType.CHAIN) as span:
        span.set_inputs({
            "query": search_query, "domain": domain, "source": source,
            "year_min": year_min, "year_max": year_max, "limit": limit,
            "open_access_only": open_access_only,
        })
        if source == "openalex":
            with trace_span("openalex_search", SpanType.RETRIEVER) as retrieval:
                retrieval.set_inputs({
                    "query": search_query, "year_min": year_min, "year_max": year_max,
                    "year": year, "limit": limit, "open_access_only": open_access_only,
                })
                results = search_openalex(
                    search_query, year_min, year_max, limit=limit, year=year, open_access_only=open_access_only,
                )
                retrieval.set_outputs({"total": len(results), "documents": _compact_documents(results)})
        else:
            with trace_span("crossref_search", SpanType.RETRIEVER) as retrieval:
                retrieval.set_inputs({"query": search_query, "year_min": year_min, "year_max": year_max})
                results = search_crossref(search_query, year_min, year_max)
                retrieval.set_outputs({"total": len(results), "documents": _compact_documents(results)})
        results = [r for r in results if r.get("language") in {"en", "fr"} and (r.get("year") is None or year_min <= int(r["year"]) <= year_max)]
        seen = set()
        unique = []
        for result in results:
            key = (result.get("doi") or result.get("title", "").lower()).rstrip("/").lower()
            if key and key not in seen:
                seen.add(key)
                unique.append(result)
        payload = {"query": search_query, "domain": domain, "source": source, "total": len(unique), "limit": limit, "results": unique[:limit]}
        span.set_outputs({"query": search_query, "total": payload["total"], "documents": _compact_documents(payload["results"])})
        return payload


class ForecastRequest(BaseModel):
    query: str = Field(min_length=2, max_length=240)


def _normalize_query(value: str) -> str:
    return " ".join(value.split()).casefold()


_FORECAST_DB_ATTEMPTS = 3
_FORECAST_DB_RETRY_DELAY_SECONDS = 0.15


def _record_forecast_prediction(payload: dict, latency_seconds: float) -> None:
    """Journaliser la prévision avec une reprise courte et un log de l’erreur réelle."""
    for attempt in range(1, _FORECAST_DB_ATTEMPTS + 1):
        try:
            path = Path(settings.forecast_prediction_db)
            path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(path, timeout=5) as connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS forecast_predictions (
                        request_id TEXT PRIMARY KEY,
                        created_at_utc TEXT NOT NULL,
                        query TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        model_name TEXT NOT NULL,
                        model_version TEXT NOT NULL,
                        source_run_id TEXT,
                        forecast_json TEXT NOT NULL,
                        training_json TEXT NOT NULL,
                        latency_ms REAL
                    )
                """)
                connection.execute(
                    "INSERT INTO forecast_predictions(request_id, created_at_utc, query, mode, "
                    "model_name, model_version, source_run_id, forecast_json, training_json, latency_ms) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        payload["request_id"],
                        datetime.now(timezone.utc).isoformat(),
                        payload["query"],
                        payload["mode"],
                        payload["model"],
                        payload["model_version"],
                        payload.get("source_run_id"),
                        json.dumps(payload["forecast"], ensure_ascii=False),
                        json.dumps(payload["training"], ensure_ascii=False),
                        round(latency_seconds * 1000.0, 3),
                    ),
                )
            return
        except Exception as exc:
            retryable = isinstance(exc, (sqlite3.OperationalError, OSError))
            if retryable and attempt < _FORECAST_DB_ATTEMPTS:
                delay = _FORECAST_DB_RETRY_DELAY_SECONDS * attempt
                logger.warning(
                    "Journalisation SQLite de la prédiction échouée (tentative %d/%d) : %s: %s ; "
                    "nouvelle tentative dans %.2f s.",
                    attempt, _FORECAST_DB_ATTEMPTS, type(exc).__name__, exc, delay,
                    exc_info=True,
                )
                time.sleep(delay)
                continue
            logger.error(
                "Journalisation SQLite de la prédiction impossible après %d tentative(s) : %s: %s ; "
                "la réponse est conservée.",
                attempt, type(exc).__name__, exc, exc_info=True,
            )
            return


@app.get("/ready")
def ready() -> dict:
    """Vérifier que le bundle figé est disponible et identifier sa version."""
    try:
        bundle = load_forecast_bundle()
        training = bundle.get("training") or {}
        model = str(bundle.get("model_name") or "inconnu")
        version = str(
            bundle.get("model_version")
            or bundle.get("run_id")
            or bundle.get("created_at_utc")
            or "inconnue"
        )
        return {
            "ready": True,
            "model": model,
            "model_version": version,
            "training_query": training.get("query"),
        }
    except HTTPException as exc:
        raise HTTPException(status_code=503, detail="Modèle de prévision indisponible.") from exc


def fetch_openalex_yearly_counts(query: str, year_min: int, year_max: int) -> list[tuple[int, int]]:
    """Return yearly OpenAlex counts for any query, one entry per year with zeros filled."""
    params: dict[str, str | int] = {
        "search": query,
        "filter": f"publication_year:{year_min}-{year_max},language:en|fr",
        "group_by": "publication_year",
        "per_page": 200,
    }
    if settings.openalex_api_key:
        params["api_key"] = settings.openalex_api_key
    payload = fetch_json(f"{settings.openalex_api_url}?{urllib.parse.urlencode(params)}", attempts=3)
    grouped = payload.get("group_by") if isinstance(payload, dict) else None
    if not isinstance(grouped, list):
        raise HTTPException(status_code=502, detail="Réponse OpenAlex inattendue : comptages annuels absents.")
    counts = {year: 0 for year in range(year_min, year_max + 1)}
    for bucket in grouped:
        try:
            year = int(bucket["key"])
            count = int(bucket["count"])
        except (KeyError, TypeError, ValueError):
            continue
        if year in counts and count >= 0:
            counts[year] = count
    return [(year, counts[year]) for year in sorted(counts)]


def fit_frozen_model(kind: str, years: list[int], counts: list[int]) -> dict:
    """Fit the bundle model family on an annual count series, without sklearn."""
    n = len(years)
    mean_x = sum(years) / n
    mean_y = sum(counts) / n
    if kind == "last_value":
        return {"type": "last_value", "constant": float(counts[-1])}
    if kind == "linear_ols":
        denom = sum((x - mean_x) ** 2 for x in years)
        coef = sum((x - mean_x) * (y - mean_y) for x, y in zip(years, counts)) / denom if denom else 0.0
        return {"type": "linear_ols", "coef": coef, "intercept": mean_y - coef * mean_x}
    if kind == "poisson_regressor":
        scale = sqrt(sum((x - mean_x) ** 2 for x in years) / n) or 1.0
        z = [(x - mean_x) / scale for x in years]
        intercept = log(max(mean_y, 1e-6))
        coef = 0.0
        alpha = 0.1
        for _ in range(1000):
            g0 = g1 = h00 = h01 = h11 = 0.0
            for zi, yi in zip(z, counts):
                mu = exp(max(-50.0, min(50.0, intercept + coef * zi)))
                g0 += mu - yi
                g1 += (mu - yi) * zi
                h00 += mu
                h01 += mu * zi
                h11 += mu * zi * zi
            g1 += alpha * coef
            h11 += alpha
            det = h00 * h11 - h01 * h01
            if det <= 1e-12:
                break
            step0 = (h11 * g0 - h01 * g1) / det
            step1 = (-h01 * g0 + h00 * g1) / det
            intercept -= step0
            coef -= step1
            if abs(step0) + abs(step1) < 1e-9:
                break
        return {"type": "poisson_regressor", "scaler_mean": mean_x, "scaler_scale": scale, "coef": coef, "intercept": intercept}
    raise ValueError(f"Type de modèle figé inconnu : {kind}")


def predict_from_frozen_bundle(bundle: dict, year: int) -> float:
    """Compute an annual count from a frozen JSON bundle without sklearn."""
    model = bundle.get("model") or {}
    kind = model.get("type")
    if kind == "last_value":
        value = float(model["constant"])
    elif kind == "linear_ols":
        value = float(model["coef"]) * year + float(model["intercept"])
    elif kind == "poisson_regressor":
        scaled = (year - float(model["scaler_mean"])) / float(model["scaler_scale"])
        value = exp(float(model["intercept"]) + float(model["coef"]) * scaled)
    else:
        raise ValueError(f"Type de modèle figé inconnu : {kind}")
    return max(0.0, value)


def load_forecast_bundle() -> dict:
    path = Path(settings.forecast_bundle_path)
    if not path.is_file():
        raise HTTPException(status_code=503, detail="Aucun bundle ML figé n’est disponible. Générez-le avec ml_pipeline.promote_model avant le démarrage du service.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail="Le bundle ML figé est illisible.") from exc


MODEL_LABELS = {
    "last_value": "dernière valeur observée",
    "linear_ols": "régression linéaire",
    "poisson_regressor": "régression de Poisson",
}


@app.post("/api/forecast")
def forecast(body: ForecastRequest) -> dict:
    started = time.perf_counter()
    try:
        with trace_span("forecast", SpanType.CHAIN) as span:
            span.set_inputs({"query": body.query.strip()})
            payload = _forecast(body)
            span.set_outputs(payload)
        latency = time.perf_counter() - started
        FORECAST_REQUESTS.labels(model=payload["model"], mode=payload["mode"], result="success").inc()
        FORECAST_LATENCY.labels(mode=payload["mode"]).observe(latency)
        _record_forecast_prediction(payload, latency)
        return payload
    except HTTPException as exc:
        FORECAST_REQUESTS.labels(model="unknown", mode="unknown", result=f"http_{exc.status_code}").inc()
        raise
    except Exception:
        FORECAST_REQUESTS.labels(model="unknown", mode="unknown", result="error").inc()
        raise


def _forecast(body: ForecastRequest) -> dict:
    query = body.query.strip()
    bundle = load_forecast_bundle()
    training = bundle.get("training") or {}
    trained_query = str(training.get("query") or "")
    frozen_model = bundle.get("model") or {}
    model = str(bundle.get("model_name") or frozen_model.get("type") or "inconnu")
    kind = str(frozen_model.get("type") or model)
    horizon = max(1, int(training.get("horizon", 3)))
    warning = str(bundle.get("warning") or "Extrapolation indicative, sans intervalle d’incertitude.")
    if _normalize_query(query) == _normalize_query(trained_query):
        try:
            last_year = int(training["year_max"])
            rows = [
                {"year": year, "predicted_count": round(predict_from_frozen_bundle(bundle, year), 1)}
                for year in range(last_year + 1, last_year + horizon + 1)
            ]
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise HTTPException(status_code=503, detail="Le bundle ML figé est incomplet ou invalide.") from exc
        basis = (
            f"Prédiction issue du bundle ML figé « {model} » ({MODEL_LABELS.get(model, model)}), "
            f"entraîné sur la requête « {trained_query} » "
            f"({training.get('year_min')}–{training.get('year_max')}, {training.get('observations')} années, source {training.get('source')})."
        )
        used_training = {
            "query": trained_query,
            "source": training.get("source"),
            "year_min": training.get("year_min"),
            "year_max": training.get("year_max"),
            "observations": training.get("observations"),
            "horizon": horizon,
        }
        prediction_mode = "frozen"
        prediction_model_version = str(
            bundle.get("model_version")
            or bundle.get("run_id")
            or f"bundle-{str(bundle.get('created_at_utc') or 'inconnu')[:10]}"
        )
        source_run_id = bundle.get("run_id") or training.get("source_run_id")
    else:
        try:
            first_year = int(training["year_min"])
            last_year = int(training["year_max"])
            if last_year <= first_year:
                raise ValueError("plage d’entraînement trop courte")
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=503, detail="Le bundle ML figé est incomplet ou invalide.") from exc
        with trace_span("openalex_yearly_counts", SpanType.RETRIEVER) as retrieval:
            retrieval.set_inputs({"query": query, "year_min": first_year, "year_max": last_year})
            series = fetch_openalex_yearly_counts(query, first_year, last_year)
            retrieval.set_outputs({"series": [{"year": year, "article_count": count} for year, count in series]})
        years = [year for year, _ in series]
        counts = [count for _, count in series]
        try:
            fitted = fit_frozen_model(kind, years, counts)
            rows = [
                {"year": year, "predicted_count": round(predict_from_frozen_bundle({"model": fitted}, year), 1)}
                for year in range(last_year + 1, last_year + horizon + 1)
            ]
        except (ValueError, TypeError, ZeroDivisionError) as exc:
            raise HTTPException(status_code=503, detail="Impossible d’ajuster le modèle pour cette requête.") from exc
        basis = (
            f"Prédiction issue du modèle « {model} » ({MODEL_LABELS.get(model, model)}), "
            f"ajusté sur les comptages annuels OpenAlex de la requête « {query} » "
            f"({first_year}–{last_year}, {len(years)} années, langue déclarée en/fr)."
        )
        used_training = {
            "query": query,
            "source": "OpenAlex",
            "year_min": first_year,
            "year_max": last_year,
            "observations": len(years),
            "horizon": horizon,
        }
        prediction_mode = "adapted"
        prediction_model_version = f"adaptive:{model}"
        source_run_id = None
    return {
        "request_id": str(uuid.uuid4()),
        "query": query,
        "model": model,
        "model_version": prediction_model_version,
        "source_run_id": source_run_id,
        "mode": prediction_mode,
        "basis": basis,
        "training": used_training,
        "forecast": rows,
        "warning": warning,
    }


class OutlookRequest(BaseModel):
    query: str = Field(min_length=2, max_length=240)
    articles: list[dict] = Field(default_factory=list, max_length=50)


_OUTLOOK_GENERIC_TERMS = {
    "study", "studies", "paper", "papers", "research", "result", "results", "method", "methods",
    "approach", "approaches", "model", "models", "system", "systems", "framework", "frameworks",
    "propose", "proposed", "present", "presents", "show", "shows", "based", "using", "used",
    "use", "new", "novel", "work", "works", "article", "articles", "review", "analysis",
    "experimental", "experiments", "data", "performance", "future", "direction", "directions",
    "challenge", "challenges", "opportunity", "opportunities", "potential", "toward", "towards",
    "also", "however", "can", "may", "one", "two", "three", "first", "second", "et", "al",
    "improve", "improves", "improved", "improving", "remain", "remains", "necessary", "reliable",
    "assess", "assesses", "compare", "compares", "compared", "across", "enable", "enables", "support",
    "supports", "require", "requires", "required", "make", "makes", "better", "best", "existing",
    "recent", "various", "multiple", "different", "high", "low", "large", "small",
}


def _outlook_terms(text: str) -> set[str]:
    terms: set[str] = set()
    for token in re.findall(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9-]{2,}", text or ""):
        term = token.lower().strip("-")
        if (
            len(term) >= 3
            and not term.isdigit()
            and term not in STOPWORDS
            and term not in _OUTLOOK_GENERIC_TERMS
        ):
            terms.add(term)
    return terms


def _join_french(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " et " + items[-1]


def _research_outlook(query: str, articles: list[dict]) -> dict:
    if not articles:
        year_end = datetime.now(timezone.utc).year
        articles = search_openalex(query, year_end - 4, year_end, limit=12)
    query_terms = _outlook_terms(query)
    usable: list[dict] = []
    for article in articles:
        title = clean_markup(str(article.get("title") or ""))
        abstract = clean_markup(str(article.get("abstract") or ""))
        if not title and not abstract:
            continue
        terms = _outlook_terms(f"{title} {abstract}") - query_terms
        if not terms:
            continue
        year = article.get("year") if isinstance(article.get("year"), int) else None
        usable.append({
            "title": title or clean_markup(abstract)[:120] or "Article sans titre",
            "year": year,
            "url": article.get("url") or article.get("doi") or "",
            "cited_by_count": article.get("cited_by_count") if isinstance(article.get("cited_by_count"), int) else 0,
            "terms": terms,
            "title_terms": _outlook_terms(title),
        })
    if not usable:
        raise HTTPException(status_code=422, detail="Aucun article ne contient assez de texte pour dégager des orientations de recherche.")

    years = [item["year"] for item in usable if item["year"] is not None]
    max_year = max(years) if years else None
    min_year = min(years) if years else None
    recent_from = max_year - 2 if max_year is not None else None
    for item in usable:
        item["recent"] = bool(recent_from is not None and item["year"] is not None and item["year"] >= recent_from)

    stats: dict[str, dict] = defaultdict(lambda: {"score": 0.0, "docs": set()})
    for index, item in enumerate(usable):
        recency = 1.6 if item["recent"] else 1.0
        for term in item["terms"]:
            stats[term]["score"] += (2.0 if term in item["title_terms"] else 1.0) * recency
            stats[term]["docs"].add(index)
    ranked_terms = sorted(stats, key=lambda term: (-stats[term]["score"], -len(stats[term]["docs"]), term))
    candidates = [term for term in ranked_terms if len(stats[term]["docs"]) >= 2] or ranked_terms
    candidates = candidates[:12]

    clusters: list[tuple[list[str], set[int]]] = []
    used: set[str] = set()
    for seed in candidates:
        if len(clusters) >= 4:
            break
        if seed in used:
            continue
        members = [seed]
        cluster_docs = set(stats[seed]["docs"])
        for other in candidates:
            if other == seed or other in used:
                continue
            other_docs = stats[other]["docs"]
            overlap = len(cluster_docs & other_docs)
            smaller = min(len(cluster_docs), len(other_docs))
            if overlap >= 1 and smaller and overlap / smaller >= 0.5:
                members.append(other)
                cluster_docs |= other_docs
                if len(members) >= 3:
                    break
        members.sort(key=lambda term: (-stats[term]["score"], term))
        used.update(members)
        clusters.append((members, cluster_docs))

    directions = []
    for members, docs in clusters:
        ordered_docs = sorted(
            docs,
            key=lambda i: (
                not usable[i]["recent"],
                -(usable[i]["year"] or 0),
                -usable[i]["cited_by_count"],
                i,
            ),
        )
        evidence = [
            {"title": usable[i]["title"], "year": usable[i]["year"], "url": usable[i]["url"]}
            for i in ordered_docs[:2]
        ]
        phrase = _join_french(members)
        recent_count = sum(1 for i in docs if usable[i]["recent"])
        description = f"Cet axe apparaît dans {len(docs)} article(s) de l’échantillon"
        if recent_from is not None:
            description += f", dont {recent_count} publié(s) sur la période récente ({recent_from}–{max_year})."
        else:
            description += "."
        directions.append({
            "title": phrase[0].upper() + phrase[1:],
            "keywords": phrase,
            "description": description,
            "evidence": evidence,
        })

    period = f"{min_year}–{max_year}" if min_year is not None and max_year is not None else "période non renseignée"
    labels = [direction["keywords"] for direction in directions[:3]]
    recent_note = f", avec une priorité donnée aux publications récentes ({recent_from}–{max_year})" if recent_from is not None else ""
    summary = (
        f"D’après les {len(usable)} articles analysés ({period}), la recherche sur « {query} » "
        f"semble s’orienter vers {_join_french(labels)}{recent_note}. "
        "Ces orientations correspondent aux thèmes les plus fréquents dans les titres et résumés de cet échantillon."
    )
    return {
        "request_id": str(uuid.uuid4()),
        "query": query,
        "basis": (
            f"Analyse thématique de {len(usable)} article(s) ({period}). "
            "Les axes sont déduits des termes qui reviennent le plus dans les titres et résumés des articles récents de cet échantillon."
        ),
        "summary": summary,
        "directions": directions,
        "recent_articles": sum(1 for item in usable if item["recent"]),
        "warning": (
            "Synthèse exploratoire fondée sur un échantillon d’articles. "
            "Elle indique des orientations de recherche, pas une prédiction certaine."
        ),
    }


@app.post("/api/outlook")
def outlook(body: OutlookRequest) -> dict:
    query = body.query.strip()
    if len(query) < 2:
        raise HTTPException(status_code=422, detail="Saisissez au moins deux caractères.")
    with trace_span("research_outlook", SpanType.CHAIN) as span:
        span.set_inputs({
            "query": query,
            "articles": [
                {"id": article.get("id"), "doi": article.get("doi"), "title": article.get("title"), "year": article.get("year")}
                for article in body.articles
            ],
        })
        payload = _research_outlook(query, body.articles)
        span.set_outputs(payload)
        return payload


TREND_PROMPT_NAME = "research-trend-summary"
TREND_PROMPT_VERSION = 1
_TREND_PROMPT_ENV = {
    "MLFLOW_HTTP_REQUEST_TIMEOUT": "3",
    "MLFLOW_HTTP_REQUEST_MAX_RETRIES": "0",
}
_mlflow_prompt_env_lock = threading.Lock()


class SummaryRequest(BaseModel):
    articles: list[dict] = Field(min_length=1, max_length=50)
    mode: Literal["individual", "synthesis", "trends"] = "individual"
    query: str | None = Field(default=None, max_length=240)


def words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[\wÀ-ÿ-]{3,}", text, re.UNICODE) if w.lower() not in STOPWORDS]


def rank_sentences(text: str, title: str = "", limit: int = 3) -> list[str]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if len(s.strip()) > 35]
    if not sentences:
        return []
    term_freq = Counter(words(text))
    title_terms = set(words(title))
    ranked = []
    for index, sentence in enumerate(sentences):
        tokens = words(sentence)
        score = sum(term_freq[t] for t in set(tokens)) + 2.5 * len(set(tokens) & title_terms)
        if 70 <= len(sentence) <= 420:
            score += 2
        score -= abs(index - 1) * 0.15
        ranked.append((score, index, sentence))
    chosen = sorted(ranked, reverse=True)[:limit]
    return [sentence for _, _, sentence in sorted(chosen, key=lambda item: item[1])]


@app.post("/api/summarize")
def summarize(body: SummaryRequest) -> dict:
    with trace_span("summarize", SpanType.CHAIN) as span:
        span.set_inputs({
            "mode": body.mode,
            "query": body.query,
            "articles": [
                {"id": article.get("id"), "doi": article.get("doi"), "title": article.get("title"), "year": article.get("year")}
                for article in body.articles
            ],
        })
        payload = _summarize(body)
        span.set_outputs(payload)
        return payload


def _trend_articles_text(articles: list[dict]) -> str:
    lines = []
    for article in articles:
        year = article.get("year")
        year_label = str(year) if isinstance(year, int) else "année inconnue"
        title = str(article.get("title") or "Titre indisponible").strip()
        abstract = clean_markup(str(article.get("abstract") or ""))
        entry = f"- {year_label} | {title}"
        if abstract:
            entry += f" | {abstract}"
        lines.append(entry)
    return "\n".join(lines)


def load_trend_prompt_messages(query: str, articles: list[dict]) -> list[dict] | None:
    """Load the registered trend prompt and render it; return None when MLflow is unavailable."""
    with _mlflow_prompt_env_lock:
        previous = {key: os.environ.get(key) for key in _TREND_PROMPT_ENV}
        os.environ.update(_TREND_PROMPT_ENV)
        try:
            mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
            prompt = mlflow.genai.load_prompt(TREND_PROMPT_NAME, version=TREND_PROMPT_VERSION)
            return prompt.format(query=query, articles=_trend_articles_text(articles))
        except Exception:
            logger.warning(
                "Prompt MLflow %s v%s indisponible ; comportement extractif conservé pour les tendances.",
                TREND_PROMPT_NAME,
                TREND_PROMPT_VERSION,
            )
            return None
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def _summarize(body: SummaryRequest) -> dict:
    articles = body.articles
    if body.mode == "individual":
        article = articles[0]
        abstract = article.get("abstract", "")
        sentences = rank_sentences(abstract, article.get("title", ""), 4)
        if not sentences:
            raise HTTPException(status_code=422, detail="Aucun résumé bibliographique exploitable n’est disponible pour cet article.")
        return {
            "mode": "extractif", "basis": "Résumé bibliographique fourni par la source ; texte intégral non analysé.",
            "text": " ".join(sentences), "references": [{"title": article.get("title"), "url": article.get("url"), "doi": article.get("doi")}],
        }
    if body.mode == "trends":
        yearly: dict[int, int] = defaultdict(int)
        term_years: dict[str, set[int]] = defaultdict(set)
        for article in articles:
            year = article.get("year")
            if isinstance(year, int) and 1900 <= year <= 2035:
                yearly[year] += 1
                term_years.update({word: term_years[word] | {year} for word in set(words(f"{article.get('title', '')} {article.get('abstract', '')}"))})
        if len(yearly) < 2:
            raise HTTPException(status_code=422, detail="Il faut des articles datés sur au moins deux années différentes pour estimer une tendance.")
        xs = sorted(yearly)
        mean_x = sum(xs) / len(xs)
        mean_y = sum(yearly[x] for x in xs) / len(xs)
        denom = sum((x - mean_x) ** 2 for x in xs)
        slope = sum((x - mean_x) * (yearly[x] - mean_y) for x in xs) / denom if denom else 0.0
        recent_terms = sorted(((len(years), term) for term, years in term_years.items() if len(years) >= 2), reverse=True)[:8]
        direction = "à la hausse" if slope > 0.1 else "en baisse" if slope < -0.1 else "globalement stable"
        forecast = [max(0, round(mean_y + slope * (year - mean_x), 1)) for year in range(xs[-1] + 1, xs[-1] + 4)]
        details = ", ".join(term for _, term in recent_terms) or "pas de thème récurrent clairement détecté"
        text = (f"Sur les {len(articles)} articles analysés, le volume annuel est {direction} "
                f"(pente linéaire indicative : {slope:+.2f} article/an dans cet échantillon). "
                f"Les termes récurrents observés sont : {details}. "
                f"Prolongation mécanique du signal pour {xs[-1] + 1}–{xs[-1] + 3} : {forecast} publication(s) estimée(s) par an.")
        result = {
            "mode": "trends",
            "basis": "Projection descriptive par régression linéaire sur les années présentes dans les résultats, sans valeur prédictive validée. Elle est sensible à la requête, à la source, à la limite et aux biais d’indexation.",
            "text": text,
            "references": [],
        }
        query = (body.query or "").strip() or str(articles[0].get("title") or "Recherche scientifique")
        prompt_messages = load_trend_prompt_messages(query, articles)
        if prompt_messages is not None:
            result["prompt"] = {
                "name": TREND_PROMPT_NAME,
                "version": TREND_PROMPT_VERSION,
                "messages": prompt_messages,
            }
        return result
    parts = []
    references = []
    all_sentences = []
    for index, article in enumerate(articles, start=1):
        sentences = rank_sentences(article.get("abstract", ""), article.get("title", ""), 2)
        if sentences:
            all_sentences.extend((sentence, index, article) for sentence in sentences)
            references.append({"index": index, "title": article.get("title"), "url": article.get("url"), "doi": article.get("doi")})
    if not all_sentences:
        raise HTTPException(status_code=422, detail="Les articles sélectionnés ne contiennent pas de résumés exploitables.")
    return {
        "mode": "extractif", "basis": "Synthèse comparative de résumés bibliographiques ; ce MVP n’analyse pas les PDF et ne génère pas de conclusions au-delà des extraits.",
        "text": " ".join(dict.fromkeys(sentence for sentence, _, _ in all_sentences)), "references": references,
    }
