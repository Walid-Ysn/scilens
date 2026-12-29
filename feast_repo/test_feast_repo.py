"""Test d'intégration du dépôt Feast local SciLens."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_DIR = Path(__file__).resolve().parent
RAW_CSV = REPO_DIR.parent / "data" / "raw" / "medical_ml_annual.csv"
QUERY_SLUG = "machine-learning-in-medicine"


def _feast_command() -> list[str]:
    executable = Path(sys.executable).with_name("feast.exe" if os.name == "nt" else "feast")
    if executable.is_file():
        return [str(executable)]
    return [sys.executable, "-m", "feast"]


def test_prepare_apply_historical_and_online(tmp_path) -> None:
    for name in ("feature_store.yaml", "features.py", "prepare.py", "client.py"):
        shutil.copy(REPO_DIR / name, tmp_path / name)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = os.environ.copy()
    env["FEAST_USAGE"] = "false"
    subprocess.run(
        [
            sys.executable,
            "prepare.py",
            "--input",
            str(RAW_CSV),
            "--output",
            str(data_dir / "annual_features.parquet"),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    subprocess.run(
        [*_feast_command(), "apply"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    result = subprocess.run(
        [sys.executable, "client.py", "--repo", str(tmp_path), "--query-slug", QUERY_SLUG],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    records = {}
    for line in result.stdout.splitlines():
        if line.startswith(("historical ", "online ")):
            key, payload = line.split(" ", 1)
            records[key] = json.loads(payload)
    raw = pd.read_csv(RAW_CSV).sort_values("year")
    latest = raw.iloc[-1]
    previous = raw.iloc[-2]
    expected_growth = (float(latest["article_count"]) - float(previous["article_count"])) / float(previous["article_count"])
    for key in ("historical", "online"):
        assert records[key]["latest_year"] == int(latest["year"])
        assert records[key]["article_count"] == pytest.approx(float(latest["article_count"]))
        assert records[key]["growth_rate"] == pytest.approx(expected_growth)
