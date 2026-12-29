"""Orchestration Prefect : valider puis entraîner, sans promotion automatique."""
from __future__ import annotations

from pathlib import Path

from prefect import flow, task

from .data_contract import load_config
from .tracking import train_and_register
from .validate_data import validate_file

DEFAULT_INPUT = "../data/raw/ai_research_annual.csv"


@task(retries=1, retry_delay_seconds=2)
def validate_task(input_path: str) -> dict:
    return validate_file(Path(input_path))


@task(retries=0)
def train_task(
    input_path: str,
    minimum_training_years: int,
    horizon: int,
    tracking_uri: str | None = None,
) -> dict:
    # Pas de retry automatique : éviter des runs et versions candidats en double.
    from .compare_models import validate_series

    series = validate_series(Path(input_path))
    result = train_and_register(
        series,
        minimum_training_years=minimum_training_years,
        horizon=horizon,
        tracking_uri=tracking_uri or None,
    )
    gate = result["quality_gate"]
    return {
        "run_id": result["run_id"],
        "experiment_id": result["experiment_id"],
        "model_version": result["model_version"],
        "candidate": result["candidate"],
        "quality_gate": gate,
        "provenance": result["provenance"],
    }


@flow(name="scilens-training", log_prints=True)
def pipeline(
    input_path: str = DEFAULT_INPUT,
    minimum_training_years: int | None = None,
    horizon: int | None = None,
    tracking_uri: str | None = None,
) -> dict:
    config = load_config()
    years = int(minimum_training_years or config.get("minimum_training_years", 10))
    steps = int(horizon or config.get("horizon", 3))
    report = validate_task(input_path)
    print(f"Contrat de données valide : {report['rows']} années, sha256 {report['sha256'][:12]}…")
    result = train_task(input_path, years, steps, tracking_uri or "")
    gate = result["quality_gate"]
    print(
        f"Run {result['run_id']} ; version candidate {result['model_version']} ; "
        f"quality gate {'passed' if gate['passed'] else 'failed'}."
    )
    if not gate["passed"]:
        raise RuntimeError("Quality gate échoué : " + " ".join(gate["reasons"]))
    print("Aucune promotion automatique : valider puis appeler ml_pipeline.promote_model --version.")
    return {**result, "validation": report}


if __name__ == "__main__":
    pipeline()
