"""Regression tests for the December 2026 review (one block per reported bug)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from litsearch_ii import service
from litsearch_ii.aggregate import fuse, merge
from litsearch_ii.auth import (
    RequireSharedSecret,
    check_http_config,
    presented_secret,
    secrets_match,
)
from litsearch_ii.export import export
from litsearch_ii.identifiers import parse_identifier
from litsearch_ii.models import LitSearchError, Paper, normalise_pmcid
from litsearch_ii.names import ascii_fold, split_name
from litsearch_ii.sources import crossref, europepmc, openalex, pubmed
from litsearch_ii.verify import compare
from tests.conftest import EPMC, PMC_XML, Mock, cr_item, oa_work


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# -- 1. PMCID prefix -----------------------------------------------------------------------

REAL_OA_PMCID = {"pmcid": "https://www.ncbi.nlm.nih.gov/pmc/articles/555"}


def test_openalex_pmcid_url_gets_the_pmc_prefix() -> None:
    paper = openalex.to_paper(oa_work(ids=REAL_OA_PMCID))
    assert paper.ids["pmcid"] == "PMC555"


@pytest.mark.parametrize(
    "raw",
    [
        "555",
        "PMC555",
        "pmc555",
        "pmcid:PMC555",
        "https://www.ncbi.nlm.nih.gov/pmc/articles/555",
        "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC555/",
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC555/",
    ],
)
def test_normalise_pmcid(raw: str) -> None:
    assert normalise_pmcid(raw) == "PMC555"


def test_merge_prefers_the_well_formed_pmcid() -> None:
    a = Paper(title="T", ids={"pmcid": "555"})
    merge(a, Paper(title="T", ids={"pmcid": "PMC555"}))
    assert a.ids["pmcid"] == "PMC555"


def test_fulltext_by_doi_reaches_europe_pmc_with_the_real_openalex_shape(mock: Mock) -> None:
    mock.add("api.openalex.org/works/doi:10.1/a", oa_work(ids=REAL_OA_PMCID))
    mock.add("api.crossref.org", {"message": cr_item()})
    mock.add("europepmc/webservices/rest/PMC555/fullTextXML", PMC_XML)
    mock.add("europepmc/webservices/rest/search", {"resultList": {"result": []}})
    got = run(service.fulltext(mock.http(), "10.1/a", 2000))
    assert got["available"] is True and got["pmcid"] == "PMC555"
    assert any("PMC555/fullTextXML" in str(c.url) for c in mock.calls)


# -- 2. Citation boost ---------------------------------------------------------------------


def test_citations_never_beat_a_better_rank() -> None:
    filler = [Paper(title=f"filler {i}", doi=f"10.9/{i}", citations=0) for i in range(29)]
    classic = Paper(title="Off-topic classic", doi="10.9/classic", citations=20_000)
    hit = Paper(title="Exact on-topic hit", doi="10.9/hit", citations=0)
    ranked = fuse({"openalex": [*filler, classic], "pubmed": [hit]}, 50)
    titles = [p.title for p in ranked]
    assert titles.index("Exact on-topic hit") < titles.index("Off-topic classic")
    # Rank 1 with no citations still beats rank 2 with a hundred thousand.
    top = fuse(
        {
            "x": [
                Paper(title="first", doi="10.9/a"),
                Paper(title="second", doi="10.9/b", citations=100_000),
            ]
        },
        5,
    )
    assert [p.title for p in top] == ["first", "second"]


def test_citations_still_break_ties() -> None:
    a = Paper(title="cited", doi="10.9/a", citations=500)
    b = Paper(title="uncited", doi="10.9/b", citations=0)
    ranked = fuse({"one": [b], "two": [a]}, 5)
    assert [p.title for p in ranked] == ["cited", "uncited"]


# -- 3. Totals and paging ------------------------------------------------------------------


def test_citing_papers_report_the_true_total_and_page(mock: Mock) -> None:
    mock.add("api.openalex.org/works/doi:10.1/a", oa_work())
    mock.add(
        "api.openalex.org/works",
        {"meta": {"count": 68}, "results": [oa_work(i, f"c{i}", f"10.2/{i}") for i in range(10)]},
    )
    got = run(service.citing_papers(mock.http(), "10.1/a", 10))
    assert (got["count"], got["total"], got["showing"], got["next_page"]) == (
        10,
        68,
        "1-10 of 68",
        2,
    )
    last = run(service.citing_papers(mock.http(), "10.1/a", 10, page=7, sort="newest"))
    params = mock.calls[-1].url.params
    assert params["page"] == "7" and params["sort"] == "publication_date:desc"
    assert last["total"] == 68 and "next_page" not in last
    with pytest.raises(LitSearchError, match="sort"):
        run(service.citing_papers(mock.http(), "10.1/a", 10, sort="random"))
    with pytest.raises(LitSearchError, match="page"):
        run(service.citing_papers(mock.http(), "10.1/a", 10, page=0))


def test_references_page_in_list_order_with_total(mock: Mock) -> None:
    refs = [f"https://openalex.org/W{100 + i}" for i in range(30)]
    mock.add("api.openalex.org/works/doi:10.1/a", oa_work(referenced_works=refs))

    def answer(request: httpx.Request) -> httpx.Response:
        wanted = request.url.params["filter"].removeprefix("openalex:").split("|")
        # OpenAlex does not keep the requested order; reverse to prove we restore it.
        return httpx.Response(
            200, json={"results": [oa_work(int(w[1:]), w, None) for w in reversed(wanted)]}
        )

    mock.add("api.openalex.org/works?", answer)
    got = run(service.referenced_papers(mock.http(), "10.1/a", 10, page=3))
    assert mock.calls[-1].url.params["filter"] == "openalex:" + "|".join(
        f"W{120 + i}" for i in range(10)
    )
    assert [p["title"] for p in got["papers"]] == [f"W{120 + i}" for i in range(10)]
    assert got["total"] == 30 and got["showing"] == "21-30 of 30" and "next_page" not in got


# -- 4. Dedupe independent of order --------------------------------------------------------


@pytest.mark.parametrize("order", [("openalex", "crossref"), ("crossref", "openalex")])
def test_no_doi_copy_merges_with_doi_copy_in_any_order(order: tuple[str, str]) -> None:
    copies = {
        "openalex": [Paper(title="Malaria in Ibadan", sources=["openalex"])],
        "crossref": [Paper(title="Malaria in Ibadan.", doi="10.1/m", sources=["crossref"])],
    }
    ranked = fuse({name: copies[name] for name in order}, 10)
    assert len(ranked) == 1 and ranked[0].doi == "10.1/m"


def test_untitled_records_are_not_merged() -> None:
    papers = [Paper(title="(untitled)", ids={"pmid": str(n)}) for n in (1, 2, 3)]
    assert len(fuse({"pubmed": papers}, 10)) == 3


# -- 5. Vancouver authors in verify --------------------------------------------------------


def test_vancouver_author_lists_match_their_record() -> None:
    record = Paper(
        title="Knowledge of Lassa fever",
        authors=["Akinola A. Fatiregun", "Adeyemi S. Ojo", "Ade E. Bamgboye"],
        year=2009,
    )
    cited = ["Fatiregun AA", "Ojo AS", "Bamgboye AE"]
    assert compare(record, "Knowledge of Lassa fever", cited, 2009) == {}


@pytest.mark.parametrize(
    ("raw", "family", "given"),
    [
        ("Fatiregun AA", "Fatiregun", "A. A."),
        ("AO Olajide", "Olajide", "A. O."),
        ("Ada Lovelace", "Lovelace", "Ada"),
        ("Turing, Alan", "Turing", "Alan"),
        ("OLAYIWOLA, Faderera", "Olayiwola", "Faderera"),
        ("Jan van der Berg", "van der Berg", "Jan"),
    ],
)
def test_split_name(raw: str, family: str, given: str) -> None:
    name = split_name(raw)
    assert (name.family, name.given) == (family, given)


# -- 6. Export names -----------------------------------------------------------------------

PUBMED_STYLE = [
    {
        "title": "Knowledge of Lassa fever ~ a ^survey",
        "authors": ["Fatiregun AA", "Ojo AS"],
        "year": 2009,
        "venue": "Afr J Med Med Sci",
        "type": "Journal Article",
        "volume": "38",
        "issue": "2",
        "pages": "100-104",
        "doi": "10.1/lf",
    }
]


def test_pubmed_style_names_export_the_right_way_round() -> None:
    items = json.loads(export(PUBMED_STYLE, "csl-json"))
    assert items[0]["author"][0] == {"family": "Fatiregun", "given": "A. A."}
    bib = export(PUBMED_STYLE, "bibtex")
    assert bib.startswith("@article{fatiregun2009knowledge,")
    assert "author = {Fatiregun, A. A. and Ojo, A. S.}" in bib
    assert r"\textasciitilde{}" in bib and r"\textasciicircum{}" in bib
    assert "AU  - Fatiregun, A. A." in export(PUBMED_STYLE, "ris")


def test_keys_fold_accents_instead_of_dropping_letters() -> None:
    assert ascii_fold("Ọlọ́rùn") == "Olorun"
    bib = export([{"title": "Sleep study", "authors": ["Ọlọ́rùn B"], "year": 2020}], "bibtex")
    assert bib.startswith("@misc{olorun2020sleep,")


# -- 7. Volume, issue, pages and types -----------------------------------------------------


def test_sources_supply_volume_issue_pages() -> None:
    cr = crossref.to_paper(cr_item(volume="38", issue="2", page="100-104"))
    oa = openalex.to_paper(
        oa_work(biblio={"volume": "38", "issue": "2", "first_page": "100", "last_page": "104"})
    )
    epmc_item = dict(EPMC["resultList"]["result"][0])
    epmc_item["journalInfo"] = {"journal": {"title": "J"}, "volume": "38", "issue": "2"}
    epmc_item["pageInfo"] = "100-4"
    ep = europepmc.to_paper(epmc_item)
    # PubMed and Europe PMC abbreviate the last page the Medline way ("100-4").
    pm = pubmed.summary_to_paper(
        {"uid": "1", "title": "T", "volume": "38", "issue": "2", "pages": "100-4"}
    )
    for paper in (cr, oa, ep, pm):
        assert (paper.volume, paper.issue, paper.pages) == ("38", "2", "100-104")
    assert "biblio" in openalex.FIELDS and "volume" in crossref.FIELDS


def test_exports_write_volume_issue_pages() -> None:
    ris = export(PUBMED_STYLE, "ris")
    for line in ("TY  - JOUR", "VL  - 38", "IS  - 2", "SP  - 100", "EP  - 104"):
        assert line in ris
    bib = export(PUBMED_STYLE, "bibtex")
    assert "volume = {38}" in bib and "number = {2}" in bib and "pages = {100--104}" in bib
    csl = json.loads(export(PUBMED_STYLE, "csl-json"))[0]
    assert (csl["volume"], csl["issue"], csl["page"]) == ("38", "2", "100-104")
    assert export(PUBMED_STYLE, "vancouver") == (
        "1. Fatiregun AA, Ojo AS. Knowledge of Lassa fever ~ a ^survey. "
        "Afr J Med Med Sci. 2009;38(2):100-4. doi:10.1/lf\n"
    )


@pytest.mark.parametrize(
    ("kind", "ris", "bib"),
    [
        ("dissertation", "THES", "@phdthesis"),
        ("book-chapter", "CHAP", "@incollection"),
        ("report", "RPRT", "@techreport"),
        ("journal-article", "JOUR", "@article"),
    ],
)
def test_types_map_to_matching_reference_types(kind: str, ris: str, bib: str) -> None:
    paper = [{"title": "Work", "authors": ["A Writer"], "venue": "Somewhere", "type": kind}]
    assert f"TY  - {ris}" in export(paper, "ris")
    assert export(paper, "bibtex").startswith(bib + "{")


# -- 8. Identifier forms -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "kind", "value"),
    [
        ("https://pubmed.ncbi.nlm.nih.gov/19805940/", "pmid", "19805940"),
        ("pmcid:PMC6713488", "pmcid", "PMC6713488"),
        ("https://www.ncbi.nlm.nih.gov/pmc/articles/PMC6713488/", "pmcid", "PMC6713488"),
        ("https://pmc.ncbi.nlm.nih.gov/articles/PMC6713488/", "pmcid", "PMC6713488"),
    ],
)
def test_more_identifier_forms(raw: str, kind: str, value: str) -> None:
    ident = parse_identifier(raw)
    assert (ident.kind, ident.value) == (kind, value)


# -- 9. Redirects and size cap -------------------------------------------------------------


def test_redirects_to_other_hosts_are_refused(mock: Mock) -> None:
    mock.add(
        "api.crossref.org/works/moved",
        lambda r: httpx.Response(302, headers={"Location": "https://evil.example/x"}),
    )
    with pytest.raises(LitSearchError, match="not a supported source"):
        run(mock.http().get("https://api.crossref.org/works/moved"))
    assert all(c.url.host == "api.crossref.org" for c in mock.calls)


def test_redirects_within_allowed_hosts_are_followed(mock: Mock) -> None:
    mock.add(
        "api.crossref.org/works/old",
        lambda r: httpx.Response(301, headers={"Location": "/works/new"}),
    )
    mock.add("api.crossref.org/works/new", {"message": {"ok": True}})
    assert run(mock.http().get("https://api.crossref.org/works/old")) == {"message": {"ok": True}}


def test_declared_oversize_is_refused_before_reading(mock: Mock) -> None:
    mock.add(
        "api.crossref.org",
        lambda r: httpx.Response(200, content=b"{}", headers={"Content-Length": "999999999"}),
    )
    with pytest.raises(LitSearchError, match="larger than"):
        run(mock.http().get("https://api.crossref.org/works"))


def test_plain_http_is_refused(mock: Mock) -> None:
    with pytest.raises(LitSearchError, match="not a supported source"):
        run(mock.http().get("http://api.crossref.org/works"))
    assert mock.calls == []


# -- Real-use failures ---------------------------------------------------------------------


def test_country_filter_keeps_other_sources_that_name_the_country(mock: Mock) -> None:
    mock.add("api.openalex.org/works", {"results": [oa_work()]})
    named = dict(EPMC["resultList"]["result"][0], title="Malaria among children in Ibadan")
    named.update(doi="10.5/ng", pmid="9", pmcid=None)
    other = dict(EPMC["resultList"]["result"][0], title="Malaria in Kenya")
    other.update(doi="10.5/ke", pmid="8", pmcid=None, abstractText="Kenyan children.")
    mock.add("europepmc", {"resultList": {"result": [named, other]}})
    got = run(
        service.search_literature(
            mock.http(), "malaria", 10, ["openalex", "europepmc"], country="NG"
        )
    )
    titles = {p["title"] for p in got["papers"]}
    assert "Malaria among children in Ibadan" in titles
    assert "Malaria in Kenya" not in titles


def test_europe_pmc_searches_title_and_abstract(mock: Mock) -> None:
    mock.add("europepmc", {"resultList": {"result": []}})
    run(europepmc.search(mock.http(), "lassa fever", 5))
    run(europepmc.search(mock.http(), "AUTH:Fatiregun", 5))
    assert mock.calls[0].url.params["query"] == "TITLE_ABS:(lassa fever)"
    assert mock.calls[1].url.params["query"] == "AUTH:Fatiregun"


def test_title_only_verify_also_tries_openalex(mock: Mock) -> None:
    mock.add("api.crossref.org/works?", {"message": {"items": [cr_item("Something else")]}})
    mock.add(
        "api.openalex.org/works",
        {"results": [oa_work(1, "Knowledge of Lassa fever in Ekiti", None)]},
    )
    got = run(service.verify_citation(mock.http(), title="Knowledge of Lassa fever in Ekiti"))
    assert got["status"] == "VERIFIED" and "OpenAlex" in got["how"]


def test_crossref_keeps_two_word_surnames_together() -> None:
    paper = crossref.to_paper(cr_item(author=[{"given": "Gabriel", "family": "García Márquez"}]))
    assert split_name(paper.authors[0]).family == "García Márquez"


# -- Security: HTTP transport --------------------------------------------------------------


@pytest.mark.parametrize(
    ("host", "secret", "ok"),
    [
        ("127.0.0.1", "", True),
        ("0.0.0.0", "", False),
        ("0.0.0.0", "change-me", False),
        ("0.0.0.0", "change-me-please-now-ok", False),
        ("0.0.0.0", "short", False),
        ("0.0.0.0", "k3J9-qWv7xLp2RtZ8mNa", True),
        ("127.0.0.1", "change-me", False),
    ],
)
def test_http_config_is_checked(host: str, secret: str, ok: bool) -> None:
    assert (check_http_config(host, secret) is None) is ok


def test_secret_comparison_and_headers() -> None:
    assert secrets_match("k3J9-qWv7xLp2RtZ8mNa", "k3J9-qWv7xLp2RtZ8mNa")
    assert not secrets_match("k3J9-qWv7xLp2RtZ8mNb", "k3J9-qWv7xLp2RtZ8mNa")
    assert not secrets_match("", "k3J9-qWv7xLp2RtZ8mNa")
    assert presented_secret([(b"Authorization", b"Bearer abc")]) == "abc"
    assert presented_secret([(b"x-mcp-secret", b"abc")]) == "abc"
    assert presented_secret([(b"cookie", b"key=abc")]) is None


def _call(app: Any, headers: list[tuple[bytes, bytes]]) -> tuple[int, bool]:
    reached: list[bool] = []
    sent: list[dict[str, Any]] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        reached.append(True)
        await send({"type": "http.response.start", "status": 200, "headers": []})

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b""}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {"type": "http", "path": "/mcp", "query_string": b"key=s3cret", "headers": headers}
    run(app(inner, "k3J9-qWv7xLp2RtZ8mNa")(scope, receive, send))
    return sent[0]["status"], bool(reached)


def test_middleware_requires_the_secret() -> None:
    assert _call(RequireSharedSecret, []) == (401, False)
    assert _call(RequireSharedSecret, [(b"authorization", b"Bearer wrong")]) == (401, False)
    good = [(b"authorization", b"Bearer k3J9-qWv7xLp2RtZ8mNa")]
    assert _call(RequireSharedSecret, good) == (200, True)


def test_serve_refuses_a_public_host_without_a_secret(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from litsearch_ii.cli import main

    monkeypatch.delenv("MCP_SHARED_SECRET", raising=False)
    assert main(["serve", "--transport", "streamable-http", "--host", "0.0.0.0"]) == 2
    assert "MCP_SHARED_SECRET" in capsys.readouterr().err
    monkeypatch.setenv("MCP_SHARED_SECRET", "change-me")
    assert main(["serve", "--transport", "streamable-http", "--host", "0.0.0.0"]) == 2
