"""Interrogation des sources documentaires (OpenAlex, Crossref)."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from fastapi import HTTPException


def fetch_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "SciLensMVP/0.1 (educational literature search)"})
    try:
        with urllib.request.urlopen(request, timeout=18) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"La source documentaire a répondu avec le code {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="La source est momentanément indisponible. Réessayez dans quelques instants.") from exc


def reconstruct_abstract(inverted: dict | None) -> str:
    if not inverted:
        return ""
    positions: dict[int, str] = {}
    for word, indexes in inverted.items():
        for index in indexes:
            positions[index] = word
    return " ".join(positions[index] for index in sorted(positions))


def authors_openalex(authorships: list[dict] | None) -> list[str]:
    return [a.get("author", {}).get("display_name", "") for a in (authorships or []) if a.get("author", {}).get("display_name")][:8]


def search_openalex(query: str, year_min: int, year_max: int) -> list[dict]:
    params = urllib.parse.urlencode({
        "search": query,
        "filter": f"from_publication_date:{year_min}-01-01,to_publication_date:{year_max}-12-31,open_access.is_oa:true",
        "per_page": 50,
        "sort": "relevance_score:desc",
    })
    payload = fetch_json(f"https://api.openalex.org/works?{params}")
    output = []
    for item in payload.get("results", []):
        locations = item.get("locations") or []
        location = item.get("primary_location") or {}
        source = (location.get("source") or {}).get("display_name") or "OpenAlex"
        oa_locations = [loc for loc in locations if loc.get("is_oa") and (loc.get("pdf_url") or loc.get("landing_page_url"))]
        # Un article peut avoir plusieurs copies libres : on préfère celle qui offre un PDF.
        best_oa = next((loc for loc in oa_locations if loc.get("pdf_url")), oa_locations[0] if oa_locations else None)
        doi = item.get("doi") or ""
        abstract = reconstruct_abstract(item.get("abstract_inverted_index"))
        output.append({
            "id": item.get("id", ""), "doi": doi, "title": item.get("title") or "Titre indisponible",
            "authors": authors_openalex(item.get("authorships")), "year": item.get("publication_year"),
            "abstract": abstract, "source": source, "provider": "OpenAlex",
            "url": (best_oa or {}).get("landing_page_url") or doi or item.get("id"),
            "pdf_url": (best_oa or {}).get("pdf_url"), "is_open_access": bool((item.get("open_access") or {}).get("is_oa")),
            "cited_by_count": item.get("cited_by_count", 0), "type": item.get("type", "publication"),
        })
    return output


def clean_markup(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def search_crossref(query: str, year_min: int, year_max: int) -> list[dict]:
    params = urllib.parse.urlencode({
        "query.bibliographic": query,
        "filter": f"from-pub-date:{year_min}-01-01,until-pub-date:{year_max}-12-31",
        "rows": 50,
        "select": "DOI,title,author,published,container-title,abstract,URL,type",
    })
    payload = fetch_json(f"https://api.crossref.org/works?{params}")
    output = []
    for item in payload.get("message", {}).get("items", []):
        date_parts = (item.get("published") or {}).get("date-parts") or [[]]
        year = date_parts[0][0] if date_parts and date_parts[0] else None
        names = []
        for author in item.get("author", [])[:8]:
            name = " ".join(filter(None, [author.get("given"), author.get("family")])).strip()
            if name:
                names.append(name)
        doi = item.get("DOI", "")
        output.append({
            "id": doi or item.get("URL", ""), "doi": f"https://doi.org/{doi}" if doi else "",
            "title": (item.get("title") or ["Titre indisponible"])[0], "authors": names, "year": year,
            "abstract": clean_markup(item.get("abstract", "")),
            "source": (item.get("container-title") or ["Crossref"])[0], "provider": "Crossref",
            "url": item.get("URL") or (f"https://doi.org/{doi}" if doi else ""), "pdf_url": None,
            "is_open_access": False, "cited_by_count": 0, "type": item.get("type", "publication"),
        })
    return output
