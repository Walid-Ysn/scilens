"""Query OpenAlex for a sample topic and log the normalized papers as JSON.

Usage: poetry -C backend run python scripts/openalex_search_demo.py "machine learning"
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from service_analyse.main import search_openalex  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("openalex-demo")


def main() -> int:
    query = " ".join(sys.argv[1:]) or "machine learning"
    limit = 5
    papers = search_openalex(query, limit=limit)
    log.info("OpenAlex results for %r: %d papers", query, len(papers))
    for paper in papers:
        log.info(
            "%s",
            json.dumps(
                {
                    "id": paper["id"],
                    "title": paper["title"],
                    "authors": paper["authors"],
                    "year": paper["year"],
                    "abstract": paper["abstract"],
                    "citationCount": paper["cited_by_count"],
                    "url": paper["url"],
                    "isOpenAccess": paper["is_open_access"],
                },
                ensure_ascii=False,
            ),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
