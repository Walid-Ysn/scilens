"""Export an explicit frozen bundle for the API Docker image.

Promotion is deliberately separate from training: choose a model on a real CSV
and write the frozen JSON bundle that `backend/Dockerfile` copies into the API.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .compare_models import MODEL_NAMES, compare_models, validate_series
from .tracking import export_frozen_bundle, save_bundle, select_candidate


def main() -> None:
    parser = argparse.ArgumentParser(description="Promouvoir explicitement un modèle figé.")
    parser.add_argument("--input", type=Path, required=True, help="CSV annuel validé.")
    parser.add_argument("--model", choices=MODEL_NAMES, default=None,
                        help="Modèle à promouvoir; par défaut le meilleur MAE à l’horizon 1.")
    parser.add_argument("--bundle-output", type=Path, required=True,
                        help="Ex. backend/models/forecast_bundle.json avant le build Docker.")
    parser.add_argument("--minimum-training-years", type=int, default=10)
    parser.add_argument("--horizon", type=int, default=3)
    parser.add_argument("--source-run-id", default=None, help="Run MLflow d’origine, pour la traçabilité.")
    args = parser.parse_args()
    if args.horizon < 1 or args.minimum_training_years < 3:
        parser.error("L’horizon doit être >= 1 et le minimum d’années d’apprentissage >= 3.")

    series = validate_series(args.input)
    metrics, _ = compare_models(series, args.minimum_training_years, args.horizon)
    model_name = args.model or select_candidate(metrics, 1)["model"]
    bundle = export_frozen_bundle(
        series,
        model_name,
        minimum_training_years=args.minimum_training_years,
        horizon=args.horizon,
        source_run_id=args.source_run_id,
    )
    destination = save_bundle(bundle, args.bundle_output)
    print(f"Bundle figé écrit : {destination}")
    print(f"Modèle promu : {model_name}; données : {bundle['training']['year_min']}–"
          f"{bundle['training']['year_max']} ({bundle['training']['observations']} années).")
    print("Attention : extrapolation indicative, sans intervalle d’incertitude.")


if __name__ == "__main__":
    main()
