"""Évaluer la qualité réelle des prévisions avec des labels retardés.

Les labels sont fournis par un humain ou une source de vérité, avec une ligne
par (request_id, target_year). Une prédiction n’est jamais utilisée comme label.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

REQUIRED_LABEL_COLUMNS = {"request_id", "target_year", "actual_count"}


def load_labels(path: Path) -> pd.DataFrame:
    labels_path = Path(path)
    if not labels_path.is_file():
        raise FileNotFoundError(f"Fichier de labels introuvable : {labels_path}")
    labels = pd.read_csv(labels_path, dtype={"request_id": str})
    missing = REQUIRED_LABEL_COLUMNS - set(labels.columns)
    if missing:
        raise ValueError(f"Labels incomplets : colonnes absentes {sorted(missing)}.")
    if labels.empty:
        raise ValueError("Le fichier de labels ne contient aucune observation.")
    labels["request_id"] = labels["request_id"].astype(str).str.strip()
    if labels["request_id"].eq("").any() or labels["request_id"].isna().any():
        raise ValueError("Un request_id est vide dans les labels.")
    labels["target_year"] = pd.to_numeric(labels["target_year"], errors="coerce")
    labels["actual_count"] = pd.to_numeric(labels["actual_count"], errors="coerce")
    if labels[["target_year", "actual_count"]].isna().any().any():
        raise ValueError("target_year et actual_count doivent être numériques et renseignés.")
    if not (labels["target_year"] == labels["target_year"].round()).all():
        raise ValueError("target_year doit être une année entière.")
    labels["target_year"] = labels["target_year"].astype(int)
    if (labels["actual_count"] < 0).any():
        raise ValueError("actual_count doit être non négatif.")
    if labels.duplicated(subset=["request_id", "target_year"]).any():
        raise ValueError("Label dupliqué pour un même request_id et target_year.")
    return labels


def load_prediction_rows(db_path: Path) -> pd.DataFrame:
    path = Path(db_path)
    if not path.is_file():
        raise FileNotFoundError(f"Journal de prédictions introuvable : {path}")
    try:
        with sqlite3.connect(path) as connection:
            stored = pd.read_sql_query(
                "SELECT request_id, created_at_utc, query, mode, model_name, model_version, "
                "source_run_id, forecast_json FROM forecast_predictions",
                connection,
            )
    except sqlite3.DatabaseError as exc:
        raise ValueError("Journal de prédictions illisible ou table forecast_predictions absente.") from exc
    rows: list[dict[str, Any]] = []
    for record in stored.to_dict(orient="records"):
        try:
            forecast = json.loads(record["forecast_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(forecast, list):
            continue
        for item in forecast:
            try:
                target_year = int(item["year"])
                predicted_count = float(item["predicted_count"])
            except (KeyError, TypeError, ValueError):
                continue
            rows.append({
                "request_id": str(record["request_id"]),
                "created_at_utc": record["created_at_utc"],
                "query": record["query"],
                "mode": record["mode"],
                "model_name": record["model_name"],
                "model_version": record["model_version"],
                "source_run_id": record["source_run_id"],
                "target_year": target_year,
                "predicted_count": predicted_count,
            })
    return pd.DataFrame(rows)


def evaluate_predictions(db_path: Path, labels_path: Path) -> dict[str, Any]:
    labels = load_labels(labels_path)
    predictions = load_prediction_rows(db_path)
    if predictions.empty:
        raise ValueError("Aucune prévision exploitable dans le journal.")
    matched = predictions.merge(
        labels,
        on=["request_id", "target_year"],
        how="inner",
        validate="many_to_one",
    )
    if matched.empty:
        raise ValueError("Aucun label correspondant aux prévisions du journal.")
    matched["error"] = matched["predicted_count"] - matched["actual_count"]
    groups: list[dict[str, Any]] = []
    for keys, group in matched.groupby(["model_version", "mode", "model_name"], sort=True):
        version, mode, model_name = keys
        count = int(len(group))
        mae = float(group["error"].abs().mean())
        rmse = float(math.sqrt((group["error"] ** 2).mean()))
        groups.append({
            "model_version": str(version),
            "mode": str(mode),
            "model_name": str(model_name),
            "labels": count,
            "mae": mae,
            "rmse": rmse,
            "queries": int(group["request_id"].nunique()),
        })
    requests_total = int(predictions["request_id"].nunique())
    requests_with_labels = int(matched["request_id"].nunique())
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "labels_file": Path(labels_path).name,
        "labels_rows": int(len(labels)),
        "forecast_rows": int(len(predictions)),
        "matched_rows": int(len(matched)),
        "coverage_rows": float(len(matched) / max(len(predictions), 1)),
        "requests_total": requests_total,
        "requests_with_labels": requests_with_labels,
        "coverage_requests": float(requests_with_labels / max(requests_total, 1)),
        "performance_known": True,
        "warning": (
            "La couverture peut être faible ou sélective : les requêtes annotées ne représentent pas "
            "forcément tous les appels. Ces scores ne déclenchent aucun réentraînement."
        ),
        "by_model_version": groups,
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Évaluer les prévisions journalisées avec des labels retardés.")
    parser.add_argument("--labels", type=Path, required=True, help="CSV request_id,target_year,actual_count.")
    parser.add_argument("--db", type=Path, default=Path("../data/predictions/forecast.db"))
    parser.add_argument("--output", type=Path, default=Path("reports/forecast_performance.json"))
    args = parser.parse_args()
    report = evaluate_predictions(args.db, args.labels)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Rapport écrit : {args.output}")
    print(
        f"Couverture : {report['matched_rows']}/{report['forecast_rows']} lignes "
        f"({report['coverage_rows']:.1%}), {report['requests_with_labels']}/{report['requests_total']} requêtes."
    )
    for group in report["by_model_version"]:
        print(
            f"- {group['model_version']} ({group['mode']}, {group['model_name']}) : "
            f"MAE {group['mae']:.2f}, RMSE {group['rmse']:.2f} sur {group['labels']} labels."
        )


if __name__ == "__main__":
    main()
