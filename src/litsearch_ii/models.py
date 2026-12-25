"""The one paper shape every source is converted into."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


class LitSearchError(Exception):
    """A problem the caller can act on (bad identifier, unknown paper, source unavailable)."""


@dataclass
class Paper:
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    doi: str | None = None
    abstract: str | None = None
    citations: int | None = None
    is_open_access: bool | None = None
    open_access_url: str | None = None
    url: str | None = None
    type: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None
    ids: dict[str, str] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)
    score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready dict without empty values."""
        raw = {
            "title": self.title,
            "authors": self.authors,
            "year": self.year,
            "venue": self.venue,
            "doi": self.doi,
            "abstract": self.abstract,
            "citations": self.citations,
            "is_open_access": self.is_open_access,
            "open_access_url": self.open_access_url,
            "url": self.url,
            "type": self.type,
            "volume": self.volume,
            "issue": self.issue,
            "pages": self.pages,
            "ids": self.ids,
            "sources": self.sources,
            "score": None if self.score is None else round(self.score, 4),
        }
        return {k: v for k, v in raw.items() if v not in (None, [], {}, "")}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Paper:
        """Rebuild a Paper from `to_dict` output (used by export)."""
        if not isinstance(data, dict) or not str(data.get("title", "")).strip():
            raise LitSearchError("each paper needs at least a title")
        year = data.get("year")
        return cls(
            title=str(data["title"]).strip(),
            authors=[str(a) for a in data.get("authors", []) if str(a).strip()],
            year=int(year) if str(year).isdigit() else None,
            venue=data.get("venue"),
            doi=normalise_doi(data.get("doi")),
            abstract=data.get("abstract"),
            citations=data.get("citations") if isinstance(data.get("citations"), int) else None,
            is_open_access=data.get("is_open_access"),
            open_access_url=data.get("open_access_url"),
            url=data.get("url"),
            type=data.get("type"),
            volume=_opt_str(data.get("volume")),
            issue=_opt_str(data.get("issue")),
            pages=_opt_str(data.get("pages")),
            ids={str(k): str(v) for k, v in (data.get("ids") or {}).items()},
            sources=[str(s) for s in data.get("sources", [])],
        )


def _opt_str(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def pages_from(first: Any, last: Any) -> str | None:
    """'100'-'104' -> '100-104'; a single page (or first == last) -> '100'."""
    a, b = _opt_str(first), _opt_str(last)
    if a and b and a != b:
        return f"{a}-{b}"
    return a or b


def expand_pages(pages: Any) -> str | None:
    """Medline writes '100-4' for pages 100 to 104; spell the last page out in full."""
    text = _opt_str(pages)
    if not text:
        return None
    match = re.fullmatch(r"(\d+)\s*[-\u2013]\s*(\d+)", text)
    if match and len(match.group(2)) < len(match.group(1)):
        first, last = match.groups()
        return f"{first}-{first[: len(first) - len(last)]}{last}"
    return text


PMCID_URL = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:ncbi\.nlm\.nih\.gov/pmc/articles/|pmc\.ncbi\.nlm\.nih\.gov/articles/"
    r"|europepmc\.org/(?:article|abstract)/PMC/)",
    re.I,
)


def normalise_pmcid(value: Any) -> str | None:
    """'6713488', 'pmc6713488' or an NCBI/Europe PMC article URL -> 'PMC6713488'.

    OpenAlex gives PMCIDs as '.../pmc/articles/6713488' with no prefix, and Europe PMC only
    accepts the prefixed form, so every PMCID is normalised on the way in.
    """
    text = PMCID_URL.sub("", str(value or "").strip())
    text = re.sub(r"^pmcid:\s*", "", text, flags=re.I).strip("/ ")
    match = re.fullmatch(r"(?:PMC)?(\d{1,10})", text, re.I)
    return f"PMC{match.group(1)}" if match else None


DOI_PREFIX = re.compile(r"^(?:https?://)?(?:dx\.)?doi\.org/|^doi:\s*", re.I)


def normalise_doi(value: Any) -> str | None:
    """Lowercase DOI without URL or 'doi:' prefix and without trailing punctuation."""
    if not value:
        return None
    text = DOI_PREFIX.sub("", str(value).strip()).rstrip(".,;)").lower()
    return text if re.fullmatch(r"10\.\d+/\S+", text) else None


def clean_text(value: Any) -> str | None:
    """Strip markup and collapse whitespace; None for empty."""
    if value is None:
        return None
    # Block-level tags separate words; inline tags (<b>, <i>, <sup>) must not add spaces.
    text = re.sub(
        r"</?(?:br|p|div|li|ul|ol|h\d|title|sec|jats:p|jats:title|jats:sec)[^>]*>",
        " ",
        str(value),
        flags=re.I,
    )
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def parse_year(value: Any) -> int | None:
    match = re.search(r"(?<!\d)(1[5-9]\d{2}|20\d{2})(?!\d)", str(value or ""))
    return int(match.group()) if match else None
