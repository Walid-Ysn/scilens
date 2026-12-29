"""Surveillance de dérive des entrées des séries annuelles SciLens.

Compare la distribution des comptages annuels et de leur taux de croissance
entre un CSV de référence et un CSV courant (ou un scénario simulé explicite).
Une dérive d’entrée n’est pas une preuve de baisse de qualité : aucun
réentraînement ni changement de champion n’est déclenché automatiquement.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from scipy.stats import ks_2samp

from .compare_models import validate_series
from .data_contract import load_config


def _feature_frame(series: pd.DataFrame) -> pd.DataFrame:
    counts = series["article_count"].astype(float).reset_index(drop=True)
    growth = counts.pct_change().replace([float("inf"), float("-inf")], pd.NA).fillna(0.0)
    return pd.DataFrame({"article_count": counts, "growth_rate": growth})


def _supports_evidently() -> bool:
    """Evidently 0.7 est validé sur Python 3.12+ ; son import est cassé sur 3.11."""
    return sys.version_info >= (3, 12)


def _write_evidently_report(reference: pd.DataFrame, observed: pd.DataFrame, html_path: Path) -> None:
    from evidently import Report
    from evidently.presets import DataDriftPreset

    snapshot = Report([DataDriftPreset()]).run(
        current_data=observed,
        reference_data=reference,
    )
    snapshot.save_html(str(html_path))


def _fallback_report_html(report: dict[str, Any]) -> str:
    rows = "".join(
        f"<tr><td>{html.escape(feature)}</td><td>{p_value:.6g}</td></tr>"
        for feature, p_value in report["ks_pvalues"].items()
    )
    state = "simulées" if report["simulated"] else "réelles"
    alert = "Alerte statistique" if report["alert"] else "Pas d’alerte statistique"
    simulation = (
        f" (décalage multiplicatif simulé ×{report.get('simulation_multiplier', 1):g})"
        if report["simulated"]
        else ""
    )
    detail = report.get("evidently_note") or report.get("evidently_error")
    fallback_detail = (
        f"<p><strong>Repli KS :</strong> {html.escape(str(detail))}</p>" if detail else ""
    )
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><title>SciLens — Dérive des entrées</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;color:#1b2a33}}table{{border-collapse:collapse}}td,th{{border:1px solid #b8c4cc;padding:.45rem .7rem;text-align:left}}</style>
</head><body>
<h1>SciLens — Rapport de dérive des entrées</h1>
<p>Données {state}{simulation} ; comparaison de {report['reference_rows']} années de référence et {report['current_rows']} années courantes.</p>
{fallback_detail}
<p><strong>{alert}</strong> (seuil KS {report['threshold']:.6g}, alpha {report['alpha']}).</p>
<table><thead><tr><th>Caractéristique</th><th>p-value KS</th></tr></thead><tbody>{rows}</tbody></table>
<p>La dérive des entrées n’est pas une preuve de baisse de performance. Aucun réentraînement automatique.</p>
</body></html>
"""


def compute_drift(
    reference_path: Path,
    current_path: Path | None = None,
    *,
    output_dir: Path = Path("reports"),
    config: dict[str, Any] | None = None,
    use_evidently: bool = True,
) -> dict[str, Any]:
    cfg = (config or load_config()).get("drift", {})
    alpha = float(cfg.get("ks_alpha", 0.01))
    minimum = int(cfg.get("min_observations", 8))
    shift_fraction = float(cfg.get("simulation_shift_fraction", 0.25))

    reference_series = validate_series(Path(reference_path))
    reference = _feature_frame(reference_series)
    if len(reference) < minimum:
        raise ValueError(f"Au moins {minimum} observations de référence sont nécessaires.")
    if current_path is not None:
        current_series = validate_series(Path(current_path))
        observed = _feature_frame(current_series)
        current_label = Path(current_path).name
        simulated = False
    else:
        # Scénario synthétique explicite : décalage multiplicatif des comptages.
        observed = reference.copy()
        observed["article_count"] = observed["article_count"] * (1.0 + shift_fraction)
        current_label = "simulation"
        simulated = True
    if len(observed) < minimum:
        raise ValueError(f"Au moins {minimum} observations courantes sont nécessaires.")

    pvalues = {
        column: float(ks_2samp(reference[column], observed[column]).pvalue)
        for column in reference.columns
    }
    threshold = alpha / len(pvalues)
    alert = any(value < threshold for value in pvalues.values())

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    html_path = output_dir / "drift.html"
    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "reference_file": Path(reference_path).name,
        "current_file": current_label,
        "simulated": simulated,
        "simulation_multiplier": float(1.0 + shift_fraction) if simulated else None,
        "reference_rows": int(len(reference)),
        "current_rows": int(len(observed)),
        "features": list(reference.columns),
        "ks_pvalues": pvalues,
        "alpha": alpha,
        "threshold": threshold,
        "alert": bool(alert),
        "performance_known": False,
        "warning": (
            "Une dérive d’entrée ne prouve pas une baisse de performance. "
            "Le test KS dépend de l’effectif ; la série annuelle est courte. "
            "Aucun réentraînement automatique n’est déclenché."
        ),
        "evidently_available": False,
        "evidently_status": "pending",
    }
    error_to_raise: Exception | None = None
    if not use_evidently:
        report["evidently_status"] = "disabled"
        report["evidently_note"] = "Rapport Evidently désactivé ; HTML de repli KS produit."
    elif not _supports_evidently():
        report["evidently_status"] = "unsupported_python"
        report["evidently_note"] = (
            f"Evidently 0.7 n’est pas importable sur Python {sys.version_info.major}.{sys.version_info.minor} ; "
            "repli KS. Utiliser Python 3.12 ou plus récent."
        )
    else:
        try:
            _write_evidently_report(reference, observed, html_path)
        except Exception as exc:
            # Ne pas masquer une panne réelle d’Evidently : écrire le repli pour diagnostic,
            # puis faire échouer l’appel avec l’erreur d’origine chaînée.
            report["evidently_status"] = "error"
            report["evidently_error"] = f"{type(exc).__name__}: {exc}"
            error_to_raise = exc
        else:
            report["evidently_available"] = True
            report["evidently_status"] = "generated"
    if error_to_raise is not None or not report["evidently_available"]:
        html_path.write_text(_fallback_report_html(report), encoding="utf-8")
    (output_dir / "drift.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report["html_path"] = str(html_path)
    report["json_path"] = str(output_dir / "drift.json")
    if error_to_raise is not None:
        raise RuntimeError(
            "Le rapport Evidently a échoué sur Python 3.12+ ; le repli KS est écrit pour diagnostic "
            "mais l’erreur n’est pas masquée."
        ) from error_to_raise
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Produire un rapport de dérive des séries annuelles SciLens.")
    parser.add_argument("--reference", type=Path, default=Path("../data/raw/ai_research_annual.csv"))
    parser.add_argument("--current", type=Path, default=None, help="CSV courant; absent = scénario simulé explicite.")
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--no-evidently", action="store_true", help="Utiliser seulement le contrôle KS et le HTML de repli.")
    args = parser.parse_args()
    report = compute_drift(
        args.reference,
        args.current,
        output_dir=args.output_dir,
        use_evidently=not args.no_evidently,
    )
    state = "données simulées" if report["simulated"] else "données fournies"
    print(f"Rapport HTML : {report['html_path']} ({state})")
    print(
        f"KS p-values : {report['ks_pvalues']} ; seuil {report['threshold']:.6g} ; "
        f"alerte {report['alert']} ; Evidently {report['evidently_available']} "
        f"({report['evidently_status']})."
    )


if __name__ == "__main__":
    main()
