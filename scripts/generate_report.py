#!/usr/bin/env python3
"""
Report Generator Script
Generates the final markdown report from parsed 10-K and enriched data.
"""

import json
import re
import sys
import os
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from jinja2 import Environment

# Jinja2 template for the report
REPORT_TEMPLATE = '''# {{ company_name }} ({{ ticker }}) - SEC 10-K Analysis Report
**Filing Date:** {{ filing_date }} | **Period End:** {{ report_date }} | **CIK:** {{ cik }}
**Report Generated:** {{ generated_date }}

---

## Executive Summary
{{ executive_summary }}

---

## 1. Business Overview (Part I, Item 1)
{{ business_overview }}

### 1.1 Reportable Segments
{% if segments %}
| Segment | Revenue ($M) | % of Total | YoY Growth |
|---------|--------------|------------|------------|
{% for seg in segments %}
| {{ seg.name }} | {{ seg.revenue }} | {{ seg.pct_total }}{{ "%" if seg.pct_total not in ("N/A", "", None) }} | {{ seg.yoy_growth }}{{ "%" if seg.yoy_growth not in ("N/A", "", None) }} |
{% endfor %}
{% else %}
*Segment data not available in filing*
{% endif %}

### 1.2 Geographic Breakdown
{% if geographic %}
| Region | Revenue ($M) | % of Total |
|--------|--------------|------------|
{% for geo in geographic %}
| {{ geo.name }} | {{ geo.revenue }} | {{ geo.pct_total }}{{ "%" if geo.pct_total not in ("N/A", "", None) }} |
{% endfor %}
{% else %}
*Geographic breakdown not available in filing*
{% endif %}

### 1.3 Key Products & Pipeline
{{ key_products }}

---

## 2. Risk Factors Summary (Part I, Item 1A)
{{ risk_factors_summary }}

{% if risk_factors_table %}
| # | Risk Factor | Category | Severity |
|---|-------------|----------|----------|
{% for risk in risk_factors_table %}
| {{ risk.num }} | {{ risk.factor }} | {{ risk.category }} | {{ risk.severity }} |
{% endfor %}
{% endif %}

---

## 3. Financial Highlights
{% if revenue_trend %}
### 3.1 Revenue Trend (FY{{ revenue_trend[-1].fy }}–FY{{ revenue_trend[0].fy }})
| Fiscal Year | Revenue ($M) | YoY Change % | Net Income ($M) | EPS Diluted |
|-------------|--------------|--------------|-----------------|-------------|
{% for year in revenue_trend %}
| {{ year.fy }} | {{ year.revenue }} | {{ year.yoy_change }}{{ "%" if year.yoy_change not in ("-", "N/A", "", None) }} | {{ year.net_income }} | {{ year.eps }} |
{% endfor %}
{% else %}
*Revenue trend data not available*
{% endif %}

### 3.2 Key Ratios (Latest Year)
{% if key_ratios %}
| Metric | Value | Industry Avg | Trend |
|--------|-------|--------------|-------|
{% for ratio in key_ratios %}
| {{ ratio.name }} | {{ ratio.value }} | {{ ratio.industry_avg }} | {{ ratio.trend }} |
{% endfor %}
{% else %}
*Key ratios not available*
{% endif %}

### 3.3 Balance Sheet Strength
{{ balance_sheet_strength }}

---

## 4. Management's Discussion & Analysis (Part II, Item 7)
### 4.1 Results of Operations
{{ mda_results }}

### 4.2 Liquidity & Capital Resources
{{ mda_liquidity }}

### 4.3 Critical Accounting Estimates
{{ mda_accounting }}

### 4.4 Forward-Looking Guidance
{{ mda_guidance }}

---

## 5. Financial Statements Summary (Part II, Item 8)
### 5.1 Income Statement Highlights
{{ income_statement_highlights }}

### 5.2 Balance Sheet Highlights
{{ balance_sheet_highlights }}

### 5.3 Cash Flow Highlights
{{ cash_flow_highlights }}

### 5.4 Notable Footnotes
{{ notable_footnotes }}

---

## 6. Valuation & Analyst Estimates
### 6.1 Current Valuation
{% if valuation %}
| Metric | Value |
|--------|-------|
{% for k, v in valuation.items() %}
| {{ k }} | {{ v }} |
{% endfor %}
{% else %}
*Valuation data not available*
{% endif %}

### 6.2 Analyst Estimates
{% if analyst_estimates %}
| Period | Revenue Est. | EPS Est. | # Analysts |
|--------|--------------|----------|------------|
{% for est in analyst_estimates %}
| {{ est.period }} | {{ est.revenue }} | {{ est.eps }} | {{ est.count }} |
{% endfor %}
{% else %}
*Analyst estimates not available*
{% endif %}

### 6.3 DCF Valuation
{{ dcf_valuation }}

---

## 7. Recent Developments & News (Last 30-90 Days)
{{ recent_news }}

---

## 8. Clinical & Regulatory Pipeline{{ clinical_suffix }}
{% if clinical_trials %}
### 8.1 Clinical Trials
| Trial ID | Phase | Indication | Status | Est. Completion |
|----------|-------|------------|--------|-----------------|
{% for trial in clinical_trials %}
| {{ trial.nct_id }} | {{ trial.phase }} | {{ trial.indication }} | {{ trial.status }} | {{ trial.completion }} |
{% endfor %}

{% endif %}
{% if fda_actions %}
### 8.2 FDA Actions & Approvals
{% for action in fda_actions %}
- **{{ action.date }}**: {{ action.description }}
{% endfor %}
{% endif %}
{% if not clinical_trials and not fda_actions %}
*No clinical/regulatory data available or not applicable*
{% endif %}

---

## 9. ESG & Sustainability
{{ esg_summary }}

---

## 10. Ownership & Governance (Part III)
### 10.1 Major Shareholders
{% if major_holders %}
| Holder | Shares | % Outstanding | Change |
|--------|--------|---------------|--------|
{% for holder in major_holders %}
| {{ holder.name }} | {{ holder.shares }} | {{ holder.pct }}{{ "%" if holder.pct not in ("N/A", "", None) }} | {{ holder.change }} |
{% endfor %}
{% else %}
*Major holder data not available*
{% endif %}

### 10.2 Insider Transactions (Recent)
{{ insider_transactions }}

### 10.3 Board & Leadership
{{ board_leadership }}

---

## Appendices
### A. Full 10-K Section Index
{% for section_id, section in sections.items() %}
- **{{ section.title }}** ({{ section_id }})
{% endfor %}

### B. Data Sources & Methodology
- **SEC EDGAR 10-K Filing**: {{ filing_url }} (accessed {{ generated_date }})
- **Yahoo Finance**: Key statistics, valuation, analyst estimates (accessed {{ generated_date }})
- **Financial Modeling Prep (FMP)**: Financial statements, ratios, DCF valuation (accessed {{ generated_date }})
- **News API**: Recent news and press releases (last 30 days, accessed {{ generated_date }})
{% if clinical_trials %}
- **ClinicalTrials.gov**: Active clinical trials (accessed {{ generated_date }})
{% endif %}
- **Company Website**: Investor relations, presentations, ESG reports

### C. Glossary
- **YoY**: Year-over-Year
- **TTM**: Trailing Twelve Months
- **EPS**: Earnings Per Share
- **EBITDA**: Earnings Before Interest, Taxes, Depreciation, and Amortization
- **EV**: Enterprise Value
- **DCF**: Discounted Cash Flow
- **ROE**: Return on Equity
- **ROIC**: Return on Invested Capital
- **FCF**: Free Cash Flow
- **PDUFA**: Prescription Drug User Fee Act (FDA approval deadline)
'''


UNIT_SCALE_TO_MILLIONS = {"thousands": 0.001, "millions": 1.0, "billions": 1000.0}


def _table_scale(table: Dict) -> float:
    """Multiplier that converts a table's values into millions."""
    unit = (table.get("unit") or "millions").lower()
    return UNIT_SCALE_TO_MILLIONS.get(unit, 1.0)


def _scale_value(value: str, scale: float) -> str:
    """Apply a unit multiplier to a raw 10-K numeric string."""
    if scale == 1.0 or value in (None, "", "N/A"):
        return value
    parsed = _to_float(str(value))
    if parsed is None:
        return value
    scaled = parsed * scale
    return f"{scaled:,.3f}".rstrip("0").rstrip(".") if abs(scaled) < 10 else f"{scaled:,.0f}"


def _iter_tables(parsed_10k: Dict):
    """Yield (scale, rows) for every financial table."""
    for table in parsed_10k.get("financial_tables", []):
        yield _table_scale(table), table.get("rows", [])


def _normalize_label(cell: str) -> str:
    """Lowercase, collapse whitespace and strip trailing punctuation.

    Parenthesised loss/income markers are removed so that the two idiomatic
    orderings collapse to the same key: "Net (loss) income" and "Net income
    (loss)" both become "net income". Without this, Alexandria's consolidated
    statement — which labels the line "Net (loss) income" — was skipped and the
    net income column was filled from an unrelated equity statement.
    """
    text = re.sub(r"\s+", " ", str(cell or "")).strip().lower()
    text = re.sub(r"\s*\((?:loss|income|losses)\)\s*", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.rstrip(":.-—– ")


def _find_exact_row(rows: List[List[str]], *labels: str,
                    max_len: int = 14) -> Optional[List[str]]:
    """Find a row whose first non-empty cell equals one of ``labels``.

    ``_find_row`` matches substrings, so the needle "revenues" also matched
    "Rental revenues" and the revenue trend for a REIT was built from a
    sub-line of the rental schedule instead of the consolidated income
    statement. Statement line items must be matched exactly.
    """
    wanted = {_normalize_label(label) for label in labels}
    for row in rows:
        cells = [c for c in row if c.strip()]
        if not cells or len(cells) > max_len:
            continue
        if _normalize_label(cells[0]) in wanted:
            return row
    return None


EPS_LABEL_NOISE = ("shares", "funds from operations", "dividend", "weighted average")


def _find_per_share_row(rows: List[List[str]]) -> Optional[List[str]]:
    """Find an EPS row, preferring diluted earnings over basic and dividends.

    A naive "per share" test matched the header row ``['Earnings per share:',
    '2025', '2024']``, dividend lines, and share-count rows ("Diluted shares
    for earnings per share"), so Apple reported an EPS of 1.06 (its dividend)
    and Alexandria reported 170,307 (its share count).
    """
    best, best_score = None, 0
    for row in rows:
        cells = [c for c in row if c.strip()]
        if len(cells) < 2:
            continue
        label = _normalize_label(cells[0])
        if not label:
            continue
        if any(noise in label for noise in EPS_LABEL_NOISE):
            continue
        values = _numeric_columns(row)
        # A real EPS row carries at least one number and is not a bare header.
        if not values:
            continue
        # "(Per share) 2025 2024 2023" is a column header, not a figure.
        if all(re.fullmatch(r"20\d{2}", v) for v in values):
            continue
        # Per-share figures are small; thousands-sized numbers are share counts
        # or dollar totals that leaked in from a merged cell.
        if any(abs(_to_float(v) or 0) >= 1000 for v in values):
            continue
        score = 0
        if "diluted" in label and "per share" in label:
            score = 4
        elif "earnings per share" in label or "income per share" in label:
            score = 3
        elif "per share" in label:
            score = 2
        elif label in {"diluted", "basic"}:
            score = 1
        if score > best_score:
            best, best_score = row, score
    return best


def _eps_series(parsed_10k: Dict, years: List[str]) -> List[str]:
    """Return an EPS series across the whole filing, diluted preferred.

    The consolidated statement and the segment/notes tables do not always agree
    on which EPS line is present, so the best-scored row wins globally instead
    of taking whatever the revenue table happened to contain.
    """
    best, best_score = [], 0
    for _, rows in _iter_tables(parsed_10k):
        row = _find_per_share_row(rows)
        if row is None:
            continue
        values = _numeric_columns(row)
        if len(values) < len(years):
            continue
        label = _normalize_label([c for c in row if c.strip()][0])
        score = 4 if "diluted" in label else 3 if "earnings per share" in label else 2
        if score > best_score:
            best, best_score = values[:len(years)], score
    return best


def _table_rows(parsed_10k: Dict) -> List[List[List[str]]]:
    return [t.get("rows", []) for t in parsed_10k.get("financial_tables", [])]


def _cell_matches(cell: str, *needles: str) -> bool:
    c = cell.strip().lower()
    return any(n in c for n in needles)


def _numeric_columns(row: List[str]) -> List[str]:
    """Return the numeric values of a row, ignoring currency symbols/separators.

    Two wrappers have to be peeled off before a cell is numeric:

    * A percent figure ("10" followed by "%") is not a dollar amount; Apple's
      segment note row ``['Percentage of total net sales', '10', '%', ...]``
      was read as revenue, giving $10M instead of $478,834M.
    * A currency symbol glued to the figure ("$(8.44)", "$1.80") made the cell
      fail the numeric test entirely, so Alexandria's diluted EPS came out
      empty even though the filing states it plainly.
    """
    cells = [c.strip() for c in row]
    out = []
    for idx, c in enumerate(cells):
        if not c or c in {"$", "%", "—", "-", "–"}:
            continue
        if idx + 1 < len(cells) and cells[idx + 1] == "%":
            continue
        candidate = re.sub(r"^[\$€£]\s*", "", c).strip()
        if not re.fullmatch(r"\(?-?[\d,]+(?:\.\d+)?\)?", candidate):
            continue
        out.append(candidate)
    return out


def _find_row(rows: List[List[str]], *needles: str, max_len: int = 10) -> Optional[List[str]]:
    """Find the first row whose first non-empty cell matches the given labels."""
    for row in rows:
        cells = [c for c in row if c.strip()]
        if not cells:
            continue
        if _cell_matches(cells[0], *needles) and len(cells) <= max_len:
            return row
    return None


def _fiscal_year_columns(rows: List[List[str]]) -> List[str]:
    """Extract the year headers from a financial table.

    Duplicates are dropped: a table split across a page break repeats its
    column headers, and taking them verbatim produced a revenue trend with
    "2025, 2024, 2025, 2024" as if there were four periods.
    """
    for row in rows[:6]:
        years = []
        for cell in row:
            text = cell.strip()
            if re.fullmatch(r"20\d{2}", text) and text not in years:
                years.append(text)
        if len(years) >= 2:
            return years
    return []


def extract_revenue_trend(parsed_10k: Dict, enriched: Dict) -> List[Dict]:
    """Extract 4-year revenue trend with YoY changes.

    Prefers FMP income statements (clean, already normalized). Falls back to the
    company's own 10-K income statement table, which is always present and free.
    """
    trend = []

    # Try FMP income statement first
    fmp_income = enriched.get("fmp", {}).get("income_statement", [])
    if fmp_income and isinstance(fmp_income, list):
        for stmt in fmp_income[:4]:
            try:
                revenue = stmt.get("revenue", 0) / 1_000_000
                net_income = stmt.get("netIncome", 0) / 1_000_000
                eps = stmt.get("epsDiluted", 0)
                fy = stmt.get("calendarYear", stmt.get("fiscalYear", ""))

                trend.append({
                    "fy": fy,
                    "revenue": f"{revenue:,.0f}",
                    "net_income": f"{net_income:,.0f}",
                    "eps": f"{eps:.2f}",
                    "yoy_change": 0  # Will calculate below
                })
            except Exception:
                pass

    if not trend:
        trend = _revenue_trend_from_10k(parsed_10k)

    # Calculate YoY changes
    for i in range(len(trend) - 1):
        try:
            curr = float(trend[i]["revenue"].replace(",", ""))
            prev = float(trend[i + 1]["revenue"].replace(",", ""))
        except (ValueError, KeyError):
            trend[i]["yoy_change"] = "N/A"
            continue
        if prev > 0:
            trend[i]["yoy_change"] = f"{((curr - prev) / prev * 100):+.1f}"
        else:
            trend[i]["yoy_change"] = "N/A"
    if trend:
        trend[-1]["yoy_change"] = "-"

    return trend


REVENUE_LABELS = (
    "net sales", "total net sales", "total revenues", "total revenue",
    "revenues", "net revenue", "total net revenue", "net operating revenues",
    # Johnson & Johnson and other pharma filers label the top line
    # "Sales to customers"; without it the income statement was skipped and
    # Section 3.1 printed "Revenue trend data not available".
    "sales to customers", "total sales", "net sales and operating revenues",
)

INCOME_LABELS = (
    "net income", "net income (loss)", "net income (loss) attributable to",
    "net income attributable to", "net loss", "net earnings",
)


def _find_statement_value(parsed_10k: Dict, labels: tuple, count: int,
                          labels_alt: tuple = ()) -> List[str]:
    """Find an exactly-labelled row anywhere, normalized to millions.

    Apple's revenue is picked from the products-and-services table, which is
    not accompanied by a net income or EPS line (those live in the consolidated
    statements of operations). Without this lookup the trend table showed the
    correct revenue beside blank net income and EPS.

    Candidates are ranked so the consolidated statement wins: a row whose table
    also contains a total-revenue line is preferred over a sub-schedule.
    """
    best, best_score = [], -1
    for scale, rows in _iter_tables(parsed_10k):
        row = _find_exact_row(rows, *labels)
        if row is None and labels_alt:
            row = _find_exact_row(rows, *labels_alt)
        if row is None:
            continue
        values = _numeric_columns(row)
        if len(values) < count:
            continue
        flat = " ".join(" ".join(r) for r in rows).lower()
        score = 0
        if "total revenues" in flat or "total net sales" in flat:
            score += 2
        if "operating expenses" in flat or "cost of" in flat:
            score += 1
        if score > best_score:
            best, best_score = [_scale_value(v, scale) for v in values[:count]], score
    return best


def _revenue_trend_from_10k(parsed_10k: Dict) -> List[Dict]:
    """Build the revenue trend straight from the filing's income statement."""
    best_tables = []
    for scale, rows in _iter_tables(parsed_10k):
        years = _fiscal_year_columns(rows)
        if len(years) < 2:
            continue
        sales_row = _find_exact_row(rows, *REVENUE_LABELS, max_len=12)
        if sales_row is None:
            continue
        values = _numeric_columns(sales_row)
        if len(values) < len(years):
            continue
        # Require an income-statement shape, not a one-line sub-schedule.
        flat = " ".join(" ".join(r) for r in rows).lower()
        score = 0
        if "total revenues" in flat or "total net sales" in flat:
            score += 2
        if "operating expenses" in flat or "cost of" in flat or "expenses:" in flat:
            score += 2
        if _find_exact_row(rows, *INCOME_LABELS) is not None:
            score += 1
        best_tables.append((score, scale, years, values, rows))

    if not best_tables:
        return []
    # A complete statement covers the most fiscal years; a fragment split off
    # by a page break (Alexandria's "Total revenues / Total expenses / Net loss"
    # stub) may look structurally similar but only carries two columns.
    best_tables.sort(key=lambda t: (-len(t[2]), -t[0], -len(t[4])))
    _, scale, years, values, rows = best_tables[0]

    # Prefer the net income line from the very table the revenue came from;
    # only fall back to a search of the whole filing when that table has none.
    local_income = _find_exact_row(rows, *INCOME_LABELS)
    if local_income is not None and len(_numeric_columns(local_income)) >= len(years):
        income_vals = [_scale_value(v, scale) for v in _numeric_columns(local_income)[:len(years)]]
    else:
        income_vals = _find_statement_value(
            parsed_10k, INCOME_LABELS, count=len(years),
            labels_alt=("net income attributable to common stockholders",)) or []

    eps_vals = _eps_series(parsed_10k, years)

    trend = []
    for idx, year in enumerate(years):
        trend.append({
            "fy": year,
            "revenue": _scale_value(values[idx], scale),
            "net_income": income_vals[idx] if idx < len(income_vals) else "N/A",
            "eps": eps_vals[idx] if idx < len(eps_vals) else "N/A",
            "yoy_change": 0,
        })
    return trend


def _to_float(cell: str) -> Optional[float]:
    """Parse a 10-K numeric cell: '36,364' -> 36364.0, '(23)' -> -23.0."""
    c = (cell or "").strip().replace(",", "")
    if not c or c in {"$", "%", "—", "-", "–"}:
        return None
    neg = c.startswith("(") and c.endswith(")")
    c = c.strip("()")
    try:
        val = float(c)
    except ValueError:
        return None
    return -val if neg else val


def _with_share(entries: List[Dict]) -> List[Dict]:
    """Add pct_total to each entry from its revenue, when the total is known."""
    total = 0.0
    for e in entries:
        v = _to_float(e.get("revenue", ""))
        if v:
            total += v
    if total <= 0:
        return entries
    for e in entries:
        v = _to_float(e.get("revenue", ""))
        e["pct_total"] = f"{(v / total * 100):.1f}" if v is not None else "N/A"
    return entries


def extract_segments(parsed_10k: Dict, enriched: Dict) -> List[Dict]:
    """Extract segment revenue from the 10-K segment note.

    Emits the keys the report template consumes: name, revenue, pct_total,
    yoy_growth.
    """
    fmp_segments = enriched.get("fmp", {}).get("segments", [])
    if isinstance(fmp_segments, list) and fmp_segments:
        out = []
        for seg in fmp_segments:
            revenue = seg.get("revenue", 0)
            out.append({
                "name": seg.get("segment", seg.get("name", "")),
                "revenue": f"{revenue / 1_000_000:,.0f}" if revenue else "N/A",
                "yoy_growth": seg.get("growth", "N/A"),
            })
        return _with_share(out)

    # 10-K fallback: a table whose header names >=2 business segments and whose
    # body has a "Net sales" row aligned with those columns.
    for scale, rows in _iter_tables(parsed_10k):
        header = None
        for row in rows[:5]:
            cells = [c.strip() for c in row if c.strip()]
            # Unit captions such as "(in millions)" share the header row and are
            # not segment names; drop them instead of rejecting the row.
            cells = [c for c in cells if not re.search(r"in millions|in thousands|\$", c, re.I)]
            if len(cells) < 3:
                continue
            if any(re.fullmatch(r"[\d,.%()\-–—]+", c) for c in cells):
                continue
            if any(_cell_matches(c, "fiscal year") for c in cells):
                continue
            header = cells
            break
        if not header:
            continue
        sales_row = _find_row(rows, "net sales", "total revenues", "revenue", max_len=12)
        if sales_row is None:
            continue
        values = _numeric_columns(sales_row)
        # Drop a trailing total column so it is not reported as a segment.
        names = [h for h in header if "total" not in h.lower()]
        if len(values) > len(names):
            values = values[:len(names)]
        if len(names) < 2 or len(values) < 2:
            continue
        return _with_share([
            {"name": name, "revenue": _scale_value(values[i], scale), "yoy_growth": "N/A"}
            for i, name in enumerate(names[:len(values)])
        ])
    return []


REGION_LABELS = {
    "united states", "u.s.", "non-u.s.", "non-united states", "international",
    "other countries", "outside the united states", "rest of world",
    "rest of the world", "total other countries", "ireland", "americas",
    "emea", "asia pacific", "europe", "asia", "japan", "china",
    "latin america", "canada", "middle east and africa",
}


def _is_total_row(label: str) -> bool:
    """True for subtotal/total rows, which must not be counted as a region."""
    return label.strip().lower().startswith(("total", "subtotal", "consolidated"))


def extract_geographic(parsed_10k: Dict, enriched: Dict) -> List[Dict]:
    """Extract net sales by geography from the 10-K.

    Requires a table that actually breaks out net sales by region: a single
    matched region row is usually a false positive (pension plans, investment
    holdings, "U.S. government securities"), so at least two region rows and a
    net-sales line must both be present.

    Duplicate totals are excluded: Medtronic's geographic note lists
    "Total other countries, excluding Ireland" directly under the per-country
    rows, and counting it would double the non-U.S. revenue.
    """
    for scale, rows in _iter_tables(parsed_10k):
        table_text = " ".join(" ".join(r) for r in rows).lower()
        if "net sales" not in table_text and "revenue" not in table_text:
            continue

        regions = []
        for row in rows:
            cells = [c.strip() for c in row if c.strip()]
            if not cells:
                continue
            first = cells[0].lower()
            if first in REGION_LABELS and not _is_total_row(cells[0]):
                values = _numeric_columns(cells)
                if values:
                    regions.append({"name": cells[0],
                                    "revenue": _scale_value(values[0], scale)})
        if len(regions) >= 2:
            return _with_share(regions)
    return []


def _fmt_money(value: Any) -> str:
    """Format a 10-K numeric string ('36,364', '(23)') or a number as $M."""
    parsed = _to_float(str(value)) if value is not None else None
    if parsed is None:
        return "N/A"
    return f"{parsed:,.0f}"


def _fmt_money_m(value: Any) -> str:
    """Render a millions figure with its unit, or "not reported".

    The executive-summary template prefixes "$" and suffixes "M" onto
    ``_fmt_money`` output, so the "N/A" fallback produced the literal
    "$N/AM" in every report for a company whose net income was not parsed.
    """
    parsed = _to_float(str(value)) if value is not None else None
    if parsed is None:
        return "not reported"
    return f"${parsed:,.0f}M"


def _build_executive_summary(company_name: str, ticker: str, filing_info: Dict,
                             revenue_trend: List[Dict], segments: List[Dict],
                             risk_factors_table: List[Dict],
                             analyst_estimates: List[Dict]) -> str:
    """Compose the executive summary from extracted facts only."""
    parts = [
        f"{company_name} ({ticker}) filed its latest Form 10-K on "
        f"{filing_info.get('filing_date', 'an unrecorded date')}"
        + (f" for the fiscal period ended {filing_info['report_date']}"
           if filing_info.get("report_date") else "") + "."
    ]

    if revenue_trend:
        latest = revenue_trend[0]
        parts.append(
            f"Latest reported revenue was {_fmt_money_m(latest.get('revenue'))} "
            f"(FY {latest.get('fy', 'n/a')})"
            + (f", a {latest['yoy_change']}% change versus the prior year"
               if latest.get("yoy_change") not in (None, "-", "N/A") else "")
            + f", with net income of {_fmt_money_m(latest.get('net_income'))}."
        )

    if segments:
        leader = max(segments, key=lambda s: _to_float(s.get("revenue", "")) or 0)
        share = leader.get("pct_total")
        share_text = (f" ({share}% of segment revenue)"
                      if share not in (None, "", "N/A") else "")
        parts.append(
            f"The largest reportable segment is {leader.get('name')} at "
            f"{_fmt_money_m(leader.get('revenue'))}{share_text}."
        )

    if risk_factors_table:
        parts.append(
            f"The filing discloses {len(risk_factors_table)} principal risk factors, "
            f"summarized in Section 2."
        )

    parts.append(
        "Valuation and analyst figures below are drawn from market data providers "
        "and are marked unavailable where no API key is configured."
        if not analyst_estimates else
        f"{len(analyst_estimates)} analyst estimate periods were retrieved."
    )
    return " ".join(parts)


RISK_CATEGORY_HINTS = (
    ("cyber", "Cybersecurity"),
    ("regulat", "Regulatory"),
    ("legal", "Legal"),
    ("litigation", "Legal"),
    ("financ", "Financial"),
    ("tax", "Tax"),
    ("supply", "Supply chain"),
    ("manufactur", "Operations"),
    ("competit", "Competition"),
    ("intellectual property", "IP"),
    ("patent", "IP"),
    ("personnel", "Human capital"),
    ("talent", "Human capital"),
    ("climate", "Environmental"),
    ("environment", "Environmental"),
    ("macroeconomic", "Macroeconomic"),
    ("inflation", "Macroeconomic"),
    ("international", "Geographic"),
    ("acquisition", "M&A"),
)


def _risk_category(heading: str) -> str:
    lowered = heading.lower()
    for needle, label in RISK_CATEGORY_HINTS:
        if needle in lowered:
            return label
    return "General"


def _extract_risk_factors(content: str, limit: int = 20) -> List[Dict]:
    """Extract the bolded risk-factor headings from Item 1A.

    The previous heuristic took every line longer than 100 characters, so the
    table was filled with body paragraphs and the opening boilerplate, not the
    risk headings themselves. In a 10-K each risk factor is introduced by a
    short standalone sentence (often a question) that ends with a period and is
    followed by an explanatory paragraph, so headings are detected structurally:
    short, sentence-like lines that are not bullet fragments or sub-headings.
    """
    if not content:
        return []

    lines = [line.strip() for line in content.split("\n")]
    headings: List[str] = []
    seen = set()
    for idx, line in enumerate(lines):
        if not (40 <= len(line) <= 260):
            continue
        # A wrapped heading leaves lowercase continuations ("limit the proposed
        # uses of our products.") that read like headings but are tail
        # fragments of the previous sentence.
        if not line[0].isupper():
            continue
        if not line.endswith((".", "?", ":")):
            continue
        # Skip the "Item 1A. Risk Factors" title and cross references.
        if line.lower().startswith("item 1a"):
            continue
        if "incorporated by reference" in line.lower():
            continue
        # A heading is followed by a much longer explanatory paragraph.
        following = ""
        for nxt in lines[idx + 1:]:
            if nxt:
                following = nxt
                break
        if len(following) <= len(line):
            continue
        key = line.lower().rstrip(".:?")
        if key in seen:
            continue
        seen.add(key)
        headings.append(line)
        if len(headings) >= limit:
            break

    return [
        {
            "num": i + 1,
            "factor": heading.rstrip(":"),
            "category": _risk_category(heading),
            "severity": "Medium",
        }
        for i, heading in enumerate(headings)
    ]


def _build_risk_summary(risk_factors_table: List[Dict]) -> str:
    if not risk_factors_table:
        return "Risk factors could not be parsed from Item 1A of this filing."
    return (
        f"Item 1A of the filing lists {len(risk_factors_table)} risk factors. "
        "The table below reproduces each heading in filing order, with a "
        "keyword-derived category."
    )


def _extract_key_products(sections: Dict) -> str:
    """Pull product/pipeline descriptions from the Business section.

    A plain "contains the word product" filter surfaced corporate-strategy
    boilerplate ("we remain committed to our mission...") ahead of the actual
    product paragraphs. Sentences that introduce a product list are ranked
    first, and generic strategy language is dropped.
    """
    content = sections.get("item1", {}).get("content", "")
    if not content:
        return "Business section not available in this filing."

    cleaned = content.replace("\n", " ").replace("•", " ")
    sentences = [s.strip(" ;,") for s in cleaned.split(". ") if len(s.strip()) > 60]

    # Sentences that enumerate products, strongest signal first.
    intro_markers = (
        "our products include", "products include", "includes the following",
        "the division includes", "portfolio includes", "offerings include",
        "our principal products", "key products", "product portfolio",
    )
    # Language that describes strategy rather than products.
    noise_markers = (
        "our mission", "we remain committed", "we are confident", "our strategy",
        "share repurchase", "dividend", "forward-looking", "executive officer",
        "we believe our ability", "table of contents",
    )

    def score(sentence: str) -> int:
        s = sentence.lower()
        if any(n in s for n in noise_markers):
            return -1
        points = 0
        if any(m in s for m in intro_markers):
            points += 5
        for term in ("device", "therapy", "system", "platform", "catheter",
                     "implant", "surgical", "monitor", "software"):
            if term in s:
                points += 1
        return points

    ranked = sorted(((score(s), i, s) for i, s in enumerate(sentences)), key=lambda x: (-x[0], x[1]))
    hits = [s for pts, _, s in ranked if pts > 0][:8]

    if not hits:
        return "No product descriptions could be extracted; see Section 1."
    return "\n".join(f"- {s[:320]}" for s in hits)


def _extract_subsection(content: str, *keywords: str) -> str:
    """Return the paragraph of `content` that best matches the given keywords."""
    if not content or content == "Not available":
        return "Not available in the parsed filing."
    paragraphs = [p.strip() for p in content.split("\n\n") if len(p.strip()) > 120]
    scored = [(sum(p.lower().count(k) for k in keywords), p) for p in paragraphs]
    scored = [s for s in scored if s[0] > 0]
    if not scored:
        return "Not available in the parsed filing."
    scored.sort(key=lambda x: -x[0])
    return scored[0][1][:1200]


def _build_income_note(revenue_trend: List[Dict]) -> str:
    if not revenue_trend:
        return "Income statement data could not be extracted from Item 8."
    latest = revenue_trend[0]
    return (
        f"FY {latest.get('fy', 'n/a')}: revenue {_fmt_money_m(latest.get('revenue'))}, "
        f"net income {_fmt_money_m(latest.get('net_income'))}, "
        f"diluted EPS {latest.get('eps', 'N/A')}. Full trend in Section 3.1."
    )


def _build_balance_sheet_note(enriched: Dict, key_ratios: List[Dict]) -> str:
    yahoo_fin = enriched.get("yahoo_finance", {}).get("financial_data", {}) or {}
    if yahoo_fin.get("totalCash") or yahoo_fin.get("totalDebt"):
        # Values arrive unwrapped (plain numbers) from the fetcher.
        cash = yahoo_fin.get("totalCash") or 0
        debt = yahoo_fin.get("totalDebt") or 0
        return (
            f"Total cash {_fmt_money_m(cash / 1_000_000)}; "
            f"total debt {_fmt_money_m(debt / 1_000_000)} "
            f"(Yahoo Finance, most recent quarter)."
        )
    if key_ratios:
        return "Balance sheet ratios are listed in Section 3.2."
    return "Balance sheet data unavailable (Yahoo Finance returned no financialData module)."


def _build_cash_flow_note(enriched: Dict) -> str:
    cashflow = enriched.get("fmp", {}).get("cash_flow", [])
    if isinstance(cashflow, list) and cashflow:
        cf = cashflow[0]
        return (
            f"Operating cash flow {_fmt_money_m((cf.get('operatingCashFlow') or 0) / 1_000_000)}; "
            f"capital expenditure {_fmt_money_m((cf.get('capitalExpenditure') or 0) / 1_000_000)}; "
            f"free cash flow {_fmt_money_m((cf.get('freeCashFlow') or 0) / 1_000_000)} (FMP)."
        )
    return "Cash flow statement requires FMP_API_KEY; see Item 8 of the filing for the primary statement."


def _build_footnote_note(sections: Dict) -> str:
    item8 = sections.get("item8", {})
    if not item8.get("content"):
        return "Item 8 not available in this filing."
    return (
        f"Item 8 (Financial Statements and Supplementary Data) comprises "
        f"{len(item8.get('content', '')):,} characters of the filing, including the "
        "audited statements and accompanying notes. See the filing URL for the full text."
    )


def _build_news_note(enriched: Dict) -> str:
    news = enriched.get("news", {}) or {}
    if news.get("error"):
        return f"News unavailable: {news['error']}."
    articles = news.get("articles") or []
    if not articles:
        return "No recent news articles were returned."
    lines = []
    for a in articles[:10]:
        title = (a.get("title") or "").strip()
        source = ((a.get("source") or {}).get("name") or "").strip()
        published = (a.get("publishedAt") or "")[:10]
        url = a.get("url") or ""
        if title:
            lines.append(f"- [{title}]({url}) — {source}, {published}")
    return "\n".join(lines) if lines else "No recent news articles were returned."


def _build_esg_note(sections: Dict) -> str:
    # ESG disclosure is not confined to Item 1: Medtronic's climate and
    # sustainability statements live in Item 1A (risk factors). Searching only
    # Item 1 reported "nothing found" while the filing discussed climate risk at
    # length.
    #
    # "environment" alone is deliberately excluded: it matches "regulatory
    # environment" and "business environment", which are risk-factor boilerplate
    # with no ESG content.
    terms = (
        "sustainab", "esg", "greenhouse gas", "carbon emission", "carbon neutral",
        "net zero", "renewable energy", "climate change", "diversity, equity",
        "human rights", "energy consumption", "waste reduction", "water usage",
    )
    hits = []
    for key in ("item1", "item1a", "item7"):
        content = (sections.get(key) or {}).get("content", "")
        if not content:
            continue
        for sentence in content.replace("\n", " ").split(". "):
            if any(term in sentence.lower() for term in terms):
                hits.append(sentence.strip())
    if not hits:
        return ("No ESG disclosures were found in this filing. See the company's "
                "standalone sustainability report for detail.")
    return "\n".join(f"- {s[:280]}" for s in hits[:5])


def _build_insider_note(enriched: Dict) -> str:
    return ("Form 4 insider transaction data is not available from the free data sources "
            "used here; see SEC EDGAR filings index for this issuer.")


def _build_governance_note(sections: Dict) -> str:
    item10 = sections.get("item10", {}).get("content", "")
    if not item10:
        return "Part III governance disclosures are incorporated by reference in this filing."
    return item10[:1200]


def extract_key_ratios(enriched: Dict) -> List[Dict]:
    """Extract key financial ratios."""
    ratios = []
    fmp_ratios = enriched.get("fmp", {}).get("ratios", [])
    yahoo_key_stats = enriched.get("yahoo_finance", {}).get("key_statistics", {})

    if fmp_ratios and isinstance(fmp_ratios, list) and len(fmp_ratios) > 0:
        latest = fmp_ratios[0]
        ratio_mapping = [
            ("Gross Margin", "grossProfitMargin", "%"),
            ("Operating Margin", "operatingProfitMargin", "%"),
            ("Net Margin", "netProfitMargin", "%"),
            ("ROE", "returnOnEquity", "%"),
            ("ROIC", "returnOnInvestedCapital", "%"),
            ("Debt/Equity", "debtEquityRatio", "x"),
            ("Current Ratio", "currentRatio", "x"),
            ("Free Cash Flow Yield", "freeCashFlowYield", "%"),
        ]
        for name, key, fmt in ratio_mapping:
            val = latest.get(key)
            if val is not None:
                if fmt == "%":
                    ratios.append({"name": name, "value": f"{val*100:.1f}%", "industry_avg": "N/A", "trend": "→"})
                else:
                    ratios.append({"name": name, "value": f"{val:.2f}x", "industry_avg": "N/A", "trend": "→"})

    return ratios


def extract_valuation(enriched: Dict) -> Dict:
    """Extract valuation metrics."""
    valuation = {}
    yahoo_quote = enriched.get("yahoo_finance", {}).get("quote", {})
    yahoo_summary = enriched.get("yahoo_finance", {}).get("summary", {})
    fmp_dcf = enriched.get("fmp", {}).get("dcf", {})
    fmp_ev = enriched.get("fmp", {}).get("enterprise_value", [])

    if yahoo_summary.get("marketCap"):
        valuation["Market Cap"] = f"${yahoo_summary['marketCap']/1e9:.1f}B"
    if fmp_ev and isinstance(fmp_ev, list) and len(fmp_ev) > 0:
        valuation["Enterprise Value"] = f"${fmp_ev[0].get('enterpriseValue', 0)/1e9:.1f}B"
    if yahoo_summary.get("trailingPE"):
        valuation["P/E (TTM)"] = f"{yahoo_summary['trailingPE']:.1f}"
    if yahoo_summary.get("forwardPE"):
        valuation["P/E (Forward)"] = f"{yahoo_summary['forwardPE']:.1f}"
    if fmp_ev and isinstance(fmp_ev, list) and len(fmp_ev) > 0:
        valuation["EV/EBITDA"] = f"{fmp_ev[0].get('evToEbitda', 0):.1f}"
    if yahoo_summary.get("priceToSalesTrailing12Months"):
        valuation["P/S"] = f"{yahoo_summary['priceToSalesTrailing12Months']:.2f}"
    if yahoo_summary.get("priceToBook"):
        valuation["P/B"] = f"{yahoo_summary['priceToBook']:.2f}"
    if fmp_dcf and isinstance(fmp_dcf, dict) and fmp_dcf.get("dcf"):
        valuation["DCF Value"] = f"${fmp_dcf['dcf']:.2f}"

    return valuation


def extract_analyst_estimates(enriched: Dict) -> List[Dict]:
    """Extract analyst estimates."""
    estimates = []
    fmp_estimates = enriched.get("fmp", {}).get("analyst_estimates", [])
    if fmp_estimates and isinstance(fmp_estimates, list):
        for est in fmp_estimates[:5]:
            estimates.append({
                "period": est.get("date", est.get("period", "")),
                "revenue": f"${est.get('estimatedRevenueAvg', 0)/1e9:.1f}B" if est.get('estimatedRevenueAvg') else "N/A",
                "eps": f"${est.get('estimatedEpsAvg', 0):.2f}" if est.get('estimatedEpsAvg') else "N/A",
                "count": est.get("numberAnalysts", 0)
            })
    return estimates


def _format_phases(phases) -> str:
    """Render ClinicalTrials.gov phase enums for humans.

    The API returns ["PHASE3"], ["NA"] (device studies have no phase) or None.
    Printing the raw enum produced cells like "PHASE3" and "NA".
    """
    if not phases:
        return "N/A"
    if isinstance(phases, str):
        phases = [phases]
    labels = []
    for phase in phases:
        p = str(phase).strip().upper()
        if p in {"", "NA"}:
            labels.append("N/A (device study)")
        elif p.startswith("PHASE"):
            labels.append("Phase " + p[5:].replace("_", "/"))
        elif p == "EARLY_PHASE1":
            labels.append("Early Phase 1")
        else:
            labels.append(p.title())
    # De-duplicate while preserving order.
    seen, out = set(), []
    for label in labels:
        if label not in seen:
            seen.add(label)
            out.append(label)
    return ", ".join(out) or "N/A"


def _format_status(status: str) -> str:
    """Render a ClinicalTrials.gov status enum for humans."""
    s = str(status or "").strip()
    if not s:
        return "N/A"
    return s.replace("_", " ").title()


def extract_clinical_data(enriched: Dict) -> tuple:
    """Extract clinical trials and FDA actions."""
    clinical = enriched.get("clinical", {})
    trials = clinical.get("trials", [])
    fda_actions = clinical.get("fda_actions", [])

    parsed_trials = []
    for t in trials[:20]:  # Limit to 20
        if "error" not in t:
            parsed_trials.append({
                "nct_id": t.get("nct_id", ""),
                "phase": _format_phases(t.get("phase")),
                "indication": ", ".join(t.get("conditions", [])[:2]),
                "status": _format_status(t.get("status", "")),
                "completion": t.get("completion_date", "")
            })

    return parsed_trials, fda_actions


def extract_major_holders(enriched: Dict) -> List[Dict]:
    """Extract major institutional holders."""
    holders = []
    fmp_holders = enriched.get("fmp", {}).get("institutional_holders", [])
    yahoo_holders = enriched.get("yahoo_finance", {}).get("major_holders", {})

    if fmp_holders and isinstance(fmp_holders, list):
        for h in fmp_holders[:10]:
            holders.append({
                "name": h.get("holder", ""),
                "shares": f"{h.get('shares', 0)/1e6:.1f}M",
                "pct": f"{h.get('percentage', 0)*100:.1f}",
                "change": h.get("change", "")
            })
    elif yahoo_holders and isinstance(yahoo_holders, dict):
        for h in yahoo_holders.get("institutions", [])[:10]:
            holders.append({
                "name": h.get("organization", ""),
                "shares": f"{h.get('shares', 0)/1e6:.1f}M",
                "pct": f"{h.get('pctHeld', 0)*100:.1f}",
                "change": ""
            })

    return holders


def generate_report(parsed_10k: Dict, enriched: Dict, output_file: str = None) -> str:
    """Generate the final markdown report."""

    # Extract data from parsed 10-K
    filing_info = parsed_10k.get("filing_info", {})
    sections = parsed_10k.get("sections", {})
    company_info = parsed_10k.get("company_info", {})

    ticker = enriched.get("metadata", {}).get("ticker", "")
    company_name = enriched.get("metadata", {}).get("company_name", "")
    cik = enriched.get("metadata", {}).get("cik", "")

    # Extract section content
    business_overview = sections.get("item1", {}).get("content", "Not available")[:3000]
    risk_factors = sections.get("item1a", {}).get("content", "Not available")
    mda = sections.get("item7", {}).get("content", "Not available")[:5000]

    risk_factors_table = _extract_risk_factors(risk_factors)

    # Extract financial data
    revenue_trend = extract_revenue_trend(parsed_10k, enriched)
    key_ratios = extract_key_ratios(enriched)
    valuation = extract_valuation(enriched)
    analyst_estimates = extract_analyst_estimates(enriched)
    clinical_trials, fda_actions = extract_clinical_data(enriched)
    major_holders = extract_major_holders(enriched)
    segments = extract_segments(parsed_10k, enriched)
    geographic = extract_geographic(parsed_10k, enriched)

    # Determine if healthcare
    is_healthcare = False
    sic = company_info.get("sic", "") or ""
    if sic and str(sic).startswith(("283", "384", "806")):
        is_healthcare = True
    # Also check from FMP profile
    fmp_profile = enriched.get("fmp", {}).get("profile", {})
    if isinstance(fmp_profile, list) and len(fmp_profile) > 0:
        sector = fmp_profile[0].get("sector", "") or ""
        if "healthcare" in sector.lower():
            is_healthcare = True
    elif isinstance(fmp_profile, dict):
        sector = fmp_profile.get("sector", "") or ""
        if "healthcare" in sector.lower():
            is_healthcare = True
    # And from Yahoo's asset profile, which is free and always populated.
    yahoo_profile = enriched.get("yahoo_finance", {}).get("asset_profile", {}) or {}
    if "healthcare" in str(yahoo_profile.get("sector", "")).lower():
        is_healthcare = True

    # Build template context
    context = {
        "company_name": company_name,
        "ticker": ticker,
        "cik": cik,
        "filing_date": filing_info.get("filing_date", ""),
        "report_date": filing_info.get("report_date", ""),
        "filing_url": filing_info.get("filing_url", ""),
        "generated_date": datetime.now().strftime("%Y-%m-%d"),
        "executive_summary": _build_executive_summary(
            company_name, ticker, filing_info, revenue_trend, segments,
            risk_factors_table, analyst_estimates
        ),
        "business_overview": business_overview,
        "segments": segments,
        "geographic": geographic,
        "key_products": _extract_key_products(sections),
        "risk_factors_summary": _build_risk_summary(risk_factors_table),
        "risk_factors_table": risk_factors_table,
        "revenue_trend": revenue_trend,
        "key_ratios": key_ratios,
        "balance_sheet_strength": _build_balance_sheet_note(enriched, key_ratios),
        "mda_results": mda[:3000] if mda != "Not available" else "MD&A section not fully parsed.",
        "mda_liquidity": _extract_subsection(mda, "liquidity", "capital resources"),
        "mda_accounting": _extract_subsection(mda, "critical accounting", "accounting estimates"),
        "mda_guidance": _extract_subsection(mda, "outlook", "guidance", "forward-looking"),
        "income_statement_highlights": _build_income_note(revenue_trend),
        "balance_sheet_highlights": _build_balance_sheet_note(enriched, key_ratios),
        "cash_flow_highlights": _build_cash_flow_note(enriched),
        "notable_footnotes": _build_footnote_note(sections),
        "valuation": valuation,
        "analyst_estimates": analyst_estimates,
        "dcf_valuation": f"DCF valuation from FMP: ${enriched.get('fmp', {}).get('dcf', {}).get('dcf', 'N/A')}"
                        if enriched.get('fmp', {}).get('dcf', {}).get('dcf') else "DCF valuation not available (requires FMP_API_KEY).",
        "recent_news": _build_news_note(enriched),
        "clinical_trials": clinical_trials,
        "fda_actions": fda_actions,
        "is_healthcare": is_healthcare,
        "clinical_suffix": " (Healthcare/Biotech)" if is_healthcare else "",
        "esg_summary": _build_esg_note(sections),
        "major_holders": major_holders,
        "insider_transactions": _build_insider_note(enriched),
        "board_leadership": _build_governance_note(sections),
        "sections": {k: {"title": v.get("title", k)} for k, v in sections.items()}
    }

    # Render template. autoescape must be OFF: this is Markdown, and escaping
    # would turn apostrophes in company names into &#39;. trim_blocks and
    # lstrip_blocks keep the {% for %} lines from injecting blank lines between
    # Markdown table rows, which breaks table rendering.
    env = Environment(autoescape=False, trim_blocks=True, lstrip_blocks=True)
    template = env.from_string(REPORT_TEMPLATE)
    report = template.render(**context)

    if output_file:
        Path(output_file).parent.mkdir(parents=True, exist_ok=True)
        with open(output_file, 'w', encoding="utf-8") as f:
            f.write(report)
        print(f"Report saved to {output_file}", file=sys.stderr)

    return report


def main():
    if len(sys.argv) < 3:
        print("Usage: python generate_report.py <parsed_10k.json> <enriched_data.json> [--output <file>]", file=sys.stderr)
        sys.exit(1)

    parsed_10k_file = sys.argv[1]
    enriched_file = sys.argv[2]
    output_file = None

    if "--output" in sys.argv:
        idx = sys.argv.index("--output")
        if idx + 1 < len(sys.argv):
            output_file = sys.argv[idx + 1]

    with open(parsed_10k_file) as f:
        parsed_10k = json.load(f)

    with open(enriched_file) as f:
        enriched = json.load(f)

    report = generate_report(parsed_10k, enriched, output_file)

    if output_file:
        print(json.dumps({"success": True, "output_file": output_file}))
    else:
        print(report)


if __name__ == "__main__":
    main()