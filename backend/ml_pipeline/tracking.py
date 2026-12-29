"""MLflow tracking, quality gate, candidate registration and frozen bundle export.

Pandas, scikit-learn and Pandera live in the optional ``ml`` Poetry group and
MLflow is a main backend dependency. The API containers install only main
dependencies and read the small frozen JSON bundle. A
candidate is a registered model version tagged with ``quality_gate`` and
``promotion_status=candidate``. Promotion is a separate, explicit step.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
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
from .data_contract import config_digest, frame_digest, load_config

EXPERIMENT_NAME = "scilens-annual-forecast"
REGISTERED_MODEL_NAME = "scilens-annual-forecast"
BUNDLE_WARNING = (
    "Extrapolation indicative; no uncertainty interval; "
    "provider language metadata not text-verified."
)


def default_storage_paths() -> tuple[str, str]:
    """Return a local SQLite tracking URI and artifact folder (both gitignored)."""
    root = Path(__file__).resolve().parents[2] / "data" / "mlflow"
    root.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{(root / 'mlflow.db').as_posix()}", (root / "artifacts").as_posix()


def resolve_tracking_uri(tracking_uri: str | None = None) -> str:
    """Explicit argument, then MLFLOW_TRACKING_URI, then local SQLite."""
    if tracking_uri:
        return tracking_uri
    env_uri = os.getenv("MLFLOW_TRACKING_URI", "").strip()
    if env_uri:
        return env_uri
    return default_storage_paths()[0]


def git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parents[2],
            text=True,
            timeout=3,
        ).strip()
    except Exception:
        return "unknown"


def select_candidate(metrics: pd.DataFrame, forecast_horizon: int = 1) -> dict[str, Any]:
    horizon_metrics = metrics[metrics["forecast_horizon"] == forecast_horizon]
    if horizon_metrics.empty:
        raise ValueError(f"Aucune métrique pour l’horizon {forecast_horizon}.")
    row = horizon_metrics.sort_values(["mae", "model"]).iloc[0]
    return {"model": str(row["model"]), "mae": float(row["mae"]), "horizon": forecast_horizon}


def evaluate_quality_gate(
    metrics: pd.DataFrame,
    candidate: dict[str, Any],
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply the quality policy from config.json without looking at any test score."""
    policy = (config or load_config()).get("quality_gate", {})
    baseline_model = str(policy.get("baseline_model", "last_value"))
    horizon = int(candidate.get("horizon") or policy.get("selection_horizon", 1))
    baseline_rows = metrics[
        (metrics["model"] == baseline_model) & (metrics["forecast_horizon"] == horizon)
    ]
    if baseline_rows.empty:
        raise ValueError(f"Métrique de référence absente pour {baseline_model} à l’horizon {horizon}.")
    baseline_mae = float(baseline_rows.iloc[0]["mae"])
    candidate_mae = float(candidate["mae"])
    min_predictions = int(policy.get("min_backtest_predictions", 3))
    candidate_rows = metrics[metrics["model"] == candidate["model"]]
    prediction_counts = [int(value) for value in candidate_rows["test_predictions"].tolist()]
    enough_predictions = bool(prediction_counts) and min(prediction_counts) >= min_predictions
    finite = bool(np.isfinite(candidate_mae) and np.isfinite(baseline_mae))
    beats_baseline = (
        candidate["model"] != baseline_model
        and finite
        and candidate_mae < baseline_mae
    )
    checks = {
        "finite_metrics": finite,
        "enough_backtest_predictions": enough_predictions,
        "beats_baseline": beats_baseline,
    }
    reasons: list[str] = []
    if not finite:
        reasons.append("Métrique non finie.")
    if not enough_predictions:
        reasons.append(f"Moins de {min_predictions} prédictions de backtest par horizon.")
    if policy.get("require_beats_baseline", True) and not beats_baseline:
        if candidate["model"] == baseline_model:
            reasons.append("Le meilleur modèle est la référence naïve (last_value) : aucun gain démontré.")
        else:
            reasons.append("Le candidat ne bat pas la référence naïve à l’horizon de sélection.")
    improvement = ((baseline_mae - candidate_mae) / baseline_mae) if baseline_mae else None
    return {
        "passed": all(checks.values()),
        "selection_horizon": horizon,
        "candidate_model": candidate["model"],
        "candidate_mae": candidate_mae,
        "baseline_model": baseline_model,
        "baseline_mae": baseline_mae,
        "improvement_ratio": improvement,
        "checks": checks,
        "reasons": reasons,
    }


def _log_metrics(metrics: pd.DataFrame) -> None:
    for _, row in metrics.iterrows():
        suffix = f"{row['model']}_h{int(row['forecast_horizon'])}"
        mlflow.log_metric(f"mae_{suffix}", float(row["mae"]))
        mlflow.log_metric(f"rmse_{suffix}", float(row["rmse"]))
        mlflow.log_metric(f"poisson_deviance_{suffix}", float(row["poisson_deviance"]))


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


def _bundle_payload(
    series: pd.DataFrame,
    model_name: str,
    *,
    minimum_training_years: int,
    horizon: int,
    metrics: pd.DataFrame,
    source_run_id: str | None = None,
    model_version: str | None = None,
    quality_gate: dict[str, Any] | None = None,
) -> dict[str, Any]:
    years = series["year"].to_numpy(dtype=int)
    counts = series["article_count"].to_numpy(dtype=float)
    payload: dict[str, Any] = {
        "bundle_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "model_name": model_name,
        "model_version": model_version,
        "run_id": source_run_id,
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
        "quality_gate": quality_gate,
        "provenance": {
            "data_sha256": frame_digest(series),
            "config_sha256": config_digest(),
            "git_commit": git_commit(),
            "python": platform.python_version(),
        },
        "warning": BUNDLE_WARNING,
    }
    return payload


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
    """Log one experiment run, apply the quality gate and register a candidate version."""
    config = load_config()
    policy = config.get("quality_gate", {})
    series = validate_frame(frame)
    metrics, backtest = compare_models(series, minimum_training_years, horizon)
    forecast = forecast_candidates(series, horizon)
    gate_horizon = int(policy.get("selection_horizon", 1))
    candidate = select_candidate(metrics, gate_horizon)
    quality_gate = evaluate_quality_gate(metrics, candidate, config)

    if not tracking_uri:
        env_uri = os.getenv("MLFLOW_TRACKING_URI", "").strip()
        if env_uri:
            tracking_uri = env_uri
        else:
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
    provenance = {
        "data_sha256": frame_digest(series),
        "config_sha256": config_digest(),
        "git_commit": git_commit(),
        "python": platform.python_version(),
    }

    with mlflow.start_run(experiment_id=experiment_id, run_name=str(series["query"].iloc[0])[:60]) as run:
        run_id = run.info.run_id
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
            "baseline_model": quality_gate["baseline_model"],
            "quality_gate_passed": quality_gate["passed"],
        })
        mlflow.set_tags({
            "data_sha256": provenance["data_sha256"],
            "config_sha256": provenance["config_sha256"],
            "git_commit": provenance["git_commit"],
            "python": provenance["python"],
            "quality_gate": "passed" if quality_gate["passed"] else "failed",
        })
        _log_metrics(metrics)
        mlflow.log_metrics({
            "candidate_mae": quality_gate["candidate_mae"],
            "baseline_mae": quality_gate["baseline_mae"],
            "baseline_improvement_ratio": float(quality_gate["improvement_ratio"] or 0.0),
            "quality_gate_passed": 1.0 if quality_gate["passed"] else 0.0,
        })
        bundle_source = _bundle_payload(
            series,
            candidate["model"],
            minimum_training_years=minimum_training_years,
            horizon=horizon,
            metrics=metrics,
            source_run_id=run_id,
            quality_gate=quality_gate,
        )
        with tempfile.TemporaryDirectory() as temp:
            for name, artifact in (
                ("metrics.csv", metrics),
                ("backtest.csv", backtest),
                ("forecast_candidates.csv", forecast),
            ):
                artifact.to_csv(Path(temp) / name, index=False)
            (Path(temp) / "bundle_source.json").write_text(
                json.dumps(bundle_source, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            mlflow.log_artifacts(temp, artifact_path="evaluation")
        mlflow.sklearn.log_model(
            model,
            name="model",
            registered_model_name=registered_model_name,
            input_example=np.asarray([[int(years[-1]) + 1]], dtype=float),
        )

    versions = client.search_model_versions(f"name = '{registered_model_name}'")
    latest = max(versions, key=lambda version: int(version.version))
    gate_tag = "passed" if quality_gate["passed"] else "failed"
    client.set_model_version_tag(registered_model_name, latest.version, "promotion_status", "candidate")
    client.set_model_version_tag(registered_model_name, latest.version, "quality_gate", gate_tag)
    client.set_model_version_tag(registered_model_name, latest.version, "data_sha256", provenance["data_sha256"])
    client.set_model_version_tag(registered_model_name, latest.version, "config_sha256", provenance["config_sha256"])
    client.set_model_version_tag(registered_model_name, latest.version, "git_commit", provenance["git_commit"])
    if quality_gate["passed"]:
        client.set_registered_model_alias(registered_model_name, "candidate", latest.version)
    # Un échec au quality gate laisse l'alias candidate inchangé.

    return {
        "run_id": run_id,
        "experiment_id": experiment_id,
        "tracking_uri": tracking_uri,
        "candidate": candidate,
        "model_version": str(latest.version),
        "quality_gate": quality_gate,
        "provenance": provenance,
        "metrics": metrics,
        "backtest": backtest,
        "forecast": forecast,
    }


def export_frozen_bundle(
    frame: pd.DataFrame,
    model_name: str,
    *,
    minimum_training_years: int = 10,
    horizon: int = 3,
    source_run_id: str | None = None,
    model_version: str | None = None,
    quality_gate: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Export an explicit, frozen bundle with model parameters and provenance."""
    if model_name not in MODEL_NAMES:
        raise ValueError(f"Modèle inconnu : {model_name}")
    series = validate_frame(frame)
    metrics, _ = compare_models(series, minimum_training_years, horizon)
    return _bundle_payload(
        series,
        model_name,
        minimum_training_years=minimum_training_years,
        horizon=horizon,
        metrics=metrics,
        source_run_id=source_run_id,
        model_version=model_version,
        quality_gate=quality_gate,
    )


def save_bundle(bundle: dict[str, Any], output_path: Path) -> Path:
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, destination)
    return destination


def promote_registered_version(
    version: str,
    *,
    bundle_output: Path,
    tracking_uri: str | None = None,
    registered_model_name: str = REGISTERED_MODEL_NAME,
) -> dict[str, Any]:
    """Promote an accepted MLflow version and atomically replace the frozen bundle."""
    uri = resolve_tracking_uri(tracking_uri)
    mlflow.set_tracking_uri(uri)
    client = MlflowClient(tracking_uri=uri)
    model_version = client.get_model_version(registered_model_name, str(version))
    tags = model_version.tags or {}
    if tags.get("quality_gate") != "passed":
        raise ValueError("Cette version n’a pas passé le quality gate et ne peut pas être promue.")
    if not model_version.run_id:
        raise ValueError("La version MLflow n’a pas de run d’origine traçable.")
    with tempfile.TemporaryDirectory() as temp:
        local = mlflow.artifacts.download_artifacts(
            run_id=model_version.run_id,
            artifact_path="evaluation/bundle_source.json",
            dst_path=temp,
            tracking_uri=uri,
        )
        source = json.loads(Path(local).read_text(encoding="utf-8"))
    if source.get("model_name") not in MODEL_NAMES:
        raise ValueError("L’artefact bundle_source.json est incomplet ou invalide.")
    now = datetime.now(timezone.utc).isoformat()
    bundle = dict(source)
    bundle["created_at_utc"] = now
    bundle["model_version"] = str(version)
    bundle["registered_model_name"] = registered_model_name
    bundle["run_id"] = model_version.run_id
    training = dict(bundle.get("training") or {})
    training["source_run_id"] = model_version.run_id
    bundle["training"] = training
    bundle["provenance"] = {
        **dict(source.get("provenance") or {}),
        "data_sha256": tags.get("data_sha256", (source.get("provenance") or {}).get("data_sha256")),
        "config_sha256": tags.get("config_sha256", (source.get("provenance") or {}).get("config_sha256")),
        "git_commit": tags.get("git_commit", (source.get("provenance") or {}).get("git_commit")),
        "tracking_uri": uri,
    }

    destination = save_bundle(bundle, bundle_output)
    registered = client.get_registered_model(registered_model_name)
    previous_raw = (registered.aliases or {}).get("champion")
    previous = str(previous_raw) if previous_raw is not None else None
    if previous and previous != str(version):
        client.set_registered_model_alias(registered_model_name, "previous", previous)
        try:
            client.set_model_version_tag(registered_model_name, previous, "promotion_status", "previous")
        except Exception:
            pass
    client.set_registered_model_alias(registered_model_name, "champion", str(version))
    client.set_model_version_tag(registered_model_name, str(version), "promotion_status", "champion")
    manifest = {
        "model_name": registered_model_name,
        "model_version": str(version),
        "run_id": model_version.run_id,
        "previous_champion": previous,
        "promoted_at_utc": now,
        "bundle": str(destination.name),
    }
    destination.with_name("forecast_bundle_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {
        "manifest": manifest,
        "bundle": bundle,
        "bundle_path": str(destination),
        "tracking_uri": uri,
    }
