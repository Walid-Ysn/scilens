"""Promotion explicite d’une version MLflow acceptée vers un bundle JSON figé.

Mode recommandé : promouvoir une version du registre MLflow déjà contrôlée
(``--version``). L’alias ``champion`` est déplacé, l’ancien champion devient
``previous``, et le bundle est remplacé atomiquement. Pour revenir en arrière,
promouvoir de nouveau l’ancienne version acceptée.

Le mode ``--input`` reste disponible pour un export local non enregistré ; il
applique aussi le quality gate avant d’écrire le bundle.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .compare_models import compare_models, validate_series
from .data_contract import load_config
from .tracking import (
    REGISTERED_MODEL_NAME,
    evaluate_quality_gate,
    export_frozen_bundle,
    promote_registered_version,
    save_bundle,
    select_candidate,
)


def main() -> None:
    config = load_config()
    policy = config.get("quality_gate", {})
    parser = argparse.ArgumentParser(description="Promouvoir explicitement un modèle figé après quality gate.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--version", help="Version acceptée du registre MLflow à promouvoir (ou rollback).")
    source.add_argument("--input", type=Path, help="CSV annuel validé (export local non enregistré).")
    parser.add_argument(
        "--registered-model-name",
        default=config.get("registered_model_name", REGISTERED_MODEL_NAME),
    )
    parser.add_argument("--tracking-uri", default=None, help="URI MLflow; par défaut MLFLOW_TRACKING_URI ou SQLite local.")
    parser.add_argument(
        "--bundle-output",
        type=Path,
        default=Path("models/forecast_bundle.json"),
        help="Bundle JSON figé copié dans l’image Docker.",
    )
    parser.add_argument(
        "--model",
        choices=("last_value", "linear_ols", "poisson_regressor"),
        default=None,
        help="Modèle à exporter en mode --input; par défaut le meilleur MAE au titre du quality gate.",
    )
    parser.add_argument("--minimum-training-years", type=int, default=int(config.get("minimum_training_years", 10)))
    parser.add_argument("--horizon", type=int, default=int(config.get("horizon", 3)))
    parser.add_argument("--source-run-id", default=None, help="Run MLflow d’origine (mode --input).")
    args = parser.parse_args()
    if args.horizon < 1 or args.minimum_training_years < 3:
        parser.error("L’horizon doit être >= 1 et le minimum d’années d’apprentissage >= 3.")
    if args.version is not None and args.model is not None:
        parser.error("--model n’est utilisable qu’avec --input.")

    if args.version is not None:
        promoted = promote_registered_version(
            args.version,
            bundle_output=args.bundle_output,
            tracking_uri=args.tracking_uri,
            registered_model_name=args.registered_model_name,
        )
        manifest = promoted["manifest"]
        previous = manifest.get("previous_champion")
        print(f"Version {manifest['model_version']} promue champion (run {manifest['run_id']}).")
        print(f"Ancien champion conservé comme « previous » : {previous or 'aucun'}.")
        print(f"Bundle figé écrit : {promoted['bundle_path']}")
        print("Redémarrer ou reconstruire le service d’analyse pour charger ce bundle.")
        return

    series = validate_series(args.input)
    metrics, _ = compare_models(series, args.minimum_training_years, args.horizon)
    gate_horizon = int(policy.get("selection_horizon", 1))
    candidate = select_candidate(metrics, gate_horizon)
    if args.model:
        selected_rows = metrics[
            (metrics["model"] == args.model) & (metrics["forecast_horizon"] == gate_horizon)
        ]
        if selected_rows.empty:
            raise ValueError(f"Aucune métrique pour {args.model} à l’horizon {gate_horizon}.")
        candidate = {
            "model": args.model,
            "mae": float(selected_rows.iloc[0]["mae"]),
            "horizon": gate_horizon,
        }
    quality_gate = evaluate_quality_gate(metrics, candidate, config)
    if not quality_gate["passed"]:
        raise ValueError("Promotion refusée : " + " ".join(quality_gate["reasons"]))
    bundle = export_frozen_bundle(
        series,
        candidate["model"],
        minimum_training_years=args.minimum_training_years,
        horizon=args.horizon,
        source_run_id=args.source_run_id,
        model_version="unregistered-manual",
        quality_gate=quality_gate,
    )
    destination = save_bundle(bundle, args.bundle_output)
    print(f"Bundle figé écrit : {destination} (version non enregistrée dans MLflow).")
    print(
        f"Modèle promu : {candidate['model']}; MAE horizon {gate_horizon} : "
        f"{quality_gate['candidate_mae']:.2f} contre {quality_gate['baseline_mae']:.2f} "
        f"pour la référence {quality_gate['baseline_model']}."
    )
    print("Attention : extrapolation indicative, sans intervalle d’incertitude.")


if __name__ == "__main__":
    main()
