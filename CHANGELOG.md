# Changelog

## Unreleased

Fixes from the December 2026 review:

- Full text found by DOI or PMID works again: OpenAlex PMCIDs (`.../pmc/articles/6713488`) are stored as `PMC6713488`, and a well-formed PMCID wins when sources are merged.
- The citation boost in ranking is capped below the gap between first and second place, so a heavily cited but loosely relevant paper no longer pushes out the best match.
- `get_citing_papers` and `get_referenced_papers` return the true `total`, a `showing` line, `page` and `next_page`; citing papers can be sorted by `newest` or `oldest`; references keep reference-list order.
- De-duplication no longer depends on which source answered first, and records titled `(untitled)` are no longer merged with each other.
- Vancouver-style names (`Fatiregun AA`) are read correctly in `verify_citation` and in every export; BibTeX authors are written as `Family, Given`; citation keys keep accented letters as plain letters (`Olorun`).
- Exports include volume, issue and pages, and map theses, reports, books, chapters and conference papers to matching BibTeX, RIS and CSL types. New `vancouver` export format (every author, no "et al.").
- PubMed URLs, `pmcid:` prefixes and PMC / Europe PMC article URLs are accepted as identifiers.
- A one-year difference between cited and recorded year is accepted with a note; title-only verification also tries OpenAlex.
- `country` keeps Europe PMC, PubMed, Crossref and arXiv results that name the country (African Union members) instead of dropping them all.
- Europe PMC searches titles and abstracts for plain-word queries.
- Security: redirects are followed only to the allowed hosts and only over HTTPS; responses are streamed and cut off at 8 MiB; `streamable-http` refuses to listen beyond 127.0.0.1 without a real `MCP_SHARED_SECRET` and then requires it on every request (constant-time check); minimum `mcp` raised to 2.2 (earlier 2.x releases have published advisories).

- `search_literature` and `verify_citation` results have a `coverage` block: sources that answered or failed for a search; whether a record was found and compared for a verification.
- `verify_citation` / `verify --journal`: the journal is compared with the record's. An abbreviation of the record's journal name is accepted (`accepted_equivalences`); a different journal is a `METADATA_MISMATCH`. The parameter is optional.
- A `RETRACTED:`, `Retraction:` or `Withdrawn:` prefix on the record's title is ignored when comparing titles.
- Title-only verification: a `METADATA_MISMATCH` with a year more than two years away, or authors that do not match, now carries `identity_doubts` and a note. The status is unchanged.

## 0.1.0

First release.

- Multi-source search with de-duplication and rank fusion across OpenAlex, Crossref, Europe PMC, PubMed and arXiv.
- Paper details, citing and referenced papers, similar papers, open-access full text, clinical trials, citation verification and BibTeX / RIS / CSL-JSON export.
- Works with no accounts and no API keys.
