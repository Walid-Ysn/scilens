"""Collect real annual OpenAlex work counts for a research query.

OpenAlex's grouped counts use its declared language metadata. This collector does
not independently classify every abstract; its output records that limitation so
it is not mistaken for a text-verified SciLens dataset.
"""
from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

OPENALEX_WORKS_URL = os.getenv("OPENALEX_API_URL", "https://api.openalex.org/works")
LANGUAGE_FILTER = "en|fr"
LANGUAGE_BASIS = "OpenAlex provider metadata; not independently text-verified"


def collect_annual_counts(
    query: str,
    year_min: int,
    year_max: int,
    *,
    api_key: str | None = None,
    api_url: str = OPENALEX_WORKS_URL,
    transport: httpx.BaseTransport | None = None,
) -> pd.DataFrame:
    """Return one row per requested year using OpenAlex's real grouped counts."""
    query = query.strip()
    if len(query) < 2:
        raise ValueError("La requête doit contenir au moins deux caractères.")
    current_year = datetime.now(timezone.utc).year
    if not 1900 <= year_min <= year_max <= current_year:
        raise ValueError(f"La plage doit respecter 1900 <= année min <= année max <= {current_year}.")

    params: dict[str, str | int] = {
        "search": query,
        "filter": f"publication_year:{year_min}-{year_max},language:{LANGUAGE_FILTER}",
        "group_by": "publication_year",
        "per_page": 200,
    }
    key = api_key or os.getenv("OPENALEX_API_KEY")
    if key:
        params["api_key"] = key

    headers = {"User-Agent": "SciLens-ML-data-collector/0.1 (educational research project)"}
    with httpx.Client(timeout=30.0, transport=transport, headers=headers) as client:
        response = client.get(api_url, params=params)
        response.raise_for_status()
        payload: Any = response.json()

    if not isinstance(payload, dict) or not isinstance(payload.get("group_by"), list):
        raise ValueError("Réponse OpenAlex inattendue : groupe annuel absent.")

    grouped: dict[int, int] = {}
    for bucket in payload["group_by"]:
        try:
            year = int(bucket["key"])
            count = int(bucket["count"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Une entrée agrégée OpenAlex ne contient pas une année et un compte valides.") from exc
        if not year_min <= year <= year_max or count < 0:
            raise ValueError("OpenAlex a renvoyé une année ou un nombre d’articles hors limites.")
        if year in grouped:
            raise ValueError(f"OpenAlex a renvoyé l’année {year} plusieurs fois.")
        grouped[year] = count

    collected_at = datetime.now(timezone.utc).isoformat()
    rows = [
        {
            "query": query,
            "year": year,
            "article_count": grouped.get(year, 0),
            "source": "OpenAlex",
            "language_filter": LANGUAGE_FILTER,
            "language_basis": LANGUAGE_BASIS,
            "collected_at_utc": collected_at,
        }
        for year in range(year_min, year_max + 1)
    ]
    frame = pd.DataFrame(rows)
    if frame.empty or frame["year"].duplicated().any() or (frame["article_count"] < 0).any():
        raise ValueError("Contrôle qualité de la série annuelle échoué.")
    return frame


def main() -> None:
    parser = argparse.ArgumentParser(description="Collecter les comptages annuels OpenAlex pour une vraie requête.")
    parser.add_argument("--query", required=True, help="Sujet ou mots-clés, par exemple 'machine learning in medicine'.")
    parser.add_argument("--year-min", type=int, required=True)
    parser.add_argument("--year-max", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True, help="Chemin CSV de sortie; les données ne sont pas ajoutées à Git automatiquement.")
    args = parser.parse_args()

    frame = collect_annual_counts(args.query, args.year_min, args.year_max)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(args.output, index=False)
    print(f"{len(frame)} années écrites dans {args.output}")
    print(f"Total agrégé OpenAlex (langue déclarée en/fr) : {int(frame['article_count'].sum())}")
    print("Attention : les agrégats de langue OpenAlex ne vérifient pas localement le texte de chaque notice.")


if __name__ == "__main__":
    main()
