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


def test_management_routes_to_analysis_and_validates_search() -> None:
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
        analyse.fetch_json = lambda url: {"results": works}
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
