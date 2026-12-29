"""Contrat de données Pandera et empreintes pour les séries annuelles SciLens.

Le contrat vérifie la structure et la plausibilité des agrégats OpenAlex.
Il ne prouve pas que les comptages sont représentatifs ni que la langue de
chaque article a été vérifiée localement : cette limite reste dans le CSV.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pandera.pandas as pa

CONFIG_PATH = Path(__file__).with_name("config.json")
MIN_QUERY_LENGTH = 2
YEAR_MIN = 1900
YEAR_MAX = 2100


def load_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def config_digest() -> str:
    return hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest()


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def frame_digest(frame: pd.DataFrame) -> str:
    """Empreinte stable du contenu logique du CSV validé et trié."""
    canonical = frame.to_csv(index=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def data_schema() -> pa.DataFrameSchema:
    non_empty_text = pa.Check(
        lambda series: series.str.strip().str.len() > 0,
        error="Le texte ne doit pas être vide.",
    )
    query_check = pa.Check(
        lambda series: series.str.strip().str.len() >= MIN_QUERY_LENGTH,
        error="La requête doit contenir au moins deux caractères.",
    )
    return pa.DataFrameSchema(
        {
            "query": pa.Column(str, query_check, nullable=False),
            "year": pa.Column(int, pa.Check.in_range(YEAR_MIN, YEAR_MAX), nullable=False, coerce=True),
            "article_count": pa.Column(int, pa.Check.ge(0), nullable=False, coerce=True),
            "source": pa.Column(str, non_empty_text, nullable=False),
            "language_basis": pa.Column(str, non_empty_text, nullable=False),
            # Colonnes présentes dans le CSV du collecteur, absentes des fixtures de test.
            "language_filter": pa.Column(str, nullable=True, required=False),
            "collected_at_utc": pa.Column(str, nullable=True, required=False),
        },
        strict=True,
        coerce=True,
    )


def validate_contract(frame: pd.DataFrame) -> pd.DataFrame:
    """Valider le schéma Pandera et convertir ses erreurs en ValueError lisible."""
    try:
        return data_schema().validate(frame, lazy=True)
    except pa.errors.SchemaErrors as exc:
        failures = exc.failure_cases
        columns = sorted({str(value) for value in failures.get("column", []) if str(value) != "nan"})
        messages = sorted({str(value) for value in failures.get("failure_case", []) if str(value) != "nan"})
        columns_text = ", ".join(columns) or "structure"
        detail = "; ".join(messages[:3])
        raise ValueError(f"Contrat de données invalide ({columns_text}) : {detail}") from exc
    except pa.errors.SchemaError as exc:
        raise ValueError(f"Contrat de données invalide : {exc}") from exc
