from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import sys

import httpx
import numpy as np
import pandas as pd
import pytest
from mlflow import MlflowClient

from ml_pipeline.compare_models import validate_frame, validate_series
from ml_pipeline.data_contract import data_schema, validate_contract
from ml_pipeline.evaluate_predictions import evaluate_predictions
import ml_pipeline.monitor_drift as monitor_drift
from ml_pipeline.monitor_drift import compute_drift
from ml_pipeline.tracking import promote_registered_version, train_and_register
from ml_pipeline.validate_data import validate_file
from service_analyse import main as analyse


def _frame(counts: list[int], *, query: str = "fixture query", start_year: int = 2000) -> pd.DataFrame:
    return pd.DataFrame({
        "year": list(range(start_year, start_year + len(counts))),
        "article_count": counts,
        "query": [query] * len(counts),
        "source": ["OpenAlex"] * len(counts),
        "language_basis": ["provider metadata"] * len(counts),
    })


def _write_series(path, counts: list[int]) -> None:
    _frame(counts).to_csv(path, index=False)


def _prediction_payload(request_id: str) -> dict:
    return {
        "request_id": request_id,
        "query": "test query",
        "mode": "frozen",
        "model": "linear_ols",
        "model_version": "42",
        "source_run_id": "run-42",
        "forecast": [{"year": 2026, "predicted_count": 12.0}],
        "training": {"query": "test query"},
    }


def test_data_contract_and_validation_report(tmp_path) -> None:
    valid = _frame([10, 13, 12, 16, 20, 19, 25, 30, 33, 40, 44, 53, 61, 74])
    assert len(validate_contract(valid)) == 14
    assert data_schema().validate(valid).equals(validate_contract(valid))

    with pytest.raises(ValueError, match="Les comptages doivent être non négatifs"):
        validate_frame(_frame([10, -1, 12]))
    with pytest.raises(ValueError, match="Contrat de données invalide"):
        validate_frame(_frame([10, 12]).assign(source=""))
    with pytest.raises(ValueError, match="Contrat de données invalide"):
        validate_frame(_frame([10, 12]).assign(year=[1800, 1801]))

    path = tmp_path / "valid.csv"
    _write_series(path, [10, 13, 12, 16, 20, 19, 25, 30, 33, 40, 44, 53, 61, 74])
    report = validate_file(path)
    assert report["valid"] is True and report["rows"] == 14
    assert len(report["sha256"]) == 64
    assert report["query"] == "fixture query"


def test_quality_gate_blocks_failed_candidate_and_promotion_handles_rollback(tmp_path) -> None:
    uri = f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}"
    artifacts = (tmp_path / "artifacts").as_posix()
    model_name = "test-scilens-forecast"
    growing = _frame([int(10 * (1.35 ** index)) for index in range(14)])
    flat = _frame([100] * 12, start_year=2010, query="flat query")

    first = train_and_register(
        growing,
        minimum_training_years=8,
        horizon=2,
        tracking_uri=uri,
        artifact_location=artifacts,
        experiment_name="test-mlops",
        registered_model_name=model_name,
    )
    assert first["quality_gate"]["passed"] is True
    assert first["model_version"] == "1"

    bundle_path = tmp_path / "models" / "forecast_bundle.json"
    promoted_first = promote_registered_version(
        "1", bundle_output=bundle_path, tracking_uri=uri, registered_model_name=model_name
    )
    assert promoted_first["bundle"]["model_version"] == "1"
    assert promoted_first["bundle"]["provenance"]["data_sha256"]
    assert promoted_first["manifest"]["previous_champion"] is None

    second = train_and_register(
        growing,
        minimum_training_years=8,
        horizon=2,
        tracking_uri=uri,
        artifact_location=artifacts,
        experiment_name="test-mlops",
        registered_model_name=model_name,
    )
    assert second["quality_gate"]["passed"] is True and second["model_version"] == "2"
    promoted_second = promote_registered_version(
        "2", bundle_output=bundle_path, tracking_uri=uri, registered_model_name=model_name
    )
    assert promoted_second["manifest"]["previous_champion"] == "1"

    # Retour arrière explicite : promouvoir de nouveau la version précédente acceptée.
    rolled_back = promote_registered_version(
        "1", bundle_output=bundle_path, tracking_uri=uri, registered_model_name=model_name
    )
    assert rolled_back["manifest"]["previous_champion"] == "2"
    client = MlflowClient(tracking_uri=uri)
    assert str(client.get_registered_model(model_name).aliases["champion"]) == "1"
    assert str(client.get_registered_model(model_name).aliases["previous"]) == "2"

    failed = train_and_register(
        flat,
        minimum_training_years=8,
        horizon=2,
        tracking_uri=uri,
        artifact_location=artifacts,
        experiment_name="test-mlops",
        registered_model_name=model_name,
    )
    assert failed["quality_gate"]["passed"] is False
    assert failed["quality_gate"]["candidate_model"] == "last_value"
    assert failed["quality_gate"]["reasons"]
    failed_version = client.get_model_version(model_name, "3")
    assert failed_version.tags["quality_gate"] == "failed"
    with pytest.raises(ValueError, match="quality gate"):
        promote_registered_version(
            "3", bundle_output=bundle_path, tracking_uri=uri, registered_model_name=model_name
        )
    assert str(client.get_registered_model(model_name).aliases["champion"]) == "1"


def test_forecast_logs_prediction_and_delayed_labels_are_evaluated(tmp_path, monkeypatch) -> None:
    bundle = {
        "bundle_version": 1,
        "created_at_utc": "2026-01-01T00:00:00+00:00",
        "model_name": "linear_ols",
        "model_version": "42",
        "run_id": "run-42",
        "model": {"type": "linear_ols", "coef": 2.0, "intercept": -4000.0},
        "training": {
            "query": "test query",
            "source": "OpenAlex",
            "language_basis": "provider metadata",
            "year_min": 2010,
            "year_max": 2025,
            "observations": 16,
            "horizon": 2,
        },
        "metrics": [],
        "warning": "Extrapolation indicative.",
    }
    bundle_path = tmp_path / "forecast_bundle.json"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    db_path = tmp_path / "forecast.db"
    original_bundle = analyse.settings.forecast_bundle_path
    original_db = analyse.settings.forecast_prediction_db
    analyse.settings.forecast_bundle_path = bundle_path
    analyse.settings.forecast_prediction_db = db_path

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=analyse.app), base_url="http://analyse"
        ) as client:
            ready = await client.get("/ready")
            response = await client.post("/api/forecast", json={"query": "test query"})
            metrics = await client.get("/metrics")
            return ready, response, metrics

    try:
        ready, response, metrics = asyncio.run(scenario())
    finally:
        analyse.settings.forecast_bundle_path = original_bundle
        analyse.settings.forecast_prediction_db = original_db

    assert ready.status_code == 200
    assert ready.json()["ready"] is True and ready.json()["model_version"] == "42"
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["mode"] == "frozen" and payload["model_version"] == "42"
    assert payload["request_id"]
    assert db_path.is_file()
    assert "scilens_forecast_requests_total" in metrics.text
    assert "scilens_forecast_duration_seconds" in metrics.text

    labels = tmp_path / "labels.csv"
    rows = []
    for item in payload["forecast"]:
        rows.append({
            "request_id": payload["request_id"],
            "target_year": item["year"],
            "actual_count": item["predicted_count"] + 10,
        })
    pd.DataFrame(rows).to_csv(labels, index=False)
    report = evaluate_predictions(db_path, labels)
    assert report["matched_rows"] == 2
    assert report["coverage_rows"] == 1.0
    assert report["performance_known"] is True
    group = report["by_model_version"][0]
    assert group["model_version"] == "42" and group["mode"] == "frozen"
    assert group["mae"] == pytest.approx(10.0)

    duplicate = tmp_path / "duplicate_labels.csv"
    pd.DataFrame(rows + rows[:1]).to_csv(duplicate, index=False)
    with pytest.raises(ValueError, match="dupliqué"):
        evaluate_predictions(db_path, duplicate)


def test_sqlite_logging_retries_shortly_and_logs_real_error(tmp_path, monkeypatch, caplog) -> None:
    db_path = tmp_path / "forecast.db"
    monkeypatch.setattr(analyse.settings, "forecast_prediction_db", db_path)
    monkeypatch.setattr(analyse.time, "sleep", lambda _: None)
    real_connect = sqlite3.connect
    calls = {"count": 0}

    def flaky_connect(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(analyse.sqlite3, "connect", flaky_connect)
    with caplog.at_level(logging.WARNING):
        analyse._record_forecast_prediction(_prediction_payload("req-retry"), 0.042)
        analyse._record_forecast_prediction(_prediction_payload("req-second"), 0.043)

    assert calls["count"] == 3
    assert "database is locked" in caplog.text
    assert "tentative 1/3" in caplog.text
    with real_connect(db_path) as connection:
        rows = connection.execute("SELECT request_id FROM forecast_predictions ORDER BY rowid").fetchall()
    assert rows == [("req-retry",), ("req-second",)]


def test_sqlite_logging_failure_logs_real_error_and_keeps_response(tmp_path, monkeypatch, caplog) -> None:
    db_path = tmp_path / "forecast.db"
    monkeypatch.setattr(analyse.settings, "forecast_prediction_db", db_path)
    sleeps = []
    monkeypatch.setattr(analyse.time, "sleep", lambda seconds: sleeps.append(seconds))

    def broken_connect(*args, **kwargs):
        raise sqlite3.OperationalError("attempt to write a readonly database")

    monkeypatch.setattr(analyse.sqlite3, "connect", broken_connect)
    with caplog.at_level(logging.WARNING):
        analyse._record_forecast_prediction(_prediction_payload("req-fail"), 0.01)

    assert len(sleeps) == 2
    assert "attempt to write a readonly database" in caplog.text
    assert "tentative 1/3" in caplog.text and "tentative 2/3" in caplog.text
    assert "impossible après 3 tentative(s)" in caplog.text
    assert any(record.levelno >= logging.ERROR for record in caplog.records)


def test_drift_report_flags_simulated_shift_without_claiming_performance_loss(tmp_path) -> None:
    reference = tmp_path / "reference.csv"
    _write_series(reference, [100 + index * 2 for index in range(16)])
    report = compute_drift(
        reference, None, output_dir=tmp_path / "reports", use_evidently=False
    )
    assert report["simulated"] is True
    assert report["simulation_multiplier"] == pytest.approx(9.0)
    assert report["alert"] is True
    assert report["performance_known"] is False
    assert report["html_path"] and (tmp_path / "reports" / "drift.html").is_file()
    saved = json.loads((tmp_path / "reports" / "drift.json").read_text(encoding="utf-8"))
    assert saved["ks_pvalues"]["article_count"] < report["threshold"]

    current = tmp_path / "current.csv"
    _write_series(current, [100 + index * 2 for index in range(16)])
    identical = compute_drift(
        reference, current, output_dir=tmp_path / "reports_same", use_evidently=False
    )
    assert identical["simulated"] is False and identical["alert"] is False

    too_short = tmp_path / "short.csv"
    _write_series(too_short, [100, 101, 102, 103])
    with pytest.raises(ValueError, match="Au moins 8 observations"):
        compute_drift(too_short, None, output_dir=tmp_path / "reports_short", use_evidently=False)


def test_evidently_fallback_is_explicit_for_disabled_or_unsupported_python(tmp_path, monkeypatch) -> None:
    reference = tmp_path / "reference.csv"
    _write_series(reference, [100 + index * 2 for index in range(16)])
    disabled = compute_drift(
        reference, None, output_dir=tmp_path / "disabled", use_evidently=False
    )
    assert disabled["evidently_available"] is False
    assert disabled["evidently_status"] == "disabled"
    assert "désactivé" in disabled["evidently_note"]

    monkeypatch.setattr(monitor_drift, "_supports_evidently", lambda: False)
    unsupported = compute_drift(
        reference, None, output_dir=tmp_path / "unsupported", use_evidently=True
    )
    assert unsupported["evidently_available"] is False
    assert unsupported["evidently_status"] == "unsupported_python"
    assert "Python 3.12" in unsupported["evidently_note"]
    html_text = (tmp_path / "unsupported" / "drift.html").read_text(encoding="utf-8")
    assert "Repli KS" in html_text and "Python 3.12" in html_text


def test_evidently_runtime_error_is_not_masked(tmp_path, monkeypatch) -> None:
    reference = tmp_path / "reference.csv"
    _write_series(reference, [100 + index * 2 for index in range(16)])
    monkeypatch.setattr(monitor_drift, "_supports_evidently", lambda: True)

    def broken_report(*args, **kwargs):
        raise RuntimeError("panne simulée Evidently")

    monkeypatch.setattr(monitor_drift, "_write_evidently_report", broken_report)
    output_dir = tmp_path / "broken"
    with pytest.raises(RuntimeError, match="Evidently"):
        compute_drift(reference, None, output_dir=output_dir, use_evidently=True)
    saved = json.loads((output_dir / "drift.json").read_text(encoding="utf-8"))
    assert saved["evidently_available"] is False
    assert saved["evidently_status"] == "error"
    assert "panne simulée Evidently" in saved["evidently_error"]
    html_text = (output_dir / "drift.html").read_text(encoding="utf-8")
    assert "panne simulée Evidently" in html_text


@pytest.mark.skipif(
    sys.version_info < (3, 12), reason="Evidently 0.7 est validé sur Python 3.12+"
)
def test_evidently_report_is_really_generated_on_python_312(tmp_path) -> None:
    reference = tmp_path / "reference.csv"
    _write_series(reference, [100 + index * 2 for index in range(16)])
    report = compute_drift(reference, None, output_dir=tmp_path / "evidently")
    assert report["evidently_available"] is True
    assert report["evidently_status"] == "generated"
    assert "evidently_error" not in report
    html_text = (tmp_path / "evidently" / "drift.html").read_text(encoding="utf-8")
    assert "data drift" in html_text.lower()
    assert "article_count" in html_text
    saved = json.loads((tmp_path / "evidently" / "drift.json").read_text(encoding="utf-8"))
    assert saved["evidently_status"] == "generated" and saved["evidently_available"] is True
