"""Export papers as BibTeX, RIS, CSL-JSON or a plain Vancouver reference list."""

from __future__ import annotations

import json
import re
from typing import Any

from .models import LitSearchError, Paper
from .names import Name, ascii_fold, split_name

FORMATS = ("bibtex", "ris", "csl-json", "vancouver")
BIBTEX_SPECIAL = str.maketrans(
    {
        "\\": r"\textbackslash{}",
        "{": r"\{",
        "}": r"\}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
)

# One kind per work, then each format's own word for it.
KINDS = {
    "article": ("article", "JOUR", "article-journal"),
    "book": ("book", "BOOK", "book"),
    "chapter": ("incollection", "CHAP", "chapter"),
    "thesis": ("phdthesis", "THES", "thesis"),
    "report": ("techreport", "RPRT", "report"),
    "conference": ("inproceedings", "CPAPER", "paper-conference"),
    "other": ("misc", "GEN", "article"),
}


def kind_of(paper: Paper) -> str:
    """Map the many source type names (Crossref, OpenAlex, PubMed...) onto one kind."""
    t = (paper.type or "").casefold()
    if "chapter" in t:
        return "chapter"
    if "book" in t or "monograph" in t:
        return "book"
    if "dissertation" in t or "thesis" in t:
        return "thesis"
    if "report" in t:
        return "report"
    if "proceedings" in t or "conference" in t:
        return "conference"
    if "preprint" in t or "posted-content" in t:
        return "other"
    return "article" if paper.venue else "other"


def _names(paper: Paper) -> list[Name]:
    return [n for n in (split_name(a) for a in paper.authors) if n.family]


def _page_range(pages: str | None) -> tuple[str | None, str | None]:
    if not pages:
        return None, None
    first, _, last = re.sub(r"\s+", "", pages).replace("\u2013", "-").partition("-")
    return first or None, last or None


def _ascii_word(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", ascii_fold(text))


def _bib_name(name: Name) -> str:
    """BibTeX's unambiguous "Family, Suffix, Given" form."""
    parts = [name.family] + ([name.suffix] if name.suffix else []) + [name.given]
    return ", ".join(p for p in parts if p)


def bibtex_key(paper: Paper, taken: set[str]) -> str:
    names = _names(paper)
    family = (_ascii_word(names[0].family) if names else "") or "anon"
    first = next((w for w in re.findall(r"[A-Za-z]{4,}", paper.title)), "paper")
    base = f"{family.lower()}{paper.year or 'nd'}{first.lower()}"
    key, n = base, 1
    while key in taken:
        n += 1
        key = f"{base}{n}"
    taken.add(key)
    return key


def to_bibtex(papers: list[Paper]) -> str:
    taken: set[str] = set()
    entries = []
    venue_field = {
        "article": "journal",
        "chapter": "booktitle",
        "conference": "booktitle",
        "thesis": "school",
        "report": "institution",
        "book": "publisher",
    }
    for p in papers:
        kind = kind_of(p)
        names = _names(p)
        first, last = _page_range(p.pages)
        fields = {
            "title": "{" + p.title.translate(BIBTEX_SPECIAL) + "}",
            "author": "{"
            + " and ".join(_bib_name(n) for n in names).translate(BIBTEX_SPECIAL)
            + "}"
            if names
            else None,
            "year": f"{{{p.year}}}" if p.year else None,
            venue_field.get(kind, "howpublished"): (
                "{" + p.venue.translate(BIBTEX_SPECIAL) + "}" if p.venue else None
            ),
            "volume": "{" + p.volume.translate(BIBTEX_SPECIAL) + "}" if p.volume else None,
            "number": "{" + p.issue.translate(BIBTEX_SPECIAL) + "}" if p.issue else None,
            "pages": f"{{{first}--{last}}}"
            if first and last
            else (f"{{{first}}}" if first else None),
            "doi": f"{{{p.doi}}}" if p.doi else None,
            "url": f"{{{p.url}}}" if p.url else None,
        }
        body = ",\n".join(f"  {k} = {v}" for k, v in fields.items() if v)
        entries.append(f"@{KINDS[kind][0]}{{{bibtex_key(p, taken)},\n{body}\n}}")
    return "\n\n".join(entries) + "\n"


def to_ris(papers: list[Paper]) -> str:
    records = []
    for p in papers:
        kind = kind_of(p)
        lines = ["TY  - " + KINDS[kind][1]]
        lines.append(f"TI  - {p.title}")
        for n in _names(p):
            lines.append("AU  - " + ", ".join(x for x in (n.family, n.given, n.suffix) if x))
        if p.year:
            lines.append(f"PY  - {p.year}")
        if p.venue:
            lines.append(f"{'JO' if kind == 'article' else 'T2'}  - {p.venue}")
        first, last = _page_range(p.pages)
        for tag, value in (("VL", p.volume), ("IS", p.issue), ("SP", first), ("EP", last)):
            if value:
                lines.append(f"{tag}  - {value}")
        if p.doi:
            lines.append(f"DO  - {p.doi}")
        if p.url:
            lines.append(f"UR  - {p.url}")
        if p.abstract:
            lines.append(f"AB  - {p.abstract}")
        lines.append("ER  - ")
        records.append("\n".join(lines))
    return "\n\n".join(records) + "\n"


def to_csl_json(papers: list[Paper]) -> str:
    taken: set[str] = set()
    items: list[dict[str, Any]] = []
    for p in papers:
        item: dict[str, Any] = {
            "id": bibtex_key(p, taken),
            "type": KINDS[kind_of(p)][2],
            "title": p.title,
            "author": [
                {"family": n.family, "given": n.given} | ({"suffix": n.suffix} if n.suffix else {})
                for n in _names(p)
            ],
        }
        for key, value in (("volume", p.volume), ("issue", p.issue), ("page", p.pages)):
            if value:
                item[key] = value
        if p.year:
            item["issued"] = {"date-parts": [[p.year]]}
        if p.venue:
            place = "publisher" if kind_of(p) in ("thesis", "report", "book") else "container-title"
            item[place] = p.venue
        if p.doi:
            item["DOI"] = p.doi
        if p.url:
            item["URL"] = p.url
        if p.abstract:
            item["abstract"] = p.abstract
        items.append(item)
    return json.dumps(items, indent=2, ensure_ascii=False) + "\n"


def _vancouver_pages(pages: str | None) -> str | None:
    """'100-104' -> '100-4', the Vancouver habit of dropping repeated leading digits."""
    first, last = _page_range(pages)
    if not first:
        return None
    if not last or last == first:
        return first
    if first.isdigit() and last.isdigit() and len(first) == len(last):
        i = 0
        while i < len(first) - 1 and first[i] == last[i]:
            i += 1
        last = last[i:]
    return f"{first}-{last}"


def to_vancouver(papers: list[Paper]) -> str:
    """A numbered Vancouver list. Every author is listed; there is no "et al."."""
    lines = []
    for number, p in enumerate(papers, start=1):
        names = ", ".join(
            f"{n.family} {n.initials.replace('.', '').replace(' ', '')}".strip()
            + (f" {n.suffix.rstrip('.')}" if n.suffix else "")
            for n in _names(p)
        )
        parts = [f"{names}." if names else "", p.title.rstrip(".") + "."]
        source = p.venue or ""
        if p.year:
            source += f". {p.year}" if source else str(p.year)
        if p.volume:
            source += f";{p.volume}"
        if p.issue:
            source += f"({p.issue})"
        pages = _vancouver_pages(p.pages)
        if pages:
            source += f":{pages}"
        if source:
            parts.append(source + ".")
        if p.doi:
            parts.append(f"doi:{p.doi}")
        lines.append(f"{number}. " + " ".join(x for x in parts if x))
    return "\n".join(lines) + "\n"


def export(papers: list[dict[str, Any]], fmt: str) -> str:
    if fmt not in FORMATS:
        raise LitSearchError(f"format must be one of: {', '.join(FORMATS)}")
    if not papers:
        raise LitSearchError("no papers to export")
    parsed = [Paper.from_dict(p) for p in papers]
    writers = {
        "bibtex": to_bibtex,
        "ris": to_ris,
        "csl-json": to_csl_json,
        "vancouver": to_vancouver,
    }
    return writers[fmt](parsed)
