# Security

LitSearch II runs on your machine. It only contacts six public scholarly services
(OpenAlex, Crossref, Europe PMC, PubMed, arXiv and ClinicalTrials.gov) over HTTPS, and
follows redirects only to those same hosts.

Over stdio only your MCP client can reach it. Over `--transport streamable-http` it listens
on 127.0.0.1 by default; to listen on any other address you must set `MCP_SHARED_SECRET`
(at least 16 characters, not a placeholder such as `change-me`), and every request must
then send it as `Authorization: Bearer <secret>` or `X-MCP-Secret: <secret>`.

If you find a vulnerability, please open a private security advisory on GitHub
(Security tab, "Report a vulnerability") rather than a public issue.
