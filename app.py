#!/usr/bin/env python3
"""HTTP surface for the SEC 10-K report generator.

This file is the Vercel entrypoint: the FastAPI framework preset looks for a
module-level ``app`` in ``app.py`` at the repository root. Every route is a thin
wrapper over ``scripts.pipeline``; the pipeline runs in-process instead of
shelling out to the CLI stages, which keeps the whole request inside the wall
clock.

Endpoints:
  GET  /                 single-page UI (public/index.html, served from the CDN)
  GET  /api/health       readiness + dependency probe
  GET  /api/report       query-string API; format=json|md|docx
  POST /api/report       JSON API; returns markdown and optional base64 .docx
"""

import base64
import os
import sys
import time
from pathlib import Path
from typing import Optional

# ``scripts`` is a sibling package, so the repository root has to be importable
# regardless of the directory the process started in. Resolve it from this file
# rather than cwd: Vercel sets cwd to the bundle root but local runs do not.
_ROOT = Path(__file__).resolve().parent
for _candidate in (str(_ROOT), os.getcwd()):
    if _candidate not in sys.path:
        sys.path.insert(0, _candidate)

from fastapi import APIRouter, FastAPI, HTTPException  # noqa: E402
from fastapi.responses import HTMLResponse, PlainTextResponse, Response  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from scripts.pipeline import (  # noqa: E402
    PipelineError,
    enrich,
    fetch_10k,
    render,
    resolve_company,
    safe_ticker,
    to_docx,
)

DOCX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)

# Vercel's Python functions get 60s on Hobby and 300s on Pro. Stop the pipeline
# well before the platform kills the process so the caller gets a real error
# instead of a 504 with no body. The SEC fetch dominates and is not cancellable,
# so this is checked between stages, not inside them.
MAX_RUNTIME_SECONDS = float(os.environ.get("MAX_RUNTIME_SECONDS", "55"))

WORK_DIR = Path(os.environ.get("REPORT_WORK_DIR", "/tmp/sec_reports"))

app = FastAPI(
    title="SEC Company Report Generator",
    description="Generates 10-K analysis reports from SEC EDGAR filings.",
    version="1.0.0",
)

# Routes are declared without the /api prefix and the router is mounted below,
# once per prefix. Keeping the prefix out of the decorators means the public URL
# and the path the platform hands the function are both answered from one table.
router = APIRouter()


class ReportRequest(BaseModel):
    query: str
    fmp_key: Optional[str] = None
    news_key: Optional[str] = None
    skip_enrich: bool = False
    include_docx: bool = False


def _run_pipeline(query: str, fmp_key: Optional[str], news_key: Optional[str],
                  skip_enrich: bool, include_docx: bool) -> dict:
    """Run resolve -> fetch -> enrich -> render and return the API payload.

    Raises ``HTTPException`` with the failing stage's status so the client sees
    why it failed instead of an opaque 500.
    """
    deadline = time.monotonic() + MAX_RUNTIME_SECONDS

    def check_deadline(stage: str) -> None:
        if time.monotonic() > deadline:
            raise HTTPException(
                status_code=504,
                detail=f"pipeline exceeded {MAX_RUNTIME_SECONDS:.0f}s during {stage}",
            )

    query = (query or "").strip()
    if not query:
        raise HTTPException(status_code=400, detail="query is required")

    fmp_key = fmp_key or os.environ.get("FMP_API_KEY") or None
    news_key = news_key or os.environ.get("NEWS_API_KEY") or None

    try:
        resolved = resolve_company(query, fmp_key)
        check_deadline("resolve")

        ticker = safe_ticker(resolved["ticker"])
        company_name = resolved["name"]
        cik = resolved["cik"]

        parsed = fetch_10k(cik)
        check_deadline("fetch")

        filing_info = parsed.get("filing_info", {})
        filing_date = filing_info.get("filing_date") or "Unknown"
        report_date = filing_info.get("report_date") or filing_date

        if skip_enrich:
            enriched = {
                "metadata": {
                    "ticker": ticker,
                    "company_name": company_name,
                    "cik": cik,
                    "sources": [],
                }
            }
            warnings = ["Enrichment skipped; report uses SEC filing data only."]
        else:
            enriched = enrich(ticker, company_name, cik, fmp_key, news_key)
            warnings = []
            enrich_error = enriched.get("metadata", {}).get("error")
            if enrich_error:
                warnings.append(f"Enrichment degraded: {enrich_error}")
        check_deadline("enrich")

        markdown = render(parsed, enriched)
        check_deadline("render")

        payload = {
            "success": True,
            "ticker": ticker,
            "company_name": company_name,
            "cik": cik,
            "exchange": resolved.get("exchange") or "",
            "filing_date": filing_date,
            "report_date": report_date,
            "filing_url": filing_info.get("filing_url") or "",
            "sources": enriched.get("metadata", {}).get("sources", []),
            "sections": parsed.get("metadata", {}).get("total_sections", 0),
            "warnings": warnings,
            "markdown": markdown,
        }

        if include_docx:
            WORK_DIR.mkdir(parents=True, exist_ok=True)
            docx_path = to_docx(markdown, WORK_DIR, company_name, ticker,
                                filing_date, report_date, cik)
            payload["docx_base64"] = base64.b64encode(
                docx_path.read_bytes()
            ).decode("ascii")
            payload["docx_filename"] = f"{ticker}_10k_report.docx"

        return payload

    except PipelineError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - surface the cause, not a bare 500
        raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc


@router.get("/health")
def health() -> dict:
    """Readiness probe. Confirms the runtime can import the pipeline."""
    return {
        "status": "ok",
        "python": sys.version.split()[0],
        "root": str(_ROOT),
        "has_scripts": (_ROOT / "scripts" / "pipeline.py").is_file(),
        "fmp_key_configured": bool(os.environ.get("FMP_API_KEY")),
        "news_key_configured": bool(os.environ.get("NEWS_API_KEY")),
        "max_runtime_seconds": MAX_RUNTIME_SECONDS,
    }


@router.post("/report")
def create_report(body: ReportRequest) -> dict:
    """Generate a report and return it as JSON, with an optional base64 .docx."""
    return _run_pipeline(
        body.query, body.fmp_key, body.news_key, body.skip_enrich, body.include_docx
    )


@router.get("/report")
def get_report(query: str, fmp_key: Optional[str] = None,
               news_key: Optional[str] = None, skip_enrich: bool = False,
               format: str = "json"):
    """Query-string variant, for curl and link-sharing.

    ``format=md`` and ``format=docx`` return a file download; ``format=json``
    returns the same payload as POST.
    """
    fmt = (format or "json").lower()
    if fmt not in {"json", "md", "docx"}:
        raise HTTPException(status_code=400, detail="format must be json, md, or docx")

    payload = _run_pipeline(query, fmp_key, news_key, skip_enrich, fmt == "docx")

    if fmt == "json":
        payload.pop("docx_base64", None)
        return payload

    if fmt == "md":
        return PlainTextResponse(
            payload["markdown"],
            media_type="text/markdown; charset=utf-8",
            headers={
                "content-disposition":
                    f'attachment; filename="{payload["ticker"]}_10k_report.md"'
            },
        )

    docx_bytes = base64.b64decode(payload["docx_base64"])
    return Response(
        docx_bytes,
        media_type=DOCX_MEDIA_TYPE,
        headers={
            "content-disposition":
                f'attachment; filename="{payload["ticker"]}_10k_report.docx"'
        },
    )


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    """Fallback for a direct hit on the function root.

    In production Vercel serves ``public/index.html`` from the CDN at ``/``, so
    this only answers local uvicorn runs and requests the CDN does not handle.
    """
    page = _ROOT / "public" / "index.html"
    if page.is_file():
        return page.read_text(encoding="utf-8")
    return (
        '<!doctype html><meta charset="utf-8"><title>SEC 10-K Report Generator</title>'
        '<p>API is live. Try <a href="/api/health">/api/health</a>.</p>'
    )


# Mounted at both prefixes on purpose: the runtime may pass the request path
# through unchanged (so the app must answer /api/health) or hand over the path
# with the function's mount point stripped (so it must answer /health). Serving
# both costs one extra route table entry and removes a guess about platform
# behaviour. /api/* is the documented public URL.
app.include_router(router, prefix="/api")
app.include_router(router)




