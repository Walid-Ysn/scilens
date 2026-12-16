from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml_pipeline.compare_models import compare_models, validate_series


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
