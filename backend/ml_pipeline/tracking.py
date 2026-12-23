"""MLflow tracking, candidate registration and frozen bundle export.

Only the optional ``ml`` Poetry group needs MLflow; the API containers never
install or import it. A candidate is a registered model version tagged
``promotion_status=candidate``. Promotion is a separate, explicit step that
exports a small JSON bundle usable without scikit-learn.
"""
from __future__ import annotations

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import mlflow
import mlflow.sklearn
import numpy as np
import pandas as pd
from mlflow import MlflowClient

from .compare_models import (
    MODEL_NAMES,
    build_model,
    compare_models,
    forecast_candidates,
    validate_frame,
)

EXPERIMENT_NAME = "scilens-annual-forecast"
REGISTERED_MODEL_NAME = "scilens-annual-forecast"


def default_storage_paths() -> tuple[str, str]:
    """Return a local SQLite tracking URI and artifact folder (both gitignored)."""
    root = Path(__file__).resolve().parents[2] / "data" / "mlflow"
    root.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{(root / 'mlflow.db').as_posix()}", (root / "artifacts").as_posix()


def select_candidate(metrics: pd.DataFrame, forecast_horizon: int = 1) -> dict[str, Any]:
    horizon_metrics = metrics[metrics["forecast_horizon"] == forecast_horizon]
    if horizon_metrics.empty:
        raise ValueError(f"Aucune métrique pour l’horizon {forecast_horizon}.")
    row = horizon_metrics.sort_values(["mae", "model"]).iloc[0]
    return {"model": str(row["model"]), "mae": float(row["mae"]), "horizon": forecast_horizon}


def _log_metrics(metrics: pd.DataFrame) -> None:
    for _, row in metrics.iterrows():
        suffix = f"{row['model']}_h{int(row['forecast_horizon'])}"
        mlflow.log_metric(f"mae_{suffix}", float(row["mae"]))
        mlflow.log_metric(f"rmse_{suffix}", float(row["rmse"]))
        mlflow.log_metric(f"poisson_deviance_{suffix}", float(row["poisson_deviance"]))


def train_and_register(
    frame: pd.DataFrame,
    *,
    minimum_training_years: int = 10,
    horizon: int = 3,
    tracking_uri: str | None = None,
    artifact_location: str | None = None,
    experiment_name: str = EXPERIMENT_NAME,
    registered_model_name: str = REGISTERED_MODEL_NAME,
) -> dict[str, Any]:
    """Log one experiment run and register the best model as a candidate version."""
    series = validate_frame(frame)
    metrics, backtest = compare_models(series, minimum_training_years, horizon)
    forecast = forecast_candidates(series, horizon)
    candidate = select_candidate(metrics, 1)

    if tracking_uri is None:
        tracking_uri, default_artifacts = default_storage_paths()
        artifact_location = artifact_location or default_artifacts
    mlflow.set_tracking_uri(tracking_uri)
    client = MlflowClient(tracking_uri=tracking_uri)
    experiment = client.get_experiment_by_name(experiment_name)
    if experiment is None:
        experiment_id = client.create_experiment(experiment_name, artifact_location=artifact_location)
    else:
        experiment_id = experiment.experiment_id

    years = series["year"].to_numpy(dtype=int)
    counts = series["article_count"].to_numpy(dtype=float)
    model = build_model(candidate["model"], years, counts)

    with mlflow.start_run(experiment_id=experiment_id, run_name=str(series["query"].iloc[0])[:60]) as run:
        mlflow.log_params({
            "query": str(series["query"].iloc[0]),
            "source": str(series["source"].iloc[0]),
            "language_basis": str(series["language_basis"].iloc[0]),
            "year_min": int(years.min()),
            "year_max": int(years.max()),
            "observations": int(len(series)),
            "minimum_training_years": int(minimum_training_years),
            "horizon": int(horizon),
            "candidate_model": candidate["model"],
        })
        _log_metrics(metrics)
        with tempfile.TemporaryDirectory() as temp:
            for name, artifact in (
                ("metrics.csv", metrics),
                ("backtest.csv", backtest),
                ("forecast_candidates.csv", forecast),
            ):
                artifact.to_csv(Path(temp) / name, index=False)
            mlflow.log_artifacts(temp, artifact_path="evaluation")
        mlflow.sklearn.log_model(
            model,
            name="model",
            registered_model_name=registered_model_name,
            input_example=np.asarray([[int(years[-1]) + 1]], dtype=float),
        )
        run_id = run.info.run_id

    versions = client.search_model_versions(f"name = '{registered_model_name}'")
    latest = max(versions, key=lambda version: int(version.version))
    client.set_model_version_tag(registered_model_name, latest.version, "promotion_status", "candidate")
    client.set_registered_model_alias(registered_model_name, "candidate", latest.version)

    return {
        "run_id": run_id,
        "experiment_id": experiment_id,
        "tracking_uri": tracking_uri,
        "candidate": candidate,
        "model_version": str(latest.version),
        "metrics": metrics,
        "backtest": backtest,
        "forecast": forecast,
    }


def _frozen_model(model_name: str, years: np.ndarray, counts: np.ndarray) -> dict[str, Any]:
    model = build_model(model_name, years, counts)
    if model_name == "last_value":
        return {"type": "last_value", "constant": float(counts[-1])}
    if model_name == "linear_ols":
        return {
            "type": "linear_ols",
            "coef": float(model.coef_[0]),
            "intercept": float(model.intercept_),
        }
    if model_name == "poisson_regressor":
        scaler = model.named_steps["standardscaler"]
        regressor = model.named_steps["poissonregressor"]
        return {
            "type": "poisson_regressor",
            "scaler_mean": float(scaler.mean_[0]),
            "scaler_scale": float(scaler.scale_[0]),
            "coef": float(regressor.coef_[0]),
            "intercept": float(regressor.intercept_),
        }
    raise ValueError(f"Modèle inconnu : {model_name}")


def predict_from_bundle(bundle: dict[str, Any], year: int) -> float:
    """Predict an annual count from a frozen JSON bundle, without sklearn."""
    model = bundle["model"]
    kind = model["type"]
    if kind == "last_value":
        value = model["constant"]
    elif kind == "linear_ols":
        value = model["coef"] * year + model["intercept"]
    elif kind == "poisson_regressor":
        scaled = (year - model["scaler_mean"]) / model["scaler_scale"]
        value = float(np.exp(model["intercept"] + model["coef"] * scaled))
    else:
        raise ValueError(f"Type de modèle figé inconnu : {kind}")
    return max(0.0, float(value))


def export_frozen_bundle(
    frame: pd.DataFrame,
    model_name: str,
    *,
    minimum_training_years: int = 10,
    horizon: int = 3,
    source_run_id: str | None = None,
) -> dict[str, Any]:
    """Export an explicit, frozen bundle with model parameters and provenance."""
    if model_name not in MODEL_NAMES:
        raise ValueError(f"Modèle inconnu : {model_name}")
    series = validate_frame(frame)
    metrics, _ = compare_models(series, minimum_training_years, horizon)
    years = series["year"].to_numpy(dtype=int)
    counts = series["article_count"].to_numpy(dtype=float)
    return {
        "bundle_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "model_name": model_name,
        "model": _frozen_model(model_name, years, counts),
        "training": {
            "query": str(series["query"].iloc[0]),
            "source": str(series["source"].iloc[0]),
            "language_basis": str(series["language_basis"].iloc[0]),
            "year_min": int(years.min()),
            "year_max": int(years.max()),
            "observations": int(len(series)),
            "minimum_training_years": int(minimum_training_years),
            "horizon": int(horizon),
            "source_run_id": source_run_id,
        },
        "metrics": metrics[metrics["model"] == model_name].to_dict(orient="records"),
        "warning": (
            "Extrapolation indicative; no uncertainty interval; "
            "provider language metadata not text-verified."
        ),
    }


def save_bundle(bundle: dict[str, Any], output_path: Path) -> Path:
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return destination
