#!/usr/bin/env python3
"""
Data Enrichment Script
Fetches supplemental data from Yahoo Finance, FMP, news, clinical trials, and regulatory sources.
"""

import json
import re
import sys
import os
import time
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict, field
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

# Try to import MCP tools - these would be available in the Claude environment
try:
    # These are placeholders - actual MCP calls would be made via the Claude tool system
    pass
except ImportError:
    pass


@dataclass
class YahooFinanceData:
    quote: Dict = field(default_factory=dict)
    summary: Dict = field(default_factory=dict)
    chart: Dict = field(default_factory=dict)
    key_statistics: Dict = field(default_factory=dict)
    financial_data: Dict = field(default_factory=dict)
    major_holders: Dict = field(default_factory=dict)
    insider_transactions: Dict = field(default_factory=dict)
    analyst_estimates: Dict = field(default_factory=dict)
    earnings_history: Dict = field(default_factory=dict)
    revenue_history: List[Dict] = field(default_factory=list)
    error: str = ""

@dataclass
class FMPData:
    profile: Dict = field(default_factory=dict)
    income_statement: List[Dict] = field(default_factory=list)
    balance_sheet: List[Dict] = field(default_factory=list)
    cash_flow: List[Dict] = field(default_factory=list)
    ratios: List[Dict] = field(default_factory=list)
    dcf: Dict = field(default_factory=dict)
    enterprise_value: List[Dict] = field(default_factory=list)
    analyst_estimates: List[Dict] = field(default_factory=list)
    earnings_surprises: List[Dict] = field(default_factory=list)
    sec_filings: List[Dict] = field(default_factory=list)
    insider_trading: List[Dict] = field(default_factory=list)
    institutional_holders: List[Dict] = field(default_factory=list)
    error: str = ""

@dataclass
class NewsData:
    articles: List[Dict] = field(default_factory=list)
    press_releases: List[Dict] = field(default_factory=list)
    analyst_ratings: List[Dict] = field(default_factory=list)
    error: str = ""

@dataclass
class ClinicalData:
    trials: List[Dict] = field(default_factory=list)
    fda_actions: List[Dict] = field(default_factory=list)
    error: str = ""

@dataclass
class EnrichedData:
    yahoo_finance: YahooFinanceData = field(default_factory=YahooFinanceData)
    fmp: FMPData = field(default_factory=FMPData)
    news: NewsData = field(default_factory=NewsData)
    clinical: ClinicalData = field(default_factory=ClinicalData)
    metadata: Dict = field(default_factory=dict)


def _unwrap_yahoo(value: Any) -> Any:
    """Collapse Yahoo's {"raw": x, "fmt": "y"} wrappers into plain values.

    quoteSummary returns every scalar as an object, so ``marketCap / 1e9``
    raised ``TypeError: unsupported operand type(s) for /: 'dict' and 'float'``.
    Lists and nested dicts (holder breakdowns, recommendations) are handled too.
    """
    if isinstance(value, dict):
        if "raw" in value and len(value) <= 3:
            return value["raw"]
        return {k: _unwrap_yahoo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unwrap_yahoo(v) for v in value]
    return value


class YahooFinanceFetcher:
    """Fetch data from Yahoo Finance.

    Yahoo's quoteSummary endpoint requires a session cookie plus a matching
    "crumb" token; unauthenticated requests return HTTP 401
    {"code":"Unauthorized","description":"Invalid Crumb"}. The cookie is issued
    by fc.yahoo.com and the crumb by /v1/test/getcrumb.
    """
    BROWSER_UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )

    def __init__(self, api_key: str = None):
        self.api_key = api_key
        self.base_url = "https://query1.finance.yahoo.com/v10/finance"
        self.base_url_v8 = "https://query1.finance.yahoo.com/v8/finance"
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.BROWSER_UA,
            "Accept": "application/json,text/plain,*/*",
        })
        self._crumb: Optional[str] = None

    def _get_crumb(self) -> Optional[str]:
        """Obtain and cache the Yahoo crumb token."""
        if self._crumb:
            return self._crumb
        try:
            # Establishes the session cookie (response body/status is irrelevant).
            self.session.get("https://fc.yahoo.com", timeout=20)
            resp = self.session.get(
                "https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=20
            )
            if resp.ok and resp.text and "<" not in resp.text:
                self._crumb = resp.text.strip()
        except Exception:
            pass
        return self._crumb

    def fetch_quote(self, ticker: str) -> Dict:
        url = f"{self.base_url}/quoteSummary/{ticker}"
        params = {
            "modules": "price,summaryDetail,defaultKeyStatistics,financialData,assetProfile",
            "crumb": self._get_crumb() or "",
        }
        try:
            resp = self.session.get(url, params=params, timeout=30)
            resp.raise_for_status()
            payload = resp.json().get("quoteSummary", {})
            results = payload.get("result") or []
            if not results:
                error = payload.get("error") or {}
                raise RuntimeError(error.get("description") or "empty quoteSummary result")
            return results[0]
        except Exception as e:
            return {"error": str(e)}

    def fetch_chart(self, ticker: str, period: str = "1y") -> Dict:
        url = f"{self.base_url_v8}/chart/{ticker}"
        params = {"range": period, "interval": "1d"}
        try:
            resp = self.session.get(url, params=params, timeout=30)
            resp.raise_for_status()
            payload = resp.json().get("chart", {})
            results = payload.get("result") or []
            if not results:
                error = payload.get("error") or {}
                raise RuntimeError(error.get("description") or "empty chart result")
            return results[0]
        except Exception as e:
            return {"error": str(e)}

    def fetch_all(self, ticker: str) -> YahooFinanceData:
        data = YahooFinanceData()
        quote_data = self.fetch_quote(ticker)
        if "error" in quote_data:
            data.error = quote_data["error"]
        else:
            # Yahoo wraps every scalar as {"raw": ..., "fmt": ...}. Unwrap here,
            # once, so consumers can treat the modules as plain dicts of numbers.
            data.quote = _unwrap_yahoo(quote_data.get("price", {}) or {})
            data.summary = _unwrap_yahoo(quote_data.get("summaryDetail", {}) or {})
            data.key_statistics = _unwrap_yahoo(quote_data.get("defaultKeyStatistics", {}) or {})
            data.financial_data = _unwrap_yahoo(quote_data.get("financialData", {}) or {})
            data.asset_profile = _unwrap_yahoo(quote_data.get("assetProfile", {}) or {})
            data.major_holders = _unwrap_yahoo(quote_data.get("majorHoldersBreakdown", {}) or {})

        data.chart = _unwrap_yahoo(self.fetch_chart(ticker))
        if isinstance(data.chart, dict) and "error" in data.chart:
            data.error = data.error or data.chart["error"]

        return data


class FMPFetcher:
    """Fetch data from Financial Modeling Prep."""

    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.environ.get("FMP_API_KEY")
        self.base_url = "https://financialmodelingprep.com/api/v3"

    def _get(self, endpoint: str, params: Dict = None) -> Any:
        if not self.api_key:
            return {"error": "FMP_API_KEY not set"}
        if params is None:
            params = {}
        params["apikey"] = self.api_key
        try:
            resp = requests.get(f"{self.base_url}/{endpoint}", params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            return {"error": str(e)}

    def fetch_profile(self, ticker: str) -> Dict:
        return self._get(f"profile/{ticker}")

    def fetch_income_statement(self, ticker: str, period: str = "annual", limit: int = 5) -> List[Dict]:
        return self._get(f"income-statement/{ticker}", {"period": period, "limit": limit})

    def fetch_balance_sheet(self, ticker: str, period: str = "annual", limit: int = 5) -> List[Dict]:
        return self._get(f"balance-sheet-statement/{ticker}", {"period": period, "limit": limit})

    def fetch_cash_flow(self, ticker: str, period: str = "annual", limit: int = 5) -> List[Dict]:
        return self._get(f"cash-flow-statement/{ticker}", {"period": period, "limit": limit})

    def fetch_ratios(self, ticker: str, period: str = "annual", limit: int = 5) -> List[Dict]:
        return self._get(f"ratios/{ticker}", {"period": period, "limit": limit})

    def fetch_dcf(self, ticker: str) -> Dict:
        return self._get(f"discounted-cash-flow/{ticker}")

    def fetch_enterprise_value(self, ticker: str, limit: int = 5) -> List[Dict]:
        return self._get(f"enterprise-values/{ticker}", {"limit": limit})

    def fetch_analyst_estimates(self, ticker: str, period: str = "annual", limit: int = 5) -> List[Dict]:
        return self._get(f"analyst-estimates/{ticker}", {"period": period, "limit": limit})

    def fetch_earnings_surprises(self, ticker: str, limit: int = 10) -> List[Dict]:
        return self._get(f"earnings-surprises/{ticker}", {"limit": limit})

    def fetch_sec_filings(self, ticker: str, limit: int = 20) -> List[Dict]:
        return self._get(f"sec-filings/{ticker}", {"limit": limit})

    def fetch_insider_trading(self, ticker: str, limit: int = 50) -> List[Dict]:
        return self._get(f"insider-trading/{ticker}", {"limit": limit})

    def fetch_institutional_holders(self, ticker: str) -> List[Dict]:
        return self._get(f"institutional-holder/{ticker}")

    def fetch_all(self, ticker: str) -> FMPData:
        data = FMPData()
        if not self.api_key:
            data.error = "FMP_API_KEY not configured"
            return data

        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = {
                executor.submit(self.fetch_profile, ticker): "profile",
                executor.submit(self.fetch_income_statement, ticker): "income_statement",
                executor.submit(self.fetch_balance_sheet, ticker): "balance_sheet",
                executor.submit(self.fetch_cash_flow, ticker): "cash_flow",
                executor.submit(self.fetch_ratios, ticker): "ratios",
                executor.submit(self.fetch_dcf, ticker): "dcf",
                executor.submit(self.fetch_enterprise_value, ticker): "enterprise_value",
                executor.submit(self.fetch_analyst_estimates, ticker): "analyst_estimates",
                executor.submit(self.fetch_earnings_surprises, ticker): "earnings_surprises",
                executor.submit(self.fetch_sec_filings, ticker): "sec_filings",
                executor.submit(self.fetch_insider_trading, ticker): "insider_trading",
                executor.submit(self.fetch_institutional_holders, ticker): "institutional_holders",
            }

            for future in as_completed(futures):
                key = futures[future]
                try:
                    result = future.result()
                    if isinstance(result, dict) and "error" in result:
                        data.error = data.error or result["error"]
                    else:
                        setattr(data, key, result)
                except Exception as e:
                    data.error = data.error or str(e)

        return data


class NewsFetcher:
    """Fetch recent news and press releases."""

    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.environ.get("NEWS_API_KEY")
        self.base_url = "https://newsapi.org/v2"

    def fetch_company_news(self, ticker: str, company_name: str, days: int = 30) -> List[Dict]:
        if not self.api_key:
            raise RuntimeError("NEWS_API_KEY not configured")
        from_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        params = {
            "q": f"{ticker} OR {company_name}",
            "from": from_date,
            "sortBy": "publishedAt",
            "language": "en",
            "pageSize": 50,
            "apiKey": self.api_key
        }
        try:
            resp = requests.get(f"{self.base_url}/everything", params=params, timeout=30)
            resp.raise_for_status()
            return resp.json().get("articles", [])
        except Exception as e:
            return [{"error": str(e)}]

    def fetch_press_releases(self, ticker: str, days: int = 30) -> List[Dict]:
        # Could use PR Newswire, Business Wire APIs, or SEC EDGAR 8-K filings
        # For now, return empty - would need specific API access
        return []

    def fetch_all(self, ticker: str, company_name: str) -> NewsData:
        data = NewsData()
        articles = self.fetch_company_news(ticker, company_name)
        # fetch_company_news reports failures as a single {"error": ...} entry;
        # surface that as NewsData.error instead of counting it as success.
        if articles and isinstance(articles[0], dict) and "error" in articles[0]:
            data.error = articles[0]["error"]
            data.articles = []
        else:
            data.articles = articles
        data.press_releases = self.fetch_press_releases(ticker)
        return data


class ClinicalTrialsFetcher:
    """Fetch clinical trials data from ClinicalTrials.gov API v2."""

    # API v2 requires uppercase enum values joined by commas. Sending the
    # human-readable form ("Active not recruiting") returns HTTP 400
    # "Invalid value in parameter `overallStatus`".
    #
    # COMPLETED is deliberately excluded: including it caused the report to list
    # a diabetes trial that finished in 2017 under a heading claiming active
    # trials. A completed study is not an active pipeline item.
    ACTIVE_STATUSES = (
        "RECRUITING,ACTIVE_NOT_RECRUITING,ENROLLING_BY_INVITATION,NOT_YET_RECRUITING"
    )

    def __init__(self):
        self.base_url = "https://clinicaltrials.gov/api/v2"

    def fetch_trials(self, company_name: str, conditions: List[str] = None) -> List[Dict]:
        # Search by lead sponsor, which is what actually identifies company trials.
        try:
            studies = self._query_sponsor(company_name)
            parsed = [self._parse_study(s) for s in studies]
            return self._keep_sponsored(parsed, company_name)
        except Exception as e:
            return [{"error": str(e)}]

    @staticmethod
    def _sponsor_tokens(name: str) -> List[str]:
        """Distinctive lowercase words of a company name."""
        stop = {"inc", "inc.", "plc", "ltd", "llc", "corp", "corporation", "co",
                "company", "the", "and", "of", "group", "holdings", "sa", "nv",
                "ag", "gmbh", "limited", "incorporated", "class", "a"}
        return [w for w in re.split(r"[^a-z0-9]+", name.lower()) if w and w not in stop]

    def _keep_sponsored(self, trials: List[Dict], company_name: str) -> List[Dict]:
        """Drop trials whose lead sponsor is not actually this company.

        ClinicalTrials.gov's ``query.spons`` is a fuzzy full-text match: the
        query "Apple Inc." returns trials sponsored by Apple Tree Dental and
        by universities studying Apple (the fruit), and those unrelated trials
        were published as Apple's clinical pipeline. The lead-sponsor name must
        contain every distinctive token of the company name.
        """
        tokens = self._sponsor_tokens(company_name)
        if not tokens:
            return trials
        kept = []
        for trial in trials:
            sponsor = (trial.get("sponsor") or "").lower()
            if all(token in sponsor for token in tokens):
                kept.append(trial)
        return kept

    # Legal-entity suffixes that the registry does not include in lead-sponsor
    # names. "Medtronic plc" matches zero trials; "Medtronic" matches 100+.
    LEGAL_SUFFIXES = (
        "incorporated", "inc", "corporation", "corp", "company", "plc",
        "limited", "ltd", "llc", "l.l.c.", "gmbh", "ag", "s.a.", "sa",
        "n.v.", "nv", "b.v.", "bv", "holdings", "group", "co.",
    )

    def _sponsor_variants(self, company_name: str) -> List[str]:
        """Generate sponsor query strings from a legal company name."""
        variants = [company_name.strip()]
        words = company_name.replace(",", " ").split()
        while words and words[-1].lower().strip(".") in self.LEGAL_SUFFIXES:
            words.pop()
        if words:
            trimmed = " ".join(words)
            if trimmed and trimmed not in variants:
                variants.append(trimmed)
        return [v for v in variants if v]

    def _query_sponsor(self, company_name: str) -> List[Dict]:
        """Query ClinicalTrials.gov by lead sponsor, retrying shorter names."""
        merged: Dict[str, Dict] = {}
        for variant in self._sponsor_variants(company_name):
            params = {
                "query.spons": variant,
                "filter.overallStatus": self.ACTIVE_STATUSES,
                "pageSize": 100,
                "format": "json",
            }
            resp = requests.get(f"{self.base_url}/studies", params=params, timeout=30)
            resp.raise_for_status()
            for study in resp.json().get("studies", []) or []:
                nct = (study.get("protocolSection", {})
                            .get("identificationModule", {})
                            .get("nctId", ""))
                if nct:
                    merged.setdefault(nct, study)
            if merged:
                break
        return list(merged.values())

    def _parse_study(self, study: Dict) -> Dict:
        protocol = study.get("protocolSection", {})
        identification = protocol.get("identificationModule", {})
        status = protocol.get("statusModule", {})
        design = protocol.get("designModule", {})
        conditions = protocol.get("conditionsModule", {})
        interventions = protocol.get("interventionsModule", {})
        contacts = protocol.get("contactsLocationsModule", {})
        sponsor_module = protocol.get("sponsorCollaboratorsModule", {})

        return {
            "nct_id": identification.get("nctId", ""),
            "title": identification.get("briefTitle", ""),
            "phase": design.get("phases", []),
            "status": status.get("overallStatus", ""),
            "conditions": conditions.get("conditions", []),
            "interventions": [i.get("name", "") for i in interventions.get("interventions", [])],
            "start_date": status.get("startDateStruct", {}).get("date", ""),
            "completion_date": status.get("completionDateStruct", {}).get("date", ""),
            "enrollment": design.get("enrollmentInfo", {}).get("count", 0),
            "locations": [loc.get("facility", "") for loc in (contacts.get("locations") or [])[:5]],
            "sponsor": sponsor_module.get("leadSponsor", {}).get("name", ""),
        }

    def fetch_fda_actions(self, company_name: str) -> List[Dict]:
        # openFDA enforcement/recall data. Kept as a stub: no free-text company
        # endpoint exists, so this stays empty rather than fabricating actions.
        return []

    def fetch_all(self, company_name: str) -> ClinicalData:
        data = ClinicalData()
        trials = self.fetch_trials(company_name)
        if trials and isinstance(trials[0], dict) and "error" in trials[0]:
            data.error = trials[0]["error"]
            data.trials = []
        else:
            data.trials = trials
        data.fda_actions = self.fetch_fda_actions(company_name)
        return data


def enrich_company_data(ticker: str, company_name: str, cik: str,
                        fmp_key: str = None, news_key: str = None) -> EnrichedData:
    """Main enrichment function - fetches from all sources in parallel."""
    enriched = EnrichedData()
    enriched.metadata = {
        "ticker": ticker,
        "company_name": company_name,
        "cik": cik,
        "enriched_at": datetime.now().isoformat(),
        "sources": []
    }

    def safe_result(future, empty_factory, label: str):
        """Return the dataclass, converting a crashed fetch into a recorded error.

        A missing optional API key (NEWS_API_KEY, FMP_API_KEY) used to raise out
        of ``future.result()`` here, aborting the whole report. Enrichment is
        best-effort: the 10-K itself is authoritative, so a dead source must
        only mark that section as unavailable.
        """
        try:
            return future.result()
        except Exception as exc:  # noqa: BLE001 - any source failure degrades
            degraded = empty_factory()
            degraded.error = f"{label}: {exc}"
            return degraded

    with ThreadPoolExecutor(max_workers=4) as executor:
        # Yahoo Finance (no API key needed for basic data)
        yahoo_future = executor.submit(YahooFinanceFetcher().fetch_all, ticker)

        # FMP (requires API key)
        fmp_future = executor.submit(FMPFetcher(fmp_key).fetch_all, ticker)

        # News (requires API key)
        news_future = executor.submit(NewsFetcher(news_key).fetch_all, ticker, company_name)

        # Clinical Trials (for healthcare companies)
        clinical_future = executor.submit(ClinicalTrialsFetcher().fetch_all, company_name)

        enriched.yahoo_finance = safe_result(yahoo_future, YahooFinanceData, "Yahoo Finance")
        enriched.fmp = safe_result(fmp_future, FMPData, "FMP")
        enriched.news = safe_result(news_future, NewsData, "News API")
        enriched.clinical = safe_result(clinical_future, ClinicalData, "ClinicalTrials.gov")

        # Track which sources succeeded
        if not enriched.yahoo_finance.error:
            enriched.metadata["sources"].append("yahoo_finance")
        if not enriched.fmp.error:
            enriched.metadata["sources"].append("fmp")
        if not enriched.news.error:
            enriched.metadata["sources"].append("news")
        if not enriched.clinical.error:
            enriched.metadata["sources"].append("clinical_trials")

    return enriched


def main():
    if len(sys.argv) < 3:
        print("Usage: python enrich_data.py <ticker> <company_name> [cik] [--fmp-key <key>] [--news-key <key>] [--output <file>]", file=sys.stderr)
        sys.exit(1)

    ticker = sys.argv[1]
    company_name = sys.argv[2]

    # The CIK is optional and positional, but must not swallow a flag. The
    # previous version accepted "--fmp-key" as argv[3] and then skipped the
    # key entirely, so every FMP call silently ran unauthenticated.
    rest = sys.argv[3:]
    cik = ""
    if rest and not rest[0].startswith("--"):
        cik = rest[0]
        rest = rest[1:]

    fmp_key = None
    news_key = None
    output_file = None

    for i, arg in enumerate(rest):
        if arg == "--fmp-key" and i + 1 < len(rest):
            fmp_key = rest[i + 1]
        elif arg == "--news-key" and i + 1 < len(rest):
            news_key = rest[i + 1]
        elif arg == "--output" and i + 1 < len(rest):
            output_file = rest[i + 1]

    print(f"Enriching data for {ticker} ({company_name})...", file=sys.stderr)
    enriched = enrich_company_data(ticker, company_name, cik, fmp_key, news_key)

    output = asdict(enriched)

    if output_file:
        with open(output_file, 'w') as f:
            json.dump(output, f, indent=2)
        print(f"Saved to {output_file}", file=sys.stderr)
        # Also print minimal success JSON to stdout for script chaining
        print(json.dumps({"success": True, "output_file": output_file, "sources": enriched.metadata.get("sources", [])}))
    else:
        print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()