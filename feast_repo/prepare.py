"""Prépare les caractéristiques annuelles SciLens pour Feast.

Une ligne par requête : dernier comptage annuel observé, taux de croissance
et dernière année observée. La date d'observation est la date de collecte
réelle du CSV, ce qui permet une jointure point-in-time sans utiliser de
valeur postérieure à la date de prédiction.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUTS = [
    REPO_ROOT / "data" / "raw" / "ai_research_annual.csv",
    REPO_ROOT / "data" / "raw" / "medical_ml_annual.csv",
    REPO_ROOT / "data" / "raw" / "sma_annual.csv",
]
REQUIRED_COLUMNS = {"query", "year", "article_count", "collected_at_utc"}


def slugify_query(query: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", query.casefold()).strip("-")
    return slug or "query"


def build_feature_frame(paths: list[Path]) -> pd.DataFrame:
    records: list[dict] = []
    for path in paths:
        frame = pd.read_csv(path)
        missing = REQUIRED_COLUMNS - set(frame.columns)
        if missing:
            raise ValueError(f"Colonnes manquantes dans {path} : {sorted(missing)}")
        for query, group in frame.groupby("query", sort=True):
            group = group.sort_values("year")
            latest = group.iloc[-1]
            latest_count = float(latest["article_count"])
            growth_rate = 0.0
            if len(group) >= 2:
                previous_count = float(group.iloc[-2]["article_count"])
                if previous_count > 0:
                    growth_rate = (latest_count - previous_count) / previous_count
            records.append(
                {
                    "query_slug": slugify_query(str(query)),
                    "query": str(query),
                    "latest_year": int(latest["year"]),
                    "article_count": latest_count,
                    "growth_rate": float(growth_rate),
                    "event_timestamp": pd.to_datetime(latest["collected_at_utc"], utc=True),
                }
            )
    result = pd.DataFrame(records)
    if result.empty:
        raise ValueError("Aucune caractéristique produite.")
    duplicated = result.loc[result["query_slug"].duplicated(), "query_slug"].tolist()
    if duplicated:
        raise ValueError(f"Identifiants de requête dupliqués : {duplicated}")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Préparer data/annual_features.parquet pour Feast.")
    parser.add_argument("--input", type=Path, action="append", dest="inputs", default=None)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "data" / "annual_features.parquet",
    )
    args = parser.parse_args()
    paths = args.inputs or DEFAULT_INPUTS
    frame = build_feature_frame(paths)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(args.output, index=False)
    print(f"Caractéristiques écrites : {args.output} ({len(frame)} requêtes)")


if __name__ == "__main__":
    main()
