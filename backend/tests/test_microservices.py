from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("JWT_SECRET", "test-only-secret-key-with-more-than-32-characters")
from service_analyse import main as analyse  # noqa: E402
from service_auth import main as auth  # noqa: E402
from service_gestion import main as gestion  # noqa: E402


def test_management_routes_to_analysis_and_validates_search(monkeypatch) -> None:
    async def scenario() -> None:
        works = []
        for index in range(12):
            works.append({
                "id": f"https://openalex.org/W{index}",
                "doi": f"https://doi.org/10.5555/{index}",
                "title": f"Study {index} on machine learning",
                "authorships": [],
                "publication_year": 2020 + index % 3,
                "abstract_inverted_index": {
                    "This": [0], "study": [1], "examines": [2], "machine": [3], "learning": [4],
                    "methods": [5], "and": [6], "findings": [7], "in": [8], "scientific": [9], "research.": [10],
                },
                "locations": [],
                "primary_location": None,
                "open_access": {"is_oa": False},
                "cited_by_count": index,
                "type": "article",
                "language": "en",
            })
        monkeypatch.setattr(analyse, "fetch_json", lambda url, attempts=1: {"results": works})
        gestion.settings.analysis_service_url = "http://analysis"
        gestion.db_pool = None
        gestion.http_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=analyse.app),
            base_url="http://analysis",
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=gestion.app),
                base_url="http://gestion",
            ) as client:
                response = await client.get("/api/search", params={"q": "machine learning", "limit": 5})
                assert response.status_code == 200, response.text
                assert response.json()["limit"] == 5
                assert len(response.json()["results"]) == 5

                invalid = await client.get("/api/search", params={"q": "AI", "year_min": 2025, "year_max": 2020})
                assert invalid.status_code == 422

                summary = await client.post("/api/summarize", json={"articles": response.json()["results"], "mode": "synthesis"})
                assert summary.status_code == 200, summary.text
                assert len(summary.json()["references"]) == 5
        finally:
            await gestion.http_client.aclose()

    asyncio.run(scenario())


def test_auth_service_issues_and_verifies_jwt() -> None:
    async def scenario() -> None:
        token = auth.issue_token("user-123", "walid@example.org")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=auth.app), base_url="http://auth") as client:
            valid = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token.access_token}"})
            invalid = await client.get("/api/auth/me", headers={"Authorization": "Bearer invalid-token"})
        assert valid.status_code == 200
        assert valid.json() == {"id": "user-123", "email": "walid@example.org"}
        assert invalid.status_code == 401

    asyncio.run(scenario())


def test_management_can_require_a_token() -> None:
    async def scenario() -> None:
        gestion.settings.auth_required = True
        gestion.settings.auth_service_url = "http://auth"
        gestion.settings.analysis_service_url = "http://analysis"

        async def route(request: httpx.Request) -> httpx.Response:
            if request.url.host == "auth":
                return httpx.Response(200 if request.headers.get("authorization") == "Bearer valid-test-token" else 401, json={"valid": True})
            return httpx.Response(200, json={"query": "AI", "domain": "ai", "source": "openalex", "total": 0, "limit": 10, "results": []})

        gestion.http_client = httpx.AsyncClient(transport=httpx.MockTransport(route))
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gestion.app), base_url="http://gestion") as client:
                denied = await client.get("/api/search", params={"q": "AI"})
                allowed = await client.get("/api/search", params={"q": "AI"}, headers={"Authorization": "Bearer valid-test-token"})
            assert denied.status_code == 401
            assert allowed.status_code == 200
        finally:
            await gestion.http_client.aclose()
            gestion.settings.auth_required = False

    asyncio.run(scenario())


def test_language_detection_accepts_french_and_english_but_rejects_other_languages() -> None:
    english = (
        "Systematic review of machine learning",
        "This review examines the development of machine learning methods across a broad range of scientific disciplines. "
        "The findings indicate that data quality, reproducibility, and transparent evaluation are essential for reliable research outcomes.",
    )
    french = (
        "Revue systématique de l’apprentissage automatique",
        "Cette revue examine le développement des méthodes d’apprentissage automatique dans plusieurs disciplines scientifiques. "
        "Les résultats indiquent que la qualité des données, la reproductibilité et une évaluation transparente sont essentielles pour obtenir des résultats de recherche fiables.",
    )
    malay = (
        "Kajian sistematik pembelajaran mesin",
        "Kajian ini meneliti perkembangan kaedah pembelajaran mesin dalam pelbagai bidang sains. "
        "Hasil kajian menunjukkan bahawa kualiti data dan penilaian yang telus adalah penting untuk penyelidikan yang boleh dipercayai.",
    )
    assert analyse.detect_article_language(*english) == "en"
    assert analyse.detect_article_language(*french) == "fr"
    # A misleading provider label is deliberately not passed to the local detector.
    assert analyse.detect_article_language(*malay) is None
    assert analyse.detect_article_language("AI", "ML in health.") is None


def test_research_outlook_returns_future_directions_instead_of_counts() -> None:
    articles = [
        {
            "title": "Agentic retrieval augmented generation for scientific assistants",
            "abstract": "Agentic retrieval and tool use improve multi-step reasoning. Evaluation benchmarks remain necessary for reliable agents.",
            "year": 2025, "url": "https://example.org/agentic-rag",
        },
        {
            "title": "Evaluating retrieval augmented generation in medicine",
            "abstract": "Evaluation protocols and benchmarks assess retrieval and generation quality for clinical question answering.",
            "year": 2024, "url": "https://example.org/evaluation-rag",
        },
        {
            "title": "Graph retrieval augmented generation with knowledge graphs",
            "abstract": "Graph retrieval and knowledge graph grounding improve factuality and multi-hop reasoning in retrieval augmented generation.",
            "year": 2025, "url": "https://example.org/graph-rag",
        },
        {
            "title": "Benchmarks for retrieval augmented generation",
            "abstract": "Benchmarks and evaluation methods compare retrieval quality and generation grounding across scientific tasks.",
            "year": 2023, "url": "https://example.org/benchmarks-rag",
        },
    ]

    async def scenario():
        original_auth = gestion.settings.auth_required
        gestion.settings.auth_required = False
        gestion.settings.analysis_service_url = "http://analysis"
        gestion.db_pool = None
        gestion.http_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=analyse.app),
            base_url="http://analysis",
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=gestion.app),
                base_url="http://gestion",
            ) as client:
                return await client.post(
                    "/api/outlook",
                    json={"query": "RAG", "articles": articles},
                )
        finally:
            gestion.settings.auth_required = original_auth
            await gestion.http_client.aclose()

    response = asyncio.run(scenario())
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["query"] == "RAG"
    assert "s’orienter" in payload["summary"] and "RAG" in payload["summary"]
    assert len(payload["directions"]) >= 2
    assert all(direction["evidence"] for direction in payload["directions"])
    assert all("predicted_count" not in direction for direction in payload["directions"])
    assert "forecast" not in payload
    assert payload["warning"]


def test_forecast_endpoint_uses_frozen_bundle_for_displayed_query(tmp_path, monkeypatch) -> None:
    import json
    import urllib.parse

    calls = []

    def fake_fetch_json(url: str, attempts: int = 1) -> dict:
        calls.append(url)
        params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        assert params["group_by"] == ["publication_year"]
        assert params["search"] == ["intelligence artificielle"]
        assert params["filter"] == ["publication_year:2015-2025,language:en|fr"]
        return {"group_by": [{"key": str(year), "count": year - 2015} for year in range(2015, 2026)]}

    monkeypatch.setattr(analyse, "fetch_json", fake_fetch_json)
    bundle = {
        "bundle_version": 1,
        "model_name": "linear_ols",
        "model": {"type": "linear_ols", "coef": 2.0, "intercept": -4000.0},
        "training": {
            "query": "Système Multi Agent",
            "source": "OpenAlex",
            "language_basis": "OpenAlex provider metadata; not independently text-verified",
            "year_min": 2015,
            "year_max": 2025,
            "observations": 11,
            "minimum_training_years": 10,
            "horizon": 2,
        },
        "metrics": [],
        "warning": "Extrapolation indicative; no uncertainty interval.",
    }
    path = tmp_path / "forecast_bundle.json"
    path.write_text(json.dumps(bundle), encoding="utf-8")

    async def scenario():
        original_path = analyse.settings.forecast_bundle_path
        original_prediction_db = analyse.settings.forecast_prediction_db
        original_auth = gestion.settings.auth_required
        analyse.settings.forecast_bundle_path = path
        analyse.settings.forecast_prediction_db = tmp_path / "forecast.db"
        gestion.settings.auth_required = False
        gestion.settings.analysis_service_url = "http://analysis"
        gestion.db_pool = None
        gestion.http_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=analyse.app),
            base_url="http://analysis",
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=gestion.app),
                base_url="http://gestion",
            ) as client:
                ready = await client.get("/api/ready")
                ok = await client.post("/api/forecast", json={"query": "système multi agent"})
                calls_after_frozen = len(calls)
                adapted = await client.post("/api/forecast", json={"query": "intelligence artificielle"})
                analyse.settings.forecast_bundle_path = tmp_path / "absent.json"
                missing = await client.post("/api/forecast", json={"query": "Système Multi Agent"})
                not_ready = await client.get("/api/ready")
        finally:
            analyse.settings.forecast_bundle_path = original_path
            analyse.settings.forecast_prediction_db = original_prediction_db
            gestion.settings.auth_required = original_auth
            await gestion.http_client.aclose()
        return ready, ok, adapted, missing, not_ready, calls_after_frozen

    ready, ok, adapted, missing, not_ready, calls_after_frozen = asyncio.run(scenario())
    assert ready.status_code == 200, ready.text
    assert ready.json()["ready"] is True
    assert ok.status_code == 200, ok.text
    payload = ok.json()
    assert payload["mode"] == "frozen" and payload["request_id"]
    assert payload["model"] == "linear_ols"
    assert payload["training"]["query"] == "Système Multi Agent"
    assert payload["forecast"] == [
        {"year": 2026, "predicted_count": 52.0},
        {"year": 2027, "predicted_count": 54.0},
    ]
    assert calls_after_frozen == 0
    assert adapted.status_code == 200, adapted.text
    adapted_payload = adapted.json()
    assert adapted_payload["model"] == "linear_ols"
    assert adapted_payload["training"]["query"] == "intelligence artificielle"
    assert adapted_payload["training"]["source"] == "OpenAlex"
    assert adapted_payload["training"]["observations"] == 11
    assert adapted_payload["forecast"] == [
        {"year": 2026, "predicted_count": 11.0},
        {"year": 2027, "predicted_count": 12.0},
    ]
    assert len(calls) == 1
    assert missing.status_code == 503
    assert not_ready.status_code == 503


def test_openalex_search_accepts_limit_filters_and_retries(monkeypatch) -> None:
    import urllib.parse

    calls = []

    def fake_fetch_json(url: str, attempts: int = 1) -> dict:
        calls.append((url, attempts))
        return {"results": []}

    monkeypatch.setattr(analyse, "fetch_json", fake_fetch_json)

    analyse.search_openalex("machine learning", limit=5, year=2023, open_access_only=True)
    url, attempts = calls[0]
    params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert params["search"] == ["machine learning"]
    assert params["per_page"] == ["5"]
    assert "publication_year:2023" in params["filter"][0]
    assert "is_oa:true" in params["filter"][0]
    assert attempts == 3

    analyse.search_openalex("machine learning", 2020, 2024)
    params = urllib.parse.parse_qs(urllib.parse.urlparse(calls[1][0]).query)
    assert params["filter"] == ["from_publication_date:2020-01-01,to_publication_date:2024-12-31,language:en|fr"]
    assert params["per_page"] == ["50"]


def test_openalex_search_handles_missing_fields(monkeypatch) -> None:
    monkeypatch.setattr(
        analyse, "fetch_json",
        lambda url, attempts=1: {"results": [{"id": "https://openalex.org/W1"}]},
    )
    papers = analyse.search_openalex("machine learning")
    assert papers == [{
        "id": "https://openalex.org/W1", "doi": "", "title": "Titre indisponible",
        "authors": [], "year": None, "abstract": None, "source": "OpenAlex",
        "provider": "OpenAlex", "url": "https://openalex.org/W1", "pdf_url": None,
        "is_open_access": False, "cited_by_count": 0, "type": "publication", "language": None,
    }]


def test_fetch_json_retries_on_rate_limit_and_returns_502_on_client_error(monkeypatch) -> None:
    import io
    import urllib.error

    sleeps = []
    state = {"calls": 0}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return b'{"ok": true}'

    def rate_limited(request, timeout=0):
        state["calls"] += 1
        if state["calls"] == 1:
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", None, io.BytesIO(b""))
        return FakeResponse()

    monkeypatch.setattr(analyse.urllib.request, "urlopen", rate_limited)
    monkeypatch.setattr(analyse.time, "sleep", sleeps.append)
    assert analyse.fetch_json("https://api.openalex.org/works", attempts=3) == {"ok": True}
    assert state["calls"] == 2
    assert sleeps == [1.5]

    state["calls"] = 0

    def bad_request(request, timeout=0):
        state["calls"] += 1
        raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", None, io.BytesIO(b""))

    monkeypatch.setattr(analyse.urllib.request, "urlopen", bad_request)
    try:
        analyse.fetch_json("https://api.openalex.org/works", attempts=3)
        raise AssertionError("HTTPException attendue")
    except analyse.HTTPException as exc:
        assert exc.status_code == 502
        assert exc.detail == "La source documentaire a répondu avec le code 400."
    assert state["calls"] == 1


def test_services_expose_prometheus_metrics() -> None:
    async def scenario():
        responses = []
        for module in (analyse, gestion, auth):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=module.app),
                base_url="http://service",
            ) as client:
                responses.append(await client.get("/metrics"))
        return responses

    for response in asyncio.run(scenario()):
        assert response.status_code == 200, response.text
        assert "http_requests_total" in response.text
