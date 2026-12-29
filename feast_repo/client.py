"""Lit les caractéristiques historiques (offline) et en ligne (online) SciLens."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from feast import FeatureStore

FEATURES = [
    "annual_research_features:article_count",
    "annual_research_features:growth_rate",
    "annual_research_features:latest_year",
]
FEATURE_NAMES = ("article_count", "growth_rate", "latest_year")


def _clean(value):
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if hasattr(value, "item"):
        value = value.item()
    return value


def _row_value(values: dict, name: str):
    for key in (name, f"annual_research_features__{name}", f"{name}__{name}"):
        if key in values:
            return _clean(values[key])
    raise KeyError(f"Caractéristique absente de la réponse : {name}")


def _feature_record(values: dict) -> dict:
    record = {name: _row_value(values, name) for name in FEATURE_NAMES}
    return {
        "article_count": float(record["article_count"]),
        "growth_rate": float(record["growth_rate"]),
        "latest_year": int(record["latest_year"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Interroger le feature store local SciLens.")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--query-slug", default=None)
    args = parser.parse_args()

    store = FeatureStore(repo_path=str(args.repo))
    source = pd.read_parquet(args.repo / "data" / "annual_features.parquet")
    slug = args.query_slug or str(source.iloc[0]["query_slug"])
    matches = source.loc[source["query_slug"] == slug]
    if matches.empty:
        raise SystemExit(f"Requête inconnue dans le feature store : {slug}")
    event_timestamp = pd.Timestamp(matches.iloc[0]["event_timestamp"])
    if event_timestamp.tzinfo is None:
        event_timestamp = event_timestamp.tz_localize("UTC")
    cutoff = event_timestamp + pd.Timedelta(minutes=1)

    entities = pd.DataFrame({"query_slug": [slug], "event_timestamp": [cutoff]})
    historical = store.get_historical_features(entity_df=entities, features=FEATURES).to_df()
    historical_record = _feature_record(historical.iloc[0].to_dict())

    start = source["event_timestamp"].min().to_pydatetime()
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    end = max(
        datetime.now(timezone.utc),
        source["event_timestamp"].max().to_pydatetime() + timedelta(minutes=1),
    )
    store.materialize(start_date=start - timedelta(days=1), end_date=end)
    online = store.get_online_features(
        features=FEATURES,
        entity_rows=[{"query_slug": slug}],
    ).to_dict()
    online_record = _feature_record(online)

    print("query_slug", slug)
    print("historical", json.dumps(historical_record, sort_keys=True))
    print("online", json.dumps(online_record, sort_keys=True))


if __name__ == "__main__":
    main()
