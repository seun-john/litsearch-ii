"""OpenAlex: broad coverage, citation links and open-access locations. No key needed."""

from __future__ import annotations

from typing import Any

from ..http import Http
from ..identifiers import Identifier
from ..models import LitSearchError, Paper, clean_text, normalise_doi, normalise_pmcid, pages_from

BASE = "https://api.openalex.org"
FIELDS = (
    "id,doi,title,publication_year,cited_by_count,open_access,authorships,primary_location,"
    "abstract_inverted_index,type,ids,referenced_works,related_works,biblio"
)
NAME = "openalex"


def rebuild_abstract(index: dict[str, list[int]] | None) -> str | None:
    """OpenAlex ships abstracts as {word: [positions]}; put them back in order."""
    if not index:
        return None
    slots: dict[int, str] = {}
    for word, positions in index.items():
        for pos in positions:
            slots[pos] = word
    return " ".join(slots[i] for i in sorted(slots)) or None


def to_paper(work: dict[str, Any]) -> Paper:
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    access = work.get("open_access") or {}
    ids = {"openalex": str(work.get("id", "")).rsplit("/", 1)[-1]}
    raw_ids = work.get("ids") or {}
    if raw_ids.get("pmid"):
        ids["pmid"] = str(raw_ids["pmid"]).rstrip("/").rsplit("/", 1)[-1]
    # OpenAlex writes PMCIDs as ".../pmc/articles/6713488", without the "PMC" that Europe PMC
    # needs; without the prefix, full text was never fetched for papers looked up by DOI.
    pmcid = normalise_pmcid(raw_ids.get("pmcid"))
    if pmcid:
        ids["pmcid"] = pmcid
    doi = normalise_doi(work.get("doi"))
    biblio = work.get("biblio") or {}
    return Paper(
        title=clean_text(work.get("title")) or "(untitled)",
        authors=[
            a["author"]["display_name"]
            for a in work.get("authorships", [])
            if (a.get("author") or {}).get("display_name")
        ],
        year=work.get("publication_year"),
        venue=source.get("display_name"),
        doi=doi,
        abstract=clean_text(rebuild_abstract(work.get("abstract_inverted_index"))),
        citations=work.get("cited_by_count"),
        is_open_access=access.get("is_oa"),
        open_access_url=access.get("oa_url"),
        url=location.get("landing_page_url") or (f"https://doi.org/{doi}" if doi else None),
        type=work.get("type"),
        volume=biblio.get("volume") or None,
        issue=biblio.get("issue") or None,
        pages=pages_from(biblio.get("first_page"), biblio.get("last_page")),
        ids=ids,
        sources=[NAME],
    )


def _filters(
    year_from: int | None, year_to: int | None, open_access_only: bool, country: str | None
) -> str:
    parts = []
    if year_from or year_to:
        parts.append(f"publication_year:{year_from or ''}-{year_to or ''}")
    if open_access_only:
        parts.append("is_oa:true")
    if country:
        parts.append(f"authorships.institutions.country_code:{country.upper()}")
    return ",".join(parts)


async def search(
    http: Http,
    query: str,
    limit: int,
    *,
    year_from: int | None = None,
    year_to: int | None = None,
    open_access_only: bool = False,
    country: str | None = None,
) -> list[Paper]:
    data = await http.get(
        f"{BASE}/works",
        {
            "search": query,
            "per-page": limit,
            "select": FIELDS,
            "filter": _filters(year_from, year_to, open_access_only, country) or None,
        },
    )
    return [to_paper(w) for w in data.get("results", [])]


def _work_path(ident: Identifier) -> str:
    if ident.kind == "openalex":
        return ident.value
    doi = ident.doi_form()
    if doi:
        return f"doi:{doi}"
    if ident.kind == "pmid":
        return f"pmid:{ident.value}"
    if ident.kind == "pmcid":
        return f"pmcid:{ident.value}"
    raise LitSearchError(f"OpenAlex cannot look up a {ident.kind} identifier")


async def get_work(http: Http, ident: Identifier) -> dict[str, Any]:
    return dict(await http.get(f"{BASE}/works/{_work_path(ident)}", {"select": FIELDS}))


async def get(http: Http, ident: Identifier) -> Paper:
    return to_paper(await get_work(http, ident))


CITING_SORT = {
    "most_cited": "cited_by_count:desc",
    "newest": "publication_date:desc",
    "oldest": "publication_date:asc",
}


async def citing_page(
    http: Http, ident: Identifier, limit: int, *, page: int = 1, sort: str = "most_cited"
) -> tuple[list[Paper], int | None]:
    """One page of citing papers and the total number OpenAlex knows of."""
    if sort not in CITING_SORT:
        raise LitSearchError(f"sort must be one of: {', '.join(CITING_SORT)}")
    work = await get_work(http, ident)
    short = str(work["id"]).rsplit("/", 1)[-1]
    data = await http.get(
        f"{BASE}/works",
        {
            "filter": f"cites:{short}",
            "per-page": limit,
            "page": page if page > 1 else None,
            "select": FIELDS,
            "sort": CITING_SORT[sort],
        },
    )
    total = (data.get("meta") or {}).get("count")
    return [to_paper(w) for w in data.get("results", [])], total


async def citing(http: Http, ident: Identifier, limit: int) -> list[Paper]:
    return (await citing_page(http, ident, limit))[0]


async def _many(http: Http, urls: list[str], limit: int, offset: int = 0) -> list[Paper]:
    ids = [u.rsplit("/", 1)[-1] for u in urls[offset : offset + limit]]
    if not ids:
        return []
    data = await http.get(
        f"{BASE}/works",
        {"filter": "openalex:" + "|".join(ids), "per-page": min(len(ids), 100), "select": FIELDS},
    )
    # Keep the order of the reference list rather than OpenAlex's result order.
    papers = [to_paper(w) for w in data.get("results", [])]
    rank = {ident: n for n, ident in enumerate(ids)}
    return sorted(papers, key=lambda p: rank.get(p.ids.get("openalex") or "", len(ids)))


async def references_page(
    http: Http, ident: Identifier, limit: int, *, page: int = 1
) -> tuple[list[Paper], int]:
    """One page of the reference list, in its own order, and the list's full length."""
    work = await get_work(http, ident)
    urls = work.get("referenced_works", [])
    size = min(limit, 100)
    return await _many(http, urls, size, (page - 1) * size), len(urls)


async def references(http: Http, ident: Identifier, limit: int) -> list[Paper]:
    return (await references_page(http, ident, limit))[0]


async def related(http: Http, ident: Identifier, limit: int) -> list[Paper]:
    work = await get_work(http, ident)
    return await _many(http, work.get("related_works", []), min(limit, 100))
