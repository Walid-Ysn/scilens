"""Analyse des publications : uniquement des notices réelles, aucun texte généré."""
from __future__ import annotations


def analyse(results: list[dict], year_min: int, year_max: int, require_pdf: bool, limit: int) -> dict:
    """Garde les publications de la période (avec PDF si demandé) et retire les doublons."""
    seen = set()
    unique = []
    for result in results:
        year = result.get("year")
        if year is not None and not year_min <= int(year) <= year_max:
            continue
        if require_pdf and not result.get("pdf_url"):
            continue
        key = (result.get("doi") or (result.get("title") or "").lower()).rstrip("/").lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(result)
    return {"total": len(unique), "results": unique[:limit]}
