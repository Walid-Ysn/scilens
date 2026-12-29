"""Valider un CSV annuel SciLens et écrire un rapport de qualité traçable."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .compare_models import validate_series
from .data_contract import file_digest


def validate_file(input_path: Path) -> dict[str, Any]:
    path = Path(input_path)
    if not path.is_file():
        raise FileNotFoundError(f"CSV introuvable : {path}")
    digest = file_digest(path)
    series = validate_series(path)
    report: dict[str, Any] = {
        "valid": True,
        "contract": "pandera",
        "file": path.name,
        "sha256": digest,
        "rows": int(len(series)),
        "query": str(series["query"].iloc[0]),
        "source": str(series["source"].iloc[0]),
        "language_basis": str(series["language_basis"].iloc[0]),
        "year_min": int(series["year"].min()),
        "year_max": int(series["year"].max()),
        "missing": {column: int(count) for column, count in series.isna().sum().items()},
        "article_count": {
            "min": int(series["article_count"].min()),
            "max": int(series["article_count"].max()),
            "total": int(series["article_count"].sum()),
        },
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Valider le contrat de données d’une série annuelle SciLens.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None, help="Rapport JSON de validation.")
    args = parser.parse_args()

    report = validate_file(args.input)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Rapport de validation écrit : {args.output}")
    print(
        f"Contrat valide : {report['rows']} années ({report['year_min']}–{report['year_max']}), "
        f"requête « {report['query']} », sha256 {report['sha256'][:12]}…"
    )


if __name__ == "__main__":
    main()
