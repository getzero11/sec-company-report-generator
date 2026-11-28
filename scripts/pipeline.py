#!/usr/bin/env python3
"""In-process pipeline for the SEC 10-K report generator.

The CLI (``generate_report_main.py``) shells out to each stage as a subprocess.
That costs four interpreter startups and a JSON round-trip per stage, which is
fatal on a serverless host with a hard wall clock. The HTTP API calls the
functions here instead: same stages, same JSON contracts, one process.

Every stage mirrors the CLI's stdout contract (``{"success": True, ...}`` or
``{"error": ...}``) so callers can stay stage-agnostic.
"""

import os
import re
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

# The sibling stages are imported flat (``import fetch_10k``) because the CLI
# runs them as loose scripts from inside this directory. Make that import form
# work no matter which directory the caller started in.
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from fetch_10k import SECEdgarFetcher, TenKParser  # noqa: E402
from resolve_company import CompanyResolver  # noqa: E402
from enrich_data import enrich_company_data  # noqa: E402
from generate_report import generate_report as _render_report  # noqa: E402

# SEC requires a descriptive User-Agent with a contact email; requests without
# an address in the UA are rejected with 403 by data.sec.gov. Override with
# SEC_USER_AGENT to declare your own contact.
SEC_USER_AGENT = os.environ.get(
    "SEC_USER_AGENT",
    "SEC-Company-Report-Generator/1.0 (contact@example.com)",
)

# SEC caps a 10-K at ~200k characters of prose; the fetcher streams the whole
# primary document. Bound it so one pathological filing cannot exhaust memory.
MAX_FILING_BYTES = 40 * 1024 * 1024

SAFE_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")


class PipelineError(RuntimeError):
    """A pipeline stage failed. ``stage`` names the failing step."""

    def __init__(self, stage: str, message: str, status: int = 502):
        super().__init__(message)
        self.stage = stage
        self.status = status


def safe_ticker(ticker: str) -> str:
    """Return a filesystem-safe ticker or raise.

    Tickers reach us from user input and from SEC/FMP responses, then become
    file names. Reject anything that is not a plausible symbol so a hostile
    query cannot traverse out of the work directory.
    """
    candidate = (ticker or "").strip().upper().replace("/", "-")
    if not SAFE_TICKER.match(candidate):
        raise PipelineError("resolve", f"unsafe ticker from resolution: {ticker!r}", 400)
    return candidate


def resolve_company(query: str, fmp_key: Optional[str] = None) -> Dict:
    """Resolve a ticker, company name, or CIK to CIK/ticker/name."""
    resolver = CompanyResolver()
    info = resolver.resolve_with_fmp(query, fmp_key) if fmp_key else resolver.resolve(query)
    if not info:
        raise PipelineError("resolve", f"could not resolve company: {query!r}", 404)
    return {
        "success": True,
        "cik": info.cik,
        "ticker": info.ticker,
        "name": info.name,
        "exchange": info.exchange,
        "sic": info.sic,
        "sector": info.sector,
        "industry": info.industry,
    }


def fetch_10k(cik: str) -> Dict:
    """Fetch and parse the latest 10-K. Returns the parsed document dict."""
    fetcher = SECEdgarFetcher(user_agent=SEC_USER_AGENT)
    try:
        filing_info = fetcher.find_latest_10k(cik)
    except Exception as exc:  # noqa: BLE001 - network/HTTP/shape failures all abort
        raise PipelineError("fetch", f"SEC submissions lookup failed: {exc}") from exc
    if not filing_info:
        raise PipelineError("fetch", f"no 10-K filing found for CIK {cik}", 404)

    try:
        html = fetcher.fetch_filing_html(filing_info)
    except Exception as exc:  # noqa: BLE001
        raise PipelineError("fetch", f"SEC document download failed: {exc}") from exc

    if len(html) > MAX_FILING_BYTES:
        raise PipelineError("fetch", f"filing exceeds {MAX_FILING_BYTES} bytes", 413)

    parser = TenKParser(html)
    try:
        sections = parser.parse()
    except Exception as exc:  # noqa: BLE001
        raise PipelineError("fetch", f"10-K parsing failed: {exc}") from exc

    if not sections:
        raise PipelineError("fetch", "10-K parsed to zero sections", 422)

    return {
        "company_info": {"cik": cik},
        "filing_info": asdict(filing_info),
        "sections": {key: asdict(value) for key, value in sections.items()},
        "financial_tables": parser.financial_tables,
        "metadata": {
            "parsed_at": datetime.now().isoformat(),
            "total_sections": len(sections),
            "total_financial_tables": len(parser.financial_tables),
        },
    }


def enrich(ticker: str, company_name: str, cik: str,
           fmp_key: Optional[str] = None, news_key: Optional[str] = None) -> Dict:
    """Fetch supplemental data. Best-effort: never raises for a dead source."""
    try:
        return asdict(enrich_company_data(ticker, company_name, cik, fmp_key, news_key))
    except Exception as exc:  # noqa: BLE001 - enrichment is optional
        return {
            "metadata": {
                "ticker": ticker,
                "company_name": company_name,
                "cik": cik,
                "enriched_at": datetime.now().isoformat(),
                "sources": [],
                "error": str(exc),
            }
        }


def render(parsed_10k: Dict, enriched: Dict) -> str:
    """Render the markdown report and return it.

    ``enriched`` must carry ``metadata`` with ``ticker``/``company_name``/``cik``;
    the renderer reads those for the report header.
    """
    return _render_report(parsed_10k, enriched)


def to_docx(markdown_text: str, work_dir: Path, company_name: str, ticker: str,
            filing_date: str, report_date: str, cik: str) -> Path:
    """Convert markdown to a .docx inside ``work_dir`` and return its path.

    ``markdown_to_docx`` pulls in ``python-docx``, which is a heavy import that
    a Markdown-only request never needs. Import it here so cold starts that
    skip the .docx stay cheap.
    """
    from markdown_to_docx import markdown_to_docx

    md_path = work_dir / f"{ticker}_10k_report.md"
    docx_path = work_dir / f"{ticker}_10k_report.docx"
    md_path.write_text(markdown_text, encoding="utf-8")
    markdown_to_docx(str(md_path), str(docx_path), company_name, ticker,
                     filing_date, report_date, cik)
    return docx_path
