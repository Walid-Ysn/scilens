from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from mlflow import MlflowClient

from ml_pipeline.compare_models import compare_models, predict_one, validate_series
from ml_pipeline.tracking import export_frozen_bundle, predict_from_bundle, train_and_register


def test_backtest_reports_each_model_and_horizon_without_shuffling() -> None:
    # Fixed test fixture for code behavior only; model conclusions use the real OpenAlex CSV.
    frame = pd.DataFrame({
        "year": np.arange(2000, 2014),
        "article_count": [10, 13, 12, 16, 20, 19, 25, 30, 33, 40, 44, 53, 61, 74],
        "query": ["fixture query"] * 14,
        "source": ["OpenAlex"] * 14,
        "language_basis": ["provider metadata"] * 14,
    })
    metrics, predictions = compare_models(frame, minimum_training_years=8, horizon=3)

    assert set(metrics["model"]) == {"last_value", "linear_ols", "poisson_regressor"}
    assert set(metrics["forecast_horizon"]) == {1, 2, 3}
    assert set(predictions["forecast_horizon"]) == {1, 2, 3}
    assert (predictions["test_year"] > predictions["train_through_year"]).all()
    assert len(metrics) == 9


def test_validate_series_rejects_duplicate_years(tmp_path) -> None:
    path = tmp_path / "duplicate.csv"
    pd.DataFrame({
        "year": [2020, 2020],
        "article_count": [5, 6],
        "query": ["same", "same"],
        "source": ["OpenAlex", "OpenAlex"],
        "language_basis": ["metadata", "metadata"],
    }).to_csv(path, index=False)
    with pytest.raises(ValueError, match="Une seule ligne par année"):
        validate_series(path)


def test_mlflow_registers_candidate_and_frozen_bundle_predicts(tmp_path) -> None:
    frame = pd.DataFrame({
        "year": np.arange(2000, 2014),
        "article_count": [10, 13, 12, 16, 20, 19, 25, 30, 33, 40, 44, 53, 61, 74],
        "query": ["fixture query"] * 14,
        "source": ["OpenAlex"] * 14,
        "language_basis": ["provider metadata"] * 14,
    })
    tracking_uri = f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}"
    result = train_and_register(
        frame,
        minimum_training_years=8,
        horizon=2,
        tracking_uri=tracking_uri,
        artifact_location=str(tmp_path / "artifacts"),
        experiment_name="test-experiment",
        registered_model_name="test-annual-forecast",
    )

    client = MlflowClient(tracking_uri=tracking_uri)
    versions = client.search_model_versions("name = 'test-annual-forecast'")
    assert any(str(version.version) == result["model_version"] for version in versions)
    candidate_version = client.get_model_version_by_alias("test-annual-forecast", "candidate")
    assert str(candidate_version.version) == result["model_version"]
    assert candidate_version.tags["promotion_status"] == "candidate"
    run = client.get_run(result["run_id"])
    assert run.data.params["candidate_model"] == result["candidate"]["model"]

    years = frame["year"].to_numpy(dtype=int)
    counts = frame["article_count"].to_numpy(dtype=float)
    for model_name in ("last_value", "linear_ols", "poisson_regressor"):
        bundle = export_frozen_bundle(frame, model_name, minimum_training_years=8, horizon=2)
        expected = predict_one(model_name, years, counts, 2026)
        assert predict_from_bundle(bundle, 2026) == pytest.approx(expected)
