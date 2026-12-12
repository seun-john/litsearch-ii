"""Merge results from several sources into one ranked, de-duplicated list."""

from __future__ import annotations

import math
import re
import unicodedata

from .models import Paper

RRF_K = 60
# Citations only nudge the order. The boost never exceeds the gap between rank 1 and rank 2
# (1/61 - 1/62, about 0.00026), so a highly cited paper cannot jump over a better match.
CITATION_BOOST_MAX = 0.00025
PLACEHOLDER_TITLES = {"", "untitled", "editorial", "correction", "erratum", "corrigendum"}
PMCID = re.compile(r"^PMC\d+$")


def _title_key(title: str) -> str:
    folded = unicodedata.normalize("NFKD", title.casefold())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return re.sub(r"\W+", " ", folded).strip()


def citation_boost(citations: int | None) -> float:
    """A small bonus for citations: full size only at 100,000 citations."""
    return CITATION_BOOST_MAX * min(1.0, math.log10(1 + max(citations or 0, 0)) / 5)


def paper_key(paper: Paper) -> str:
    """DOI when there is one, otherwise the normalised title."""
    return f"doi:{paper.doi}" if paper.doi else f"title:{_title_key(paper.title)}"


def merge(into: Paper, other: Paper) -> Paper:
    """Fold `other` into `into`, keeping whichever side has more information."""
    if into.title == "(untitled)" and other.title != "(untitled)":
        into.title = other.title
    if len(other.authors) > len(into.authors):
        into.authors = other.authors
    into.year = into.year or other.year
    into.venue = into.venue or other.venue
    into.doi = into.doi or other.doi
    if len(other.abstract or "") > len(into.abstract or ""):
        into.abstract = other.abstract
    if other.citations is not None and (into.citations or 0) < other.citations:
        into.citations = other.citations
    if other.is_open_access:
        into.is_open_access = True
    into.open_access_url = into.open_access_url or other.open_access_url
    into.url = into.url or other.url
    into.type = into.type or other.type
    into.volume = into.volume or other.volume
    into.issue = into.issue or other.issue
    into.pages = into.pages or other.pages
    for key, value in other.ids.items():
        # A PMCID must look like "PMC123"; keep the well-formed one whichever source came first.
        if key == "pmcid" and not PMCID.match(into.ids.get("pmcid") or ""):
            if PMCID.match(str(value)) or "pmcid" not in into.ids:
                into.ids["pmcid"] = value
            continue
        into.ids.setdefault(key, value)
    for source in other.sources:
        if source not in into.sources:
            into.sources.append(source)
    return into


def _own_id(paper: Paper, fallback: str) -> str:
    for key in ("openalex", "pmid", "pmcid", "arxiv"):
        if paper.ids.get(key):
            return f"{key}:{paper.ids[key]}"
    return f"url:{paper.url}" if paper.url else fallback


def fuse(ranked_lists: dict[str, list[Paper]], limit: int) -> list[Paper]:
    """Reciprocal-rank fusion across sources, with a capped boost for citation count.

    A paper that several sources rank highly beats one that a single source ranks first.
    Grouping is done in two passes (DOIs first, then titles), so the result does not depend
    on which source answered first.
    """
    entries = [
        (source, rank, paper)
        for source, papers in ranked_lists.items()
        for rank, paper in enumerate(papers, start=1)
    ]
    # Pass 1: every title that belongs to a DOI points at that DOI's group.
    title_to_doi: dict[str, str] = {}
    for _, _, paper in entries:
        tkey = _title_key(paper.title)
        if paper.doi and tkey not in PLACEHOLDER_TITLES:
            title_to_doi.setdefault(tkey, f"doi:{paper.doi}")
    # Pass 2: group each record by DOI, else by a DOI-bearing title, else by its own title.
    merged: dict[str, Paper] = {}
    scores: dict[str, float] = {}
    for n, (source, rank, paper) in enumerate(entries):
        tkey = _title_key(paper.title)
        if paper.doi:
            key = f"doi:{paper.doi}"
        elif tkey in PLACEHOLDER_TITLES:
            key = _own_id(paper, f"record:{source}:{n}")
        else:
            key = title_to_doi.get(tkey) or f"title:{tkey}"
        if key not in merged:
            merged[key] = paper
            scores[key] = 0.0
        else:
            merge(merged[key], paper)
        scores[key] += 1.0 / (RRF_K + rank)
    for key, paper in merged.items():
        paper.score = scores[key] + citation_boost(paper.citations)
    ordered = sorted(merged.values(), key=lambda p: p.score or 0.0, reverse=True)
    return ordered[:limit]
