#!/usr/bin/env python3
"""
10-K Filing Fetcher and Parser
Fetches the latest 10-K from SEC EDGAR and extracts all major sections.
"""

import json
import re
import sys
import time
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict, field
from datetime import datetime
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup

@dataclass
class FilingInfo:
    accession_number: str
    filing_date: str
    report_date: str
    form_type: str
    primary_document: str
    filing_url: str
    document_url: str

@dataclass
class SectionContent:
    section_id: str
    title: str
    content: str
    html_content: str = ""
    subsections: List['SectionContent'] = field(default_factory=list)

@dataclass
class Parsed10K:
    company_info: Dict
    filing_info: FilingInfo
    sections: Dict[str, SectionContent]
    financial_tables: List[Dict] = field(default_factory=list)
    metadata: Dict = field(default_factory=dict)

class SECEdgarFetcher:
    BASE_URL = "https://www.sec.gov"
    EDGAR_SEARCH_URL = "https://www.sec.gov/cgi-bin/browse-edgar"
    SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"

    def __init__(self, user_agent: str = "SEC-Report-Generator/1.0 (contact@example.com)"):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})
        self.rate_limit_delay = 0.1  # 10 requests per second max per SEC guidelines

    def _rate_limit(self):
        time.sleep(self.rate_limit_delay)

    def get_company_submissions(self, cik: str) -> Dict:
        """Get all submissions for a company from SEC EDGAR."""
        self._rate_limit()
        url = self.SUBMISSIONS_URL.format(cik=cik.zfill(10))
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        return response.json()

    def find_latest_10k(self, cik: str) -> Optional[FilingInfo]:
        """Find the latest 10-K filing for a company."""
        submissions = self.get_company_submissions(cik)

        # Look in recent filings first
        recent = submissions.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        accession_numbers = recent.get("accessionNumber", [])
        filing_dates = recent.get("filingDate", [])
        report_dates = recent.get("reportDate", [])
        primary_documents = recent.get("primaryDocument", [])

        for i, form in enumerate(forms):
            if form == "10-K":
                accession = accession_numbers[i].replace("-", "")
                filing_date = filing_dates[i]
                report_date = report_dates[i] if i < len(report_dates) else filing_date
                primary_doc = primary_documents[i] if i < len(primary_documents) else ""

                filing_url = f"{self.BASE_URL}/Archives/edgar/data/{int(cik)}/{accession}/"
                doc_url = f"{filing_url}{primary_doc}" if primary_doc else filing_url

                return FilingInfo(
                    accession_number=accession_numbers[i],
                    filing_date=filing_date,
                    report_date=report_date,
                    form_type="10-K",
                    primary_document=primary_doc,
                    filing_url=filing_url,
                    document_url=doc_url
                )

        # Check older filings if not in recent
        for filing_file in submissions.get("filings", {}).get("files", []):
            self._rate_limit()
            resp = self.session.get(f"{self.BASE_URL}{filing_file['name']}", timeout=30)
            resp.raise_for_status()
            older = resp.json()
            forms = older.get("form", [])
            accession_numbers = older.get("accessionNumber", [])
            filing_dates = older.get("filingDate", [])
            report_dates = older.get("reportDate", [])
            primary_documents = older.get("primaryDocument", [])

            for i, form in enumerate(forms):
                if form == "10-K":
                    accession = accession_numbers[i].replace("-", "")
                    filing_date = filing_dates[i]
                    report_date = report_dates[i] if i < len(report_dates) else filing_date
                    primary_doc = primary_documents[i] if i < len(primary_documents) else ""

                    filing_url = f"{self.BASE_URL}/Archives/edgar/data/{int(cik)}/{accession}/"
                    doc_url = f"{filing_url}{primary_doc}" if primary_doc else filing_url

                    return FilingInfo(
                        accession_number=accession_numbers[i],
                        filing_date=filing_date,
                        report_date=report_date,
                        form_type="10-K",
                        primary_document=primary_doc,
                        filing_url=filing_url,
                        document_url=doc_url
                    )

        return None

    def fetch_filing_html(self, filing_info: FilingInfo) -> str:
        """Fetch the HTML content of the 10-K filing."""
        self._rate_limit()
        response = self.session.get(filing_info.document_url, timeout=60)
        response.raise_for_status()
        return response.text

    def fetch_filing_index(self, filing_info: FilingInfo) -> List[Dict]:
        """Fetch the filing index to get all documents."""
        self._rate_limit()
        index_url = f"{filing_info.filing_url}index.json"
        response = self.session.get(index_url, timeout=30)
        if response.status_code == 200:
            return response.json().get("directory", {}).get("item", [])
        return []

class TenKParser:
    """Parse 10-K HTML into structured sections."""

    # Major 10-K section patterns: (item label, heading regex, display title).
    # The label is compared against headings found in the document body.
    SECTION_PATTERNS = {
        # Part I
        "item1": ("1", r"ITEM\s+1[.\s]*BUSINESS", "Business"),
        "item1a": ("1A", r"ITEM\s+1A[.\s]*RISK\s+FACTORS", "Risk Factors"),
        "item1b": ("1B", r"ITEM\s+1B[.\s]*UNRESOLVED\s+STAFF\s+COMMENTS", "Unresolved Staff Comments"),
        "item1c": ("1C", r"ITEM\s+1C[.\s]*CYBERSECURITY", "Cybersecurity"),
        "item2": ("2", r"ITEM\s+2[.\s]*PROPERTIES", "Properties"),
        "item3": ("3", r"ITEM\s+3[.\s]*LEGAL\s+PROCEEDINGS", "Legal Proceedings"),
        "item4": ("4", r"ITEM\s+4[.\s]*MINE\s+SAFETY\s+DISCLOSURES", "Mine Safety Disclosures"),
        # Part II
        "item5": ("5", r"ITEM\s+5[.\s]*MARKET\s+FOR\s+REGISTRANT", "Market for Registrant's Common Equity"),
        "item6": ("6", r"ITEM\s+6[.\s]*SELECTED\s+FINANCIAL\s+DATA", "Selected Financial Data"),
        "item7": ("7", r"ITEM\s+7[.\s]*MANAGEMENT", "Management's Discussion and Analysis"),
        "item7a": ("7A", r"ITEM\s+7A[.\s]*QUANTITATIVE\s+AND\s+QUALITATIVE", "Quantitative and Qualitative Disclosures"),
        "item8": ("8", r"ITEM\s+8[.\s]*FINANCIAL\s+STATEMENTS", "Financial Statements and Supplementary Data"),
        "item9": ("9", r"ITEM\s+9[.\s]*CHANGES\s+IN\s+AND\s+DISAGREEMENTS", "Changes in and Disagreements with Accountants"),
        "item9a": ("9A", r"ITEM\s+9A[.\s]*CONTROLS\s+AND\s+PROCEDURES", "Controls and Procedures"),
        "item9b": ("9B", r"ITEM\s+9B[.\s]*OTHER\s+INFORMATION", "Other Information"),
        "item9c": ("9C", r"ITEM\s+9C[.\s]*DISCLOSURE\s+REGARDING\s+FOREIGN", "Disclosure Regarding Foreign Jurisdictions"),
        # Part III
        "item10": ("10", r"ITEM\s+10[.\s]*DIRECTORS", "Directors, Executive Officers and Corporate Governance"),
        "item11": ("11", r"ITEM\s+11[.\s]*EXECUTIVE\s+COMPENSATION", "Executive Compensation"),
        "item12": ("12", r"ITEM\s+12[.\s]*SECURITY\s+OWNERSHIP", "Security Ownership of Certain Beneficial Owners and Management"),
        "item13": ("13", r"ITEM\s+13[.\s]*CERTAIN\s+RELATIONSHIPS", "Certain Relationships and Related Transactions"),
        "item14": ("14", r"ITEM\s+14[.\s]*PRINCIPAL\s+ACCOUNTANT", "Principal Accountant Fees and Services"),
        # Part IV
        "item15": ("15", r"ITEM\s+15[.\s]*EXHIBITS", "Exhibits and Financial Statement Schedules"),
        "item16": ("16", r"ITEM\s+16[.\s]*FORM\s+10-K\s+SUMMARY", "Form 10-K Summary"),
    }

    def __init__(self, html: str):
        self.soup = BeautifulSoup(html, 'html.parser')
        self.text = self._strip_page_furniture(
            self.soup.get_text(separator='\n', strip=True)
        )
        self.sections: Dict[str, SectionContent] = {}

    @staticmethod
    def _strip_page_furniture(text: str) -> str:
        """Remove EDGAR pagination headers and footers from the running text.

        10-Ks printed from EDGAR interleave ``<page number>`` and
        ``Table of Contents`` between words of a sentence, which produced
        fragments like "technological enhancements and\\n9\\nTable of Conten\\nts\\nnew
        indications". Because the furniture sits *inside* sentences it cannot be
        cut with the surrounding newlines; it is replaced with a single space so
        the sentence rejoins cleanly.
        """
        if not text:
            return text
        # EDGAR documents are full of non-breaking and typographic spaces
        # (\xa0, \u2007, \u202f). They are not matched by [ \t] in the section
        # heading regex, so Apple's "Item 1A.\xa0\xa0\xa0Risk Factors" heading
        # was invisible and only 3 of 16 sections were found.
        for space_char in ('\xa0', '\u2007', '\u202f', '\u2009', '\u200b'):
            text = text.replace(space_char, ' ')
        # "Table of Conten\nts" is what a hyphen-free line break does to the
        # literal header text after get_text() splits it.
        text = re.sub(r'\bTable\s+of\s+Conten\s*ts\b', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'\bTable\s+of\s+Contents\b', ' ', text, flags=re.IGNORECASE)
        # A bare page number alone on its line.
        text = re.sub(r'(?m)^\s*\d{1,3}\s*$', ' ', text)
        # Collapse the runs of blank space the removals leave behind.
        text = re.sub(r'[ \t]{2,}', ' ', text)
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text

    def parse(self) -> Dict[str, SectionContent]:
        """Parse the 10-K into sections."""
        # Find all section boundaries
        boundaries = self._find_section_boundaries()

        # Extract content for each section
        for i, (section_id, (start_pos, title)) in enumerate(boundaries):
            end_pos = boundaries[i + 1][1][0] if i + 1 < len(boundaries) else len(self.text)
            content = self.text[start_pos:end_pos].strip()

            # Also get HTML content
            html_content = self._get_html_for_range(start_pos, end_pos)

            self.sections[section_id] = SectionContent(
                section_id=section_id,
                title=title,
                content=content,
                html_content=html_content
            )

        # Parse financial tables
        self._parse_financial_tables()

        return self.sections

    def _find_section_boundaries(self) -> List[Tuple[str, Tuple[int, str]]]:
        """Find the start positions of each major section.

        A 10-K mentions item headings many times before the real section: in the
        table of contents, in forward-looking-statement cross references, and in
        "see Item 1A" pointers. Picking the first regex match therefore lands on
        a cross reference and yields a 42-character "Business" section.

        Strategy: locate the authoritative PART I heading, then take the first
        heading of each item that follows it, requiring headings to appear in
        ascending document order.
        """
        # The body of the report starts after the table of contents, which is
        # immediately followed by a "PART I" marker. Anchor on the last PART I
        # that precedes the first real item heading.
        part1_matches = [m.start() for m in re.finditer(r"^\s*PART\s+I\s*$", self.text, re.MULTILINE)]
        body_start = part1_matches[0] if part1_matches else 0

        # An item heading must start a line and be short (a real heading, not a
        # sentence that happens to mention the item).
        heading_re = re.compile(
            r"^[ \t]*(ITEM[ \t]+\d+[A-C]?)[ \t]*[.:\-\u2013\u2014]?[ \t]*([A-Z][^\n]{2,90})[ \t]*$",
            re.MULTILINE | re.IGNORECASE,
        )
        candidates: List[Tuple[int, str, str]] = []
        for m in heading_re.finditer(self.text):
            if m.start() < body_start:
                continue
            # A cross reference quotes the heading: ``… including “\nItem 1A.
            # Risk factors\n” in this annual report``. Alexandria's real Item 1A
            # begins 26 KB later, so without this guard the risk section was
            # 141 characters of pointer text.
            before = self.text[max(0, m.start() - 12):m.start()]
            after = self.text[m.end():m.end() + 12]
            if re.search(r"[\u201c\u201d\"\u2018\u2019']\s*$", before):
                continue
            if re.match(r"\s*[\u201c\u201d\"\u2018\u2019']", after):
                continue
            label = re.sub(r"\s+", " ", m.group(1).upper()).strip()
            label = re.sub(r"^ITEM\s+", "", label)
            candidates.append((m.start(), label, m.group(2).strip()))

        boundaries = []
        used_positions = []
        for section_id, (item_label, _pattern, title) in self.SECTION_PATTERNS.items():
            for pos, label, _ in candidates:
                if label != item_label:
                    continue
                if any(abs(pos - used) < 5 for used in used_positions):
                    continue
                boundaries.append((section_id, (pos, title)))
                used_positions.append(pos)
                break

        boundaries.sort(key=lambda x: x[1][0])
        return boundaries

    def _get_html_for_range(self, start: int, end: int) -> str:
        """Return HTML for a text range.

        Previously this returned `str(self.soup)` — the entire ~4 MB document —
        for every one of the ~20 sections, producing a ~75 MB intermediate JSON
        where the actual section text was a rounding error. Section text is
        already captured in `SectionContent.content`, so no HTML is duplicated
        here.
        """
        return ""

    # "(In thousands, except share and per share data)" and friends. The
    # declaration is normally in a caption *above* the table, not inside it.
    UNIT_PATTERN = re.compile(
        r'\(?\s*(?:dollars\s+)?in\s+(thousands|millions|billions)\b',
        re.IGNORECASE,
    )

    def _detect_table_unit(self, table) -> str:
        """Return 'thousands', 'millions' or 'billions' for a filing table.

        Every value in a 10-K table is expressed in one of these units, and the
        declaration sits in the caption or the first rows. Without it, tables
        reported in thousands (Alexandria Real Estate's, for example) were
        rendered as if they were millions: $2,184,889M of revenue instead of
        $2,185M.
        """
        # 1. The table's own first rows often carry the caption.
        own_cells = table.find_all(['td', 'th'])[:60]
        own_text = ' '.join(cell.get_text(' ', strip=True) for cell in own_cells)
        match = self.UNIT_PATTERN.search(own_text)
        if match:
            return match.group(1).lower()

        # 2. Otherwise walk backwards through the preceding text. The nearest
        #    declaration wins, bounded to a few thousand characters so a distant
        #    caption from an earlier statement cannot be borrowed.
        budget = 4000
        node = table
        steps = 0
        while budget > 0 and steps < 500:
            node = node.find_previous(string=True)
            if node is None:
                break
            text = str(node)
            budget -= len(text)
            steps += 1
            match = self.UNIT_PATTERN.search(text)
            if match:
                return match.group(1).lower()

        # Most 10-K statements are in millions when nothing is declared.
        return "millions"

    def _parse_financial_tables(self):
        """Extract financial statement tables from the filing."""
        tables = self.soup.find_all('table')
        financial_tables = []

        for table in tables:
            # Check if this looks like a financial table
            text = table.get_text(strip=True).lower()
            financial_keywords = ['revenue', 'net sales', 'net income', 'assets', 'liabilities', 'equity',
                                  'cash flow', 'earnings per share', 'consolidated',
                                  'operating profit', 'gross profit', 'united states', 'segment']
            if any(kw in text for kw in financial_keywords):
                rows = []
                for tr in table.find_all('tr'):
                    cells = [td.get_text(strip=True) for td in tr.find_all(['td', 'th'])]
                    if cells:
                        rows.append(cells)
                if rows:
                    financial_tables.append({
                        # The raw <table> markup of a 10-K can be tens of KB each
                        # and dominates the intermediate JSON; only a preview is
                        # ever consumed downstream.
                        'html': str(table)[:2000],
                        'rows': rows,
                        'text_preview': text[:500],
                        'unit': self._detect_table_unit(table),
                    })

        self.financial_tables = financial_tables


def main():
    if len(sys.argv) < 2:
        print("Usage: python fetch_10k.py <CIK> [--output <file>]", file=sys.stderr)
        sys.exit(1)

    cik = sys.argv[1]
    output_file = None
    if "--output" in sys.argv:
        idx = sys.argv.index("--output")
        if idx + 1 < len(sys.argv):
            output_file = sys.argv[idx + 1]

    fetcher = SECEdgarFetcher()
    print(f"Fetching submissions for CIK {cik}...", file=sys.stderr)

    filing_info = fetcher.find_latest_10k(cik)
    if not filing_info:
        print(f"No 10-K found for CIK {cik}", file=sys.stderr)
        sys.exit(1)

    print(f"Found 10-K: {filing_info.filing_date} (Report: {filing_info.report_date})", file=sys.stderr)
    print(f"Fetching document from {filing_info.document_url}...", file=sys.stderr)

    html = fetcher.fetch_filing_html(filing_info)
    print(f"Fetched {len(html)} characters", file=sys.stderr)

    parser = TenKParser(html)
    sections = parser.parse()

    result = Parsed10K(
        company_info={"cik": cik},
        filing_info=filing_info,
        sections=sections,
        financial_tables=parser.financial_tables,
        metadata={
            "parsed_at": datetime.now().isoformat(),
            "total_sections": len(sections),
            "total_financial_tables": len(parser.financial_tables)
        }
    )

    # Convert to serializable dict
    output = {
        "company_info": result.company_info,
        "filing_info": asdict(result.filing_info),
        "sections": {k: asdict(v) for k, v in result.sections.items()},
        "financial_tables": result.financial_tables,
        "metadata": result.metadata
    }

    if output_file:
        with open(output_file, 'w') as f:
            json.dump(output, f, indent=2)
        print(f"Saved to {output_file}", file=sys.stderr)
        # Also print minimal success JSON to stdout for script chaining.
        # filing_info MUST be included: the orchestrator reads the filing and
        # report dates from here to label the report and the DOCX title page.
        print(json.dumps({
            "success": True,
            "output_file": output_file,
            "filing_date": filing_info.filing_date,
            "report_date": filing_info.report_date,
            "filing_url": filing_info.filing_url,
            "filing_info": asdict(filing_info),
            "sections": len(sections),
        }))
    else:
        print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()