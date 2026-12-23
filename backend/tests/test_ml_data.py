from __future__ import annotations

import httpx
import pytest

from ml_pipeline.collect_openalex_yearly import collect_annual_counts


def test_collect_annual_counts_uses_real_api_shape_and_fills_missing_years() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.params["search"] == "machine learning"
        assert request.url.params["filter"] == "publication_year:2020-2022,language:en|fr"
        assert request.url.params["group_by"] == "publication_year"
        return httpx.Response(200, json={"group_by": [
            {"key": "2022", "count": 9},
            {"key": "2020", "count": 4},
        ]})

    frame = collect_annual_counts(
        " machine learning ", 2020, 2022,
        transport=httpx.MockTransport(respond),
    )

    assert frame["year"].tolist() == [2020, 2021, 2022]
    assert frame["article_count"].tolist() == [4, 0, 9]
    assert set(frame["source"]) == {"OpenAlex"}
    assert frame["language_filter"].iloc[0] == "en|fr"
    assert "not independently text-verified" in frame["language_basis"].iloc[0]
    assert frame["collected_at_utc"].notna().all()


def test_collect_annual_counts_rejects_bad_inputs_without_request() -> None:
    with pytest.raises(ValueError, match="au moins deux"):
        collect_annual_counts(" ", 2020, 2022)
    with pytest.raises(ValueError, match="La plage"):
        collect_annual_counts("AI", 2023, 2020)


def test_collect_annual_counts_rejects_invalid_grouped_response() -> None:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": []})

    with pytest.raises(ValueError, match="Réponse OpenAlex inattendue"):
        collect_annual_counts("AI research", 2020, 2022, transport=httpx.MockTransport(respond))
