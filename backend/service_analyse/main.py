from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections import defaultdict
from math import sqrt
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from langdetect import DetectorFactory, LangDetectException, detect_langs
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DetectorFactory.seed = 0

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    service_name: str = "service-analyse"
    openalex_api_url: str = "https://api.openalex.org/works"
    crossref_api_url: str = "https://api.crossref.org/works"
    source_timeout_seconds: float = Field(default=15.0, gt=0, le=60)


settings = Settings()
app = FastAPI(title=f"SciLens — {settings.service_name}", version="0.2.0", description="Recherche scientifique et synthèses bibliographiques.")

DOMAINS = {
    "ai": "Intelligence artificielle",
    "medicine": "Médecine",
    "computer_science": "Informatique",
    "biology": "Biologie",
    "engineering": "Ingénierie",
    "social_sciences": "Sciences sociales",
    "other": "Toutes disciplines",
}
STOPWORDS = set("the and for with from this that into using based study studies article research results method methods we our their they these those are was were have has can may show shows found findings about between among through over under than then also not but les des une dans pour avec par sur aux cette cet ces qui que est sont leur leurs cette étude études résultats résultat méthode méthodes nous notre leurs été entre dans comme plus moins selon ainsi aussi peut peuvent article articles recherche de du la le un une et en au aux d l".split())


def fetch_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "SciLensMVP/0.1 (educational literature search)"})
    try:
        with urllib.request.urlopen(request, timeout=settings.source_timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"La source documentaire a répondu avec le code {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="La source est momentanément indisponible. Réessayez dans quelques instants.") from exc


def detect_article_language(title: str, abstract: str) -> str | None:
    """Classify the article text locally; provider language metadata can be wrong or missing."""
    text = clean_markup(f"{title or ''}. {abstract or ''}")
    if len(re.findall(r"[A-Za-zÀ-ÿ]", text)) < 60:
        return None
    try:
        candidate = detect_langs(text)[0]
    except (LangDetectException, IndexError):
        return None
    if candidate.prob < 0.80 or candidate.lang not in {"en", "fr"}:
        return None
    return candidate.lang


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
        "filter": f"from_publication_date:{year_min}-01-01,to_publication_date:{year_max}-12-31,language:en|fr",
        "per_page": 50,
        "sort": "relevance_score:desc",
    })
    payload = fetch_json(f"{settings.openalex_api_url}?{params}")
    output = []
    for item in payload.get("results", []):
        locations = item.get("locations") or []
        location = item.get("primary_location") or {}
        source = (location.get("source") or {}).get("display_name") or "OpenAlex"
        best_oa = next((loc for loc in locations if loc.get("is_oa") and (loc.get("pdf_url") or loc.get("landing_page_url"))), None)
        doi = item.get("doi") or ""
        title = item.get("title") or "Titre indisponible"
        abstract = reconstruct_abstract(item.get("abstract_inverted_index"))
        language = detect_article_language(title, abstract)
        output.append({
            "id": item.get("id", ""), "doi": doi, "title": title,
            "authors": authors_openalex(item.get("authorships")), "year": item.get("publication_year"),
            "abstract": abstract, "source": source, "provider": "OpenAlex",
            "url": (best_oa or {}).get("landing_page_url") or doi or item.get("id"),
            "pdf_url": (best_oa or {}).get("pdf_url"), "is_open_access": bool((item.get("open_access") or {}).get("is_oa")),
            "cited_by_count": item.get("cited_by_count", 0), "type": item.get("type", "publication"),
            "language": language,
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
        "select": "DOI,title,author,published,container-title,abstract,URL,type,language",
    })
    payload = fetch_json(f"{settings.crossref_api_url}?{params}")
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
        title = (item.get("title") or ["Titre indisponible"])[0]
        abstract = clean_markup(item.get("abstract", ""))
        language = detect_article_language(title, abstract)
        output.append({
            "id": doi or item.get("URL", ""), "doi": f"https://doi.org/{doi}" if doi else "",
            "title": title, "authors": names, "year": year,
            "abstract": abstract,
            "source": (item.get("container-title") or ["Crossref"])[0], "provider": "Crossref",
            "url": item.get("URL") or (f"https://doi.org/{doi}" if doi else ""), "pdf_url": None,
            "is_open_access": False, "cited_by_count": 0, "type": item.get("type", "publication"),
            "language": language,
        })
    return output


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "SciLens API", "version": "0.2.0"}


@app.get("/api/domains")
def domains() -> dict:
    return {"domains": DOMAINS}


@app.get("/api/search")
def search(
    q: str = Query(min_length=2, max_length=240),
    domain: str = "ai",
    year_min: int = Query(default=2018, ge=1900, le=2035),
    year_max: int = Query(default=2026, ge=1900, le=2035),
    source: Literal["openalex", "crossref"] = "openalex",
    limit: int = Query(default=10, ge=1, le=50),
) -> dict:
    if year_min > year_max:
        raise HTTPException(status_code=422, detail="L’année minimale doit être inférieure ou égale à l’année maximale.")
    if domain not in DOMAINS:
        raise HTTPException(status_code=422, detail="Domaine inconnu.")
    search_query = q.strip()
    if not search_query:
        raise HTTPException(status_code=422, detail="Saisissez un sujet ou des mots-clés.")
    results = search_openalex(search_query, year_min, year_max) if source == "openalex" else search_crossref(search_query, year_min, year_max)
    results = [r for r in results if r.get("language") in {"en", "fr"} and (r.get("year") is None or year_min <= int(r["year"]) <= year_max)]
    seen = set()
    unique = []
    for result in results:
        key = (result.get("doi") or result.get("title", "").lower()).rstrip("/").lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(result)
    return {"query": search_query, "domain": domain, "source": source, "total": len(unique), "limit": limit, "results": unique[:limit]}


class SummaryRequest(BaseModel):
    articles: list[dict] = Field(min_length=1, max_length=50)
    mode: Literal["individual", "synthesis", "trends"] = "individual"


def words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[\wÀ-ÿ-]{3,}", text, re.UNICODE) if w.lower() not in STOPWORDS]


def rank_sentences(text: str, title: str = "", limit: int = 3) -> list[str]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if len(s.strip()) > 35]
    if not sentences:
        return []
    term_freq = Counter(words(text))
    title_terms = set(words(title))
    ranked = []
    for index, sentence in enumerate(sentences):
        tokens = words(sentence)
        score = sum(term_freq[t] for t in set(tokens)) + 2.5 * len(set(tokens) & title_terms)
        if 70 <= len(sentence) <= 420:
            score += 2
        score -= abs(index - 1) * 0.15
        ranked.append((score, index, sentence))
    chosen = sorted(ranked, reverse=True)[:limit]
    return [sentence for _, _, sentence in sorted(chosen, key=lambda item: item[1])]


@app.post("/api/summarize")
def summarize(body: SummaryRequest) -> dict:
    articles = body.articles
    if body.mode == "individual":
        article = articles[0]
        abstract = article.get("abstract", "")
        sentences = rank_sentences(abstract, article.get("title", ""), 4)
        if not sentences:
            raise HTTPException(status_code=422, detail="Aucun résumé bibliographique exploitable n’est disponible pour cet article.")
        return {
            "mode": "extractif", "basis": "Résumé bibliographique fourni par la source ; texte intégral non analysé.",
            "text": " ".join(sentences), "references": [{"title": article.get("title"), "url": article.get("url"), "doi": article.get("doi")}],
        }
    if body.mode == "trends":
        yearly: dict[int, int] = defaultdict(int)
        term_years: dict[str, set[int]] = defaultdict(set)
        for article in articles:
            year = article.get("year")
            if isinstance(year, int) and 1900 <= year <= 2035:
                yearly[year] += 1
                term_years.update({word: term_years[word] | {year} for word in set(words(f"{article.get('title', '')} {article.get('abstract', '')}"))})
        if len(yearly) < 2:
            raise HTTPException(status_code=422, detail="Il faut des articles datés sur au moins deux années différentes pour estimer une tendance.")
        xs = sorted(yearly)
        mean_x = sum(xs) / len(xs)
        mean_y = sum(yearly[x] for x in xs) / len(xs)
        denom = sum((x - mean_x) ** 2 for x in xs)
        slope = sum((x - mean_x) * (yearly[x] - mean_y) for x in xs) / denom if denom else 0.0
        recent_terms = sorted(((len(years), term) for term, years in term_years.items() if len(years) >= 2), reverse=True)[:8]
        direction = "à la hausse" if slope > 0.1 else "en baisse" if slope < -0.1 else "globalement stable"
        forecast = [max(0, round(mean_y + slope * (year - mean_x), 1)) for year in range(xs[-1] + 1, xs[-1] + 4)]
        details = ", ".join(term for _, term in recent_terms) or "pas de thème récurrent clairement détecté"
        text = (f"Sur les {len(articles)} articles analysés, le volume annuel est {direction} "
                f"(pente linéaire indicative : {slope:+.2f} article/an dans cet échantillon). "
                f"Les termes récurrents observés sont : {details}. "
                f"Prolongation mécanique du signal pour {xs[-1] + 1}–{xs[-1] + 3} : {forecast} publication(s) estimée(s) par an.")
        return {"mode": "trends", "basis": "Projection descriptive par régression linéaire sur les années présentes dans les résultats, sans valeur prédictive validée. Elle est sensible à la requête, à la source, à la limite et aux biais d’indexation.", "text": text, "references": []}
    parts = []
    references = []
    all_sentences = []
    for index, article in enumerate(articles, start=1):
        sentences = rank_sentences(article.get("abstract", ""), article.get("title", ""), 2)
        if sentences:
            all_sentences.extend((sentence, index, article) for sentence in sentences)
            references.append({"index": index, "title": article.get("title"), "url": article.get("url"), "doi": article.get("doi")})
    if not all_sentences:
        raise HTTPException(status_code=422, detail="Les articles sélectionnés ne contiennent pas de résumés exploitables.")
    return {
        "mode": "extractif", "basis": "Synthèse comparative de résumés bibliographiques ; ce MVP n’analyse pas les PDF et ne génère pas de conclusions au-delà des extraits.",
        "text": " ".join(dict.fromkeys(sentence for sentence, _, _ in all_sentences)), "references": references,
    }
