"""Train a candidate model on a real annual-count CSV and register it in MLflow."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .compare_models import validate_series
from .data_contract import load_config
from .tracking import EXPERIMENT_NAME, REGISTERED_MODEL_NAME, train_and_register


def _serializable_report(result: dict) -> dict:
    return {
        "run_id": result["run_id"],
        "experiment_id": result["experiment_id"],
        "tracking_uri": result["tracking_uri"],
        "model_version": result["model_version"],
        "candidate": result["candidate"],
        "quality_gate": result["quality_gate"],
        "provenance": result["provenance"],
        "metrics": result["metrics"].to_dict(orient="records"),
    }


def main() -> None:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Enregistrer une expérience MLflow, appliquer le quality gate et créer une version candidate."
    )
    parser.add_argument("--input", type=Path, required=True, help="CSV annuel produit par le collecteur.")
    parser.add_argument(
        "--minimum-training-years", type=int, default=int(config.get("minimum_training_years", 10))
    )
    parser.add_argument("--horizon", type=int, default=int(config.get("horizon", 3)))
    parser.add_argument("--tracking-uri", default=None, help="URI MLflow; par défaut MLFLOW_TRACKING_URI ou SQLite local.")
    parser.add_argument("--experiment-name", default=config.get("experiment_name", EXPERIMENT_NAME))
    parser.add_argument("--registered-model-name", default=config.get("registered_model_name", REGISTERED_MODEL_NAME))
    parser.add_argument("--report-output", type=Path, default=None, help="Rapport JSON du candidat et du quality gate.")
    args = parser.parse_args()
    if args.horizon < 1 or args.minimum_training_years < 3:
        parser.error("L’horizon doit être >= 1 et le minimum d’années d’apprentissage >= 3.")

    series = validate_series(args.input)
    result = train_and_register(
        series,
        minimum_training_years=args.minimum_training_years,
        horizon=args.horizon,
        tracking_uri=args.tracking_uri,
        experiment_name=args.experiment_name,
        registered_model_name=args.registered_model_name,
    )
    report = _serializable_report(result)
    if args.report_output is not None:
        args.report_output.parent.mkdir(parents=True, exist_ok=True)
        args.report_output.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"Rapport candidat écrit : {args.report_output}")

    gate = result["quality_gate"]
    print(f"MLflow : {result['tracking_uri']}")
    print(f"Run ID : {result['run_id']} (expérience {result['experiment_id']})")
    print(
        f"Modèle candidat : {result['candidate']['model']} "
        f"(MAE horizon {gate['selection_horizon']} : {gate['candidate_mae']:.2f}, "
        f"référence {gate['baseline_model']} : {gate['baseline_mae']:.2f})"
    )
    print(f"Version enregistrée : {result['model_version']} (statut candidate, alias candidate)")
    print(f"Quality gate : {'passed' if gate['passed'] else 'failed'}")
    print(f"Empreinte données : {result['provenance']['data_sha256'][:12]}…")
    if not gate["passed"]:
        raise RuntimeError("Quality gate échoué : " + " ".join(gate["reasons"]))


if __name__ == "__main__":
    main()
