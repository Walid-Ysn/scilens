"""Train a candidate model on a real annual-count CSV and register it in MLflow."""
from __future__ import annotations

import argparse
from pathlib import Path

from .compare_models import validate_series
from .tracking import EXPERIMENT_NAME, REGISTERED_MODEL_NAME, train_and_register


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Enregistrer une expérience MLflow et une version candidate du modèle."
    )
    parser.add_argument("--input", type=Path, required=True, help="CSV annuel produit par le collecteur.")
    parser.add_argument("--minimum-training-years", type=int, default=10)
    parser.add_argument("--horizon", type=int, default=3)
    parser.add_argument("--tracking-uri", default=None, help="URI MLflow; par défaut SQLite local.")
    parser.add_argument("--experiment-name", default=EXPERIMENT_NAME)
    parser.add_argument("--registered-model-name", default=REGISTERED_MODEL_NAME)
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
    print(f"MLflow : {result['tracking_uri']}")
    print(f"Run ID : {result['run_id']} (expérience {result['experiment_id']})")
    print(f"Modèle candidat : {result['candidate']['model']} "
          f"(MAE horizon 1 : {result['candidate']['mae']:.2f})")
    print(f"Version enregistrée : {result['model_version']} "
          f"(statut candidate, alias candidate)")


if __name__ == "__main__":
    main()
