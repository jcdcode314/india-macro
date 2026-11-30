"""India Macroeconomic Intelligence Dashboard and its headless refresh command."""

from __future__ import annotations

import argparse
import calendar
import hashlib
import io
import json
import math
import os
import re
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import pandas as pd
import pdfplumber
import pypdfium2
import plotly.graph_objects as go
import requests
from filelock import FileLock, Timeout
from lxml import html
from openpyxl import load_workbook
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# Configuration and design

SCHEMA = 1
HISTORY_START = date(2016, 1, 1)
UTC = timezone.utc
INDIA = ZoneInfo("Asia/Kolkata")
NORMAL_INTERVAL = 86_400
MIN_DEMO_INTERVAL = 60
ROOT_DIR = Path(__file__).resolve().parent
NAVY, FOREST, AMBER = "#000080", "#146B39", "#964B08"
INK, MUTED, PAPER, GRID = "#17243B", "#526176", "#FFFFFF", "#E3E8EF"


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    return datetime.now(INDIA).date()


def setting(name: str, default: Any = None) -> Any:
    """Read environment settings, with Streamlit secrets as a UI-only fallback."""
    if name in os.environ:
        return os.environ[name]
    if os.environ.get("INDIA_MACRO_UI") == "1":
        import streamlit as st

        try:
            return st.secrets.get(name, default)
        except FileNotFoundError:
            pass
    return default


def interval_setting(name: str, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(setting(name, default)))
    except (ValueError, TypeError):
        return default


STYLE = """
<style>
:root {
  --im-navy: #000080; --im-ink: #17243b; --im-muted: #526176;
  --im-border: #d9e0e9; --im-paper: #fff; --im-bg: #f5f7fa;
}
[data-testid="stAppViewContainer"] {
  background: var(--im-bg); color: var(--im-ink);
  font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-variant-numeric: tabular-nums;
}
[data-testid="stAppViewContainer"] .block-container {
  max-width: 1600px; padding: 0 26px 1.2rem;
}
[data-testid="stHeader"] { background: transparent; height: 0; }
[data-testid="stToolbar"] { display: none; }
.st-key-dashboard, .st-key-overview, .st-key-controls {
  --gap: .40rem;
}
.st-key-dashboard[data-testid="stVerticalBlock"],
.st-key-dashboard [data-testid="stVerticalBlock"] { gap: var(--gap, .40rem); }
.im-header {
  margin: 0 -26px; padding: 10px 26px 9px;
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  background: linear-gradient(90deg,#ff9933 33.33%,#fff 33.33%,#fff 66.66%,#138808 66.66%)
    top / 100% 4px no-repeat, #fff;
  border-bottom: 1px solid var(--im-border);
}
.im-brand { display: flex; gap: 10px; align-items: center; }
.im-wheel {
  display: grid; place-items: center; width: 32px; height: 32px;
  flex: 0 0 32px; border: 1px solid #cbd4e3; border-radius: 50%;
  color: var(--im-navy);
}
.im-wheel::before {
  content: ""; display: block; width: 21px; height: 21px; border-radius: 50%;
  border: 1px solid var(--im-navy);
  background: radial-gradient(circle, #000080 0 2px, transparent 3px),
              repeating-conic-gradient(from 0deg, #000080 0 2deg, transparent 2deg 15deg);
}
.im-name { color: var(--im-navy); font-size: 14px; font-weight: 760; letter-spacing: .06em; }
.im-kicker, .im-status, .im-group small { color: var(--im-muted); font-size: 11px; }
.im-kicker { text-transform: uppercase; letter-spacing: .06em; }
.im-header-right { display: flex; align-items: center; gap: 18px; font-size: 11px; }
.im-header-right strong { color: var(--im-ink); }
.im-header-right a, .im-foot a { color: #243b78; font-weight: 650; }
.im-intro { padding-top: 8px; }
.im-intro .im-kicker { color: #146b39; font-weight: 750; }
.im-intro h1 { margin: 2px 0; padding: 0; color: var(--im-navy); font-size: 31px; line-height: 1.14; letter-spacing: -.035em; }
.im-intro p { margin: 3px 0 0; color: var(--im-muted); font-size: 14px; }
.im-strip {
  background: #fff; border: 1px solid var(--im-border); border-left: 3px solid #146b39;
  border-radius: 5px; padding: 4px 9px; display: flex; align-items: center;
  justify-content: space-between; flex-wrap: wrap; gap: 4px 16px; font-size: 11px; color: var(--im-muted);
}
.im-strip strong { color: var(--im-ink); }
.im-strip.demo { background: #fff8ef; border-left-color: #ff9933; }
.im-group { display:flex; align-items:baseline; flex-wrap:wrap; gap: 2px 8px; font-weight: 680; font-size: 13px; padding: 2px 0 0; color: var(--im-ink); }
.im-group small { font-weight: 400; }
.im-group { height: 1.25rem; flex-wrap: nowrap; position: relative; z-index: 1; white-space: nowrap; }
.im-group.im-pair { width: calc(200% + 10px); justify-content: space-between; }
.im-group.im-companion { visibility: hidden; }
.st-key-rowone > [data-testid="stVerticalBlock"] > [data-testid="stHorizontalBlock"],
.st-key-rowtwo > [data-testid="stVerticalBlock"] > [data-testid="stHorizontalBlock"],
.st-key-rowone > [data-testid="stHorizontalBlock"], .st-key-rowtwo > [data-testid="stHorizontalBlock"] {
  display: grid; grid-auto-columns: minmax(0, 1fr); grid-auto-flow: column;
  gap: 10px;
}
.st-key-overview [data-testid="stColumn"] { width: auto; min-width: 0; }
.st-key-overview [class*="st-key-card-"] {
  background: var(--im-paper); border: 1px solid var(--im-border); border-radius: 8px;
  padding: 7px 10px 4px; box-shadow: 0 1px 1px #17243b06;
}
.st-key-overview [class*="st-key-card-"][data-testid="stVerticalBlock"],
.st-key-overview [class*="st-key-card-"] [data-testid="stVerticalBlock"] { gap: .13rem; }
.im-tile h3 { font-size: 14px; font-weight: 700; margin: 0 0 2px; padding: 0; color: var(--im-ink); }
.im-tile .im-figure {
  font-size: 28px; line-height: 1.1; font-weight: 740; color: var(--im-ink);
  letter-spacing: -.035em; margin-top: 4px;
}
.im-tile .im-figure.im-empty { font-size: 19px; }
.im-meta, .im-foot, .im-note { color: var(--im-muted); font-size: 11.5px; line-height: 1.35; }
.im-meta { margin-top: 3px; }
.im-note { min-height: 1.4em; }
.im-foot {
  border-top: 1px solid var(--im-border); padding: 4px 0 0;
  display:flex; gap: 4px 8px; flex-wrap:wrap; justify-content: space-between;
}
.im-foot b { color: #414e62; font-weight: 640; }
.im-foot .attention { color: #864302; }
.im-tile [role="status"] { margin-left: 5px; color: var(--im-muted); font-size: 11px; }
.im-missing-window {
  display: grid; place-items: center; text-align: center; height: 113px;
  color: var(--im-muted); font-size: 12px; margin: 0;
}
.st-key-overview button { min-height: 1.45rem; padding: .05rem .4rem; }
.st-key-overview button p { font-size: 11px; }
.st-key-dashboard :is(button,a,input):focus-visible {
  outline: 2px solid #283593; outline-offset: 2px;
}
.st-key-indicator-selector [data-testid="stCaptionContainer"] p {
  color: var(--im-muted); font-size: .8125rem; line-height: 1.35;
}
@media (min-width: 1200px) {
  .st-key-indicator-selector[data-testid="stVerticalBlock"] {
    display: grid; grid-template-columns: max-content minmax(0,1fr);
    align-items: end; column-gap: .85rem;
  }
}
@media (max-width: 1020px) {
  .im-group { height: auto; min-height: 2.4rem; flex-wrap: wrap; white-space: normal; }
  .im-group.im-pair { width: 100%; justify-content: flex-start; }
  .im-group.im-companion { visibility: visible; }
  .st-key-rowone [data-testid="stHorizontalBlock"], .st-key-rowtwo [data-testid="stHorizontalBlock"] {
    display: grid;
    grid-template-columns: repeat(2,minmax(0,1fr));
    grid-auto-flow: row !important;
  }
}
@media (max-width: 580px) {
  [data-testid="stAppViewContainer"] .block-container { padding: 0 12px 1rem; }
  .im-header { margin: 0 -12px; padding-left: 12px; padding-right: 12px; }
  .im-header-right { display: block; text-align: right; }
  .im-header-right a { display: none; }
  .im-kicker { font-size: 9px; }
  .im-intro h1 { font-size: 28px; }
  .im-group { min-height: 1.5rem; }
  .st-key-rowone [data-testid="stHorizontalBlock"], .st-key-rowtwo [data-testid="stHorizontalBlock"] {
    display: grid; grid-template-columns: minmax(0,1fr);
  }
  .st-key-controls [data-testid="stHorizontalBlock"] {
    display: grid; grid-template-columns: minmax(0,1fr); gap: .25rem;
  }
}
</style>
"""


# Indicator registry and source contracts

MOSPI_API = "https://api.mospi.gov.in/api"
MOSPI_NAS = "https://esankhyiki.mospi.gov.in/macroindicators?product=nas"
MOSPI_CPI = "https://esankhyiki.mospi.gov.in/macroindicators?product=cpi"
RBI = "https://www.rbi.org.in/Scripts/"
HANDBOOK = RBI + "AnnualPublications.aspx?head=Handbook%20of%20Statistics%20on%20Indian%20Economy"
WSS = RBI + "WSSViewDetail.aspx?PARAM1=2&TYPE=Section"
PPAC = "https://ppac.gov.in/"
PPAC_PRICE = PPAC + "prices/international-prices-of-crude-oil"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DEXINUS"
H10 = "https://www.federalreserve.gov/releases/h10/hist/dat00_in.htm"
BIS_PAGE = "https://data.bis.org/topics/CBPOL/BIS%2CWS_CBPOL%2C1.0/D.IN"
BIS_DATA = "https://stats.bis.org/api/v1/data/BIS,WS_CBPOL,1.0/D.IN"
UNION_BUDGET = "https://www.indiabudget.gov.in/"
GDP_RELEASE = "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2304949&lang=1&reg=3"
CPI_RELEASE = "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2335416&lang=1&reg=3"
REPO_RELEASE = RBI + "FS_Notification.aspx?Id=13727&Mode=0"
CAB_RELEASE = RBI + "BS_PressReleaseDisplay.aspx?prid=63493"
CAB_POLICY = RBI + "FS_PressRelease.aspx?prid=63744"
RESERVES_RELEASE = RBI + "BS_ViewWssExtractdetails.aspx?id=64057"


@dataclass(frozen=True)
class Indicator:
    title: str
    units: str
    frequency: str
    display: str
    agency: str
    label: str
    url: str
    series: str
    color: str
    kind: str
    precision: int
    note: str
    definition: str
    lag: int
    minimum: int
    limits: tuple[float, float]


INDICATORS = {
    "gdp": Indicator("Real GDP growth", "% YoY", "Quarterly", "Quarterly",
                     "Ministry of Statistics and Programme Implementation", "MoSPI", MOSPI_NAS,
                     "NAS quarterly GDP at constant prices", FOREST, "line", 1,
                     "Real output growth, adjusted for price changes.",
                     "Quarterly growth in real GDP against the same fiscal quarter one year earlier.",
                     70, 8, (-40, 50)),
    "cpi": Indicator("Headline CPI inflation", "% YoY", "Monthly", "Monthly",
                     "Ministry of Statistics and Programme Implementation", "MoSPI", MOSPI_CPI,
                     "CPI All India, Combined, General", AMBER, "line", 2,
                     "Retail price pressure relative to the policy target.",
                     "All-India headline consumer prices for the combined rural and urban population.",
                     18, 12, (-15, 35)),
    "repo": Indicator("RBI policy repo rate", "% per year", "Daily", "Month-end",
                      "Reserve Bank of India", "RBI · BIS", BIS_PAGE, "BIS WS_CBPOL D.IN",
                      NAVY, "step", 2, "The policy rate and the cost of rupee funding.",
                      "Overnight policy repo rate under the RBI liquidity adjustment facility.",
                      14, 100, (0, 35)),
    "fiscal": Indicator("Central government fiscal deficit", "% of GDP", "Annual (FY)", "Annual (FY)",
                        "Reserve Bank of India / Government of India", "RBI · Union Budget", HANDBOOK,
                        "Select Fiscal Indicators of the Central Government, gross fiscal deficit",
                        NAVY, "bar", 2, "A higher positive ratio indicates a larger deficit.",
                        "Union government gross fiscal deficit as a share of GDP, excluding state government finances.",
                        490, 8, (-15, 30)),
    "oil": Indicator("Indian basket crude oil", "USD/barrel", "Monthly", "Monthly average",
                     "Petroleum Planning & Analysis Cell", "PPAC", PPAC_PRICE, "Indian Basket FOB, USD/barrel",
                     AMBER, "line", 2, "Cost exposure on imported crude oil.",
                     "FOB price of the Indian basket of imported crude grades, averaged over the month.",
                     60, 10, (0, 250)),
    "cab": Indicator("Current account balance", "% of GDP", "Quarterly", "Quarterly",
                     "Reserve Bank of India", "RBI · BoP", CAB_RELEASE, "Quarterly current account balance / GDP",
                     AMBER, "balance", 1, "Surpluses are positive and deficits are negative.",
                     "Goods, services, primary income and secondary income balances relative to quarterly GDP.",
                     100, 4, (-20, 20)),
    "fx": Indicator("Nominal INR per USD", "INR/USD", "Daily", "Month-end",
                    "Federal Reserve Board", "Federal Reserve · FRED",
                    "https://fred.stlouisfed.org/series/DEXINUS/", "H.10 / FRED DEXINUS",
                    NAVY, "line", 4, "Higher INR per USD means rupee depreciation.",
                    "Indian rupees per U.S. dollar. A lower quote means rupee appreciation. "
                    "The USD value of one rupee is the reciprocal of the displayed quote.",
                    12, 100, (0, 200)),
    "reserves": Indicator("Total foreign exchange reserves", "USD billions", "Weekly", "Weekly",
                          "Reserve Bank of India", "RBI · WSS", WSS, "WSS Foreign Exchange Reserves, total",
                          FOREST, "line", 3, "External liquidity, including valuation effects.",
                          "Total official foreign currency assets, gold, SDRs and IMF reserve position.",
                          17, 35, (0, 1800)),
}

GROUPS = (
    ("Growth and price stability", "Is growth sustainable?", ("gdp", "cpi")),
    ("Monetary policy and public finances", "How much policy flexibility remains?", ("repo", "fiscal")),
    ("External economic pressures", "What drives external financing risk?", ("oil", "cab")),
    ("Currency and financial resilience", "Can India absorb external shocks?", ("fx", "reserves")),
)
ESTIMATES = {"Budget estimate", "Revised estimate", "Estimate"}
PARTIAL = {"Month to date"}


class SourceError(ValueError):
    """A source could not supply an identifiable, usable response."""


@dataclass(frozen=True)
class Observation:
    date: str
    value: float
    original_value: float
    original_units: str
    source_url: str
    series: str
    method: str
    methodology: str = ""
    publication: str = ""
    status: str = "Published"
    reference_period: str = ""
    retrieved_at: str = ""


@dataclass
class Feed:
    points: list[Observation]
    method: str
    notes: list[str] = field(default_factory=list)


def observation(day: date, value: float, units: str, url: str, series: str, method: str,
                *, original: float | None = None, **metadata: str) -> Observation:
    return Observation(day.isoformat(), value, value if original is None else original,
                       units, url, series, method, **metadata)


@dataclass(frozen=True)
class Document:
    url: str
    content: bytes

    def html(self) -> html.HtmlElement:
        try:
            return html.fromstring(self.content)
        except (ValueError, TypeError) as exc:
            raise SourceError("Source did not return readable HTML") from exc

    def json(self) -> Any:
        try:
            return json.loads(self.content)
        except (ValueError, UnicodeError) as exc:
            raise SourceError("Source did not return readable JSON") from exc


# Bounded HTTP and source document readers

class HTTP:
    """Allow short retries for public read requests, with an overall body-size limit."""

    def __init__(self) -> None:
        self.session = requests.Session()
        retry = Retry(total=2, backoff_factor=.4, backoff_max=1.5, status_forcelist=(408, 500, 502, 503, 504),
                      allowed_methods=frozenset({"GET", "HEAD"}), respect_retry_after_header=False)
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.headers["User-Agent"] = "IndiaMacroDashboard/1.0 (academic statistical research)"
        self.session.headers["Accept"] = "*/*"

    def __enter__(self) -> HTTP:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.session.close()

    def get(self, url: str, params: dict | None = None, *, limit: int = 24_000_000) -> Document:

        return self.request("GET", url, params=params, limit=limit)

    def form(self, url: str, data: dict, *, referer: str = "") -> Document:
        headers = {"Referer": referer} if referer else {}
        return self.request("POST", url, data=data, headers=headers, limit=24_000_000)

    def request(self, method: str, url: str, *, limit: int, **kwargs: Any) -> Document:
        host = urlsplit(url).hostname or "Official source"
        try:
            with self.session.request(method, url, timeout=(5, 12), stream=True, **kwargs) as response:
                if response.status_code == 429:
                    raise SourceError(f"{host} rate limited the request (HTTP 429)")
                response.raise_for_status()
                data = bytearray()
                deadline = time.monotonic() + 25
                for chunk in response.iter_content(128_000):
                    data.extend(chunk)
                    if len(data) > limit or time.monotonic() > deadline:
                        raise SourceError(f"{host} exceeded the download size or time limit")
                if not data:
                    raise SourceError(f"{host} returned an empty document")
                return Document(response.url, bytes(data))
        except requests.HTTPError as exc:
            raise SourceError(f"{host} returned HTTP {exc.response.status_code} for {urlsplit(url).path}") from exc
        except requests.Timeout as exc:
            raise SourceError(f"{host} timed out") from exc
        except requests.RequestException as exc:
            raise SourceError(f"{host} could not be reached ({type(exc).__name__})") from exc


def text(element: Any) -> str:
    return " ".join(" ".join(element.itertext()).split())


def normal(value: Any) -> str:
    return re.sub(r"\s+", " ", str("" if value is None else value).replace("–", "-").replace("−", "-")).strip()


def tables(document: html.HtmlElement) -> Iterable[list[list[str]]]:
    for table in document.xpath("//table[not(descendant::table)]"):
        yield [[text(cell) for cell in row.xpath("./th | ./td")] for row in table.xpath(".//tr")]


def anchors(document: Document) -> Iterable[tuple[str, str]]:
    for anchor in document.html().xpath("//a[@href]"):
        yield text(anchor), urljoin(document.url, anchor.get("href"))


def numeric(value: Any) -> float | None:
    if value is None or normal(value).lower() in {"", ".", "-", "na", "n.a.", "nan", "n/a", "nd", "nil", "—"}:
        return None
    cleaned = normal(value).replace(",", "")
    cleaned = re.sub(r"\s*[%*†#]+$", "", cleaned)
    if re.fullmatch(r"\([\d.]+\)", cleaned):
        cleaned = "-" + cleaned[1:-1]
    try:
        result = float(cleaned)
    except ValueError as exc:
        raise SourceError(f"Unexpected numeric field: {cleaned[:36]}") from exc
    if not math.isfinite(result):
        raise SourceError("Non-finite observation")
    return result


def month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def fiscal_year_start(label: Any) -> int:
    match = re.search(r"\b(20\d{2}|19\d{2})\s*[-/]\s*(\d{4}|\d{2})\b", normal(label))
    if not match:
        raise SourceError(f"Expected an Indian fiscal year, found {normal(label)[:35]}")
    year = int(match[1])
    if int(match[2][-2:]) != (year + 1) % 100:
        raise SourceError("Fiscal year does not end in the following calendar year")
    return year


def fiscal_quarter(year: int, quarter: int) -> date:
    if quarter not in range(1, 5):
        raise SourceError("Unexpected Indian fiscal quarter")
    return (date(year, 6, 30), date(year, 9, 30), date(year, 12, 31), date(year + 1, 3, 31))[quarter - 1]


def parse_date(value: str, formats: Iterable[str]) -> date:
    for fmt in formats:
        try:
            return datetime.strptime(normal(value), fmt).date()
        except ValueError:
            continue
    raise SourceError(f"Unexpected source date: {normal(value)[:36]}")


def publication_date(document: Document) -> str:
    source = document.html()
    candidates = source.xpath('//*[@id="lblDate" or @id="lbl_PubDate" or contains(@class,"publishdatesmall")]')
    if candidates:
        segment = " ".join(text(item) for item in candidates)
    else:
        body = text(source)
        match = re.search(r"(?:Date\s*:|Posted On\s*:)\s*([\dA-Za-z ,]{8,32})", body, re.I)
        segment = match[1] if match else ""
    for pattern, formats in (
        (r"\b[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4}\b", ("%b %d, %Y", "%B %d, %Y")),
        (r"\b\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}\b", ("%d %b %Y", "%d %B %Y")),
    ):
        if match := re.search(pattern, segment):
            try:
                return parse_date(match[0].title(), formats).isoformat()
            except SourceError:
                continue
    return ""


def workbook_rows(document: Document, sheet_name: str | None = None) -> list[list[Any]]:
    try:
        with io.BytesIO(document.content) as buff:
            book = load_workbook(buff, read_only=True, data_only=True)
            try:
                sheets = [book[sheet_name]] if sheet_name else book.worksheets
                for sheet in sheets:
                    sheet.reset_dimensions()
                return [list(row) for sheet in sheets for row in sheet.values
                        if any(cell is not None for cell in row)]
            finally:
                book.close()
    except (ValueError, OSError, KeyError) as exc:
        raise SourceError("Official workbook could not be read") from exc


def documents_matching(document: Document, pattern: str) -> list[str]:
    return list(dict.fromkeys(url for label, url in anchors(document)
                              if re.search(pattern, label, re.I) and url.startswith("https://")))


def pdf_pages(document: Document, needle: str) -> list[str]:
    if not document.content.startswith(b"%PDF"):
        raise SourceError("Official report was expected to be a PDF")
    matching_pages = []
    with pypdfium2.PdfDocument(document.content) as pdf:
        for index in range(len(pdf)):
            page = pdf[index]
            try:
                fragment = page.get_textpage()
                try:
                    if re.search(needle, normal(fragment.get_text_bounded()), re.I):
                        matching_pages.append(index)
                finally:
                    fragment.close()
            finally:
                page.close()
    matched = []
    if matching_pages:
        with pdfplumber.open(io.BytesIO(document.content), pages=[index + 1 for index in matching_pages]) as pdf:
            for page in pdf.pages:
                matched.append(page.extract_text(layout=True) or "")
                page.close()
    if not matched:
        raise SourceError("Expected table was not present in the official report")
    return matched


# Source adapters and economic transformations

def records(document: Document, columns: set[str]) -> pd.DataFrame:
    try:
        frame = pd.read_csv(io.BytesIO(document.content), dtype=str, keep_default_na=False)
    except (ValueError, pd.errors.ParserError) as exc:
        raise SourceError("Official CSV could not be read") from exc
    if not columns.issubset(frame.columns) or frame.empty:
        raise SourceError("Official CSV schema or series identifier changed")
    return frame


def fetch_fx(http: HTTP, previous: list[Observation]) -> Feed:
    try:
        document = http.get(FRED)
        frame = records(document, {"observation_date", "DEXINUS"})
    except SourceError:
        document = http.get(H10)
        body = normal(text(document.html()))
        if not re.search(r"INDIA.{0,25}RUPEE", body, re.I) or not re.search(r"per\s+U\.?S\.?\s+dollar", body, re.I):
            raise SourceError("Federal Reserve H.10 quotation or country was not identified")
        points = []
        for rows in tables(document.html()):
            for row in rows:
                if len(row) == 2 and re.fullmatch(r"\d{1,2}-[A-Z]{3}-\d{2}", row[0]):
                    day = parse_date(row[0], ("%d-%b-%y",))
                    value = numeric(row[1])
                    if day >= HISTORY_START and value is not None and day.weekday() < 5 and value > 0:
                        points.append(observation(day, value, "INR/USD", document.url, "DEXINUS",
                                                  "Published H.10 rupees per U.S. dollar"))
        return Feed(points, "Federal Reserve Board H.10 direct HTML. FRED CSV was unavailable.")
    points = []
    for stamp, rate in frame[["observation_date", "DEXINUS"]].itertuples(index=False, name=None):
        day = date.fromisoformat(stamp)
        value = numeric(rate)
        if day >= HISTORY_START and value is not None:
            if day.weekday() >= 5 or value <= 0:
                raise SourceError("Unexpected H.10 date or INR/USD quotation")
            points.append(observation(day, value, "INR/USD", document.url, "DEXINUS",
                                      "Published H.10 rupees per U.S. dollar"))
    return Feed(points, "Federal Reserve Board H.10 via FRED CSV. Last dated daily observation per completed month.")


def fetch_repo(http: HTTP, previous: list[Observation]) -> Feed:
    document = http.get(BIS_DATA, {"startPeriod": HISTORY_START.isoformat(), "format": "csv"})
    required = {"FREQ", "REF_AREA", "UNIT_MEASURE", "UNIT_MULT", "SOURCE_REF", "COMPILATION",
                "TIME_PERIOD", "OBS_VALUE", "OBS_STATUS"}
    frame = records(document, required)
    if (not frame["FREQ"].eq("D").all() or not frame["REF_AREA"].eq("IN").all()
            or not frame["UNIT_MEASURE"].eq("368").all() or not frame["UNIT_MULT"].eq("0").all()
            or not frame["SOURCE_REF"].eq("Reserve Bank of India").all()
            or not frame["COMPILATION"].str.contains("official repo overnight rate", case=False).all()):
        raise SourceError("BIS definition differs from the Indian daily policy repo rate")
    labels = {"A": "Published", "P": "Provisional", "E": "Estimate"}
    points = []
    for stamp, rate, status in frame[["TIME_PERIOD", "OBS_VALUE", "OBS_STATUS"]].itertuples(index=False, name=None):
        value = numeric(rate)
        if value is not None:
            if status not in labels:
                raise SourceError(f"Unrecognized BIS observation status {status[:12]}")
            points.append(observation(date.fromisoformat(stamp), value, "% per year", document.url, "WS_CBPOL D.IN",
                                      "Published daily policy setting", status=labels[status]))
    return Feed(points, "BIS SDMX CSV, RBI source. Latest dated daily setting in each completed month.")


def handbook_table(http: HTTP, pattern: str, index: str = HANDBOOK) -> tuple[Document, str]:
    directory = http.get(index)
    for anchor in directory.html().xpath("//a[@href]"):
        if not re.search(pattern, normal(text(anchor)), re.I):
            continue
        row = anchor.xpath("ancestor::tr[1]")
        for link in (row[0].xpath(".//a/@href") if row else []):
            if link.lower().endswith(".xlsx"):
                return http.get(urljoin(directory.url, link)), urljoin(directory.url, anchor.get("href"))
        url = urljoin(directory.url, anchor.get("href"))
        return http.get(url), url
    raise SourceError("Expected RBI table was not listed in the current Handbook index")


def source_rows(document: Document) -> list[list[Any]]:
    return workbook_rows(document) if document.content.startswith(b"PK\x03\x04") else [
        row for table in tables(document.html()) for row in table
    ]


def fiscal_points(rows: list[list[Any]], document: Document, release: str) -> list[Observation]:
    notes = " ".join(normal(cell) for row in rows for cell in row
                     if re.search(r"\b(?:revised|budget|provisional) estimates?\b", normal(cell), re.I))
    statuses = {}
    for match in re.finditer(r"\b(20\d\d-\d\d)\b.{0,28}?\b(revised estimates?|budget estimates?|"
                             r"provisional (?:estimates?|actuals?|accounts?))", notes, re.I):
        label = match[2].title().split()[0]
        statuses[fiscal_year_start(match[1])] = {
            "Revised": "Revised estimate", "Budget": "Budget estimate", "Provisional": "Provisional"
        }[label]
    column = None
    points = []
    for row in rows:
        labels = [normal(cell).lower() for cell in row]
        if "gross fiscal deficit" in labels and "net fiscal deficit" in labels:
            column = labels.index("gross fiscal deficit")
        elif points and any(label.startswith(("gross tax", "direct tax", "b. tax")) for label in labels):
            break
        elif column is not None and len(row) > column and re.match(r"^(19|20)\d{2}-\d{2}\b", labels[0]):
            year = fiscal_year_start(labels[0])
            value = numeric(row[column])
            if value is None:
                continue
            status = statuses.get(year, "Actual")
            if status == "Actual" and fiscal_quarter(year, 4) > today():
                raise SourceError("Future fiscal period lacks an explicit estimate status")
            points.append(observation(fiscal_quarter(year, 4), value, "% of GDP", document.url,
                                      "Central government gross fiscal deficit", "Published share of GDP",
                                      publication=release, status=status))
    if not points or not statuses:
        raise SourceError("RBI fiscal table is missing ratios or its vintage notes")
    return points


def fetch_fiscal(http: HTTP, previous: list[Observation]) -> Feed:
    document, page = handbook_table(http, r"select fiscal indicators of the central government.*GDP")
    primary = http.get(page) if page != document.url else document
    release = publication_date(primary)
    try:
        points = fiscal_points(source_rows(document), document, release)
    except SourceError:
        points = fiscal_points(source_rows(primary), primary, release)
    return Feed(points, "RBI Handbook, Select Fiscal Indicators of the Central Government. "
                "Published ratio and account status from the official table.")


def latest_in_month(points: list[Observation], end: date) -> list[Observation]:
    """Keep the last dated observation of each completed calendar month."""
    latest = {}
    for point in sorted(points, key=lambda point: point.date):
        day = date.fromisoformat(point.date)
        if day <= end and (day.year, day.month) < (today().year, today().month):
            latest[day.year, day.month] = point
    return list(latest.values())


def yoy_from_levels(levels: list[Observation], months: int) -> list[Observation]:
    """Calculate growth only where an exact, same-methodology prior period exists."""
    lookup = {(point.date[:7], point.methodology): point for point in levels}
    result = []
    for point in levels:
        day = date.fromisoformat(point.date)
        year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
        prior = lookup.get((f"{year:04}-{month + 1:02}", point.methodology))
        if prior and prior.value > 0 and point.value > 0:
            result.append(replace(point, value=100 * (point.value / prior.value - 1),
                                  method=f"100 × (level / same-methodology level {months} months earlier − 1)"))
    return result


def mospi_records(http: HTTP, endpoint: str, **params: Any) -> tuple[str, list[dict]]:
    pages = 1
    rows = []
    for index in range(1, 13):
        doc = http.get(MOSPI_API + endpoint, {**params, "Format": "JSON", "limit": 100, "page": index})
        data = doc.json()
        if not isinstance(data, dict) or data.get("statusCode") is not True or not isinstance(data.get("data"), list):
            raise SourceError("Unexpected eSankhyiki data envelope")
        rows.extend(data["data"])
        if index == 1:
            first_url = doc.url
            meta = data.get("meta_data", {})
            pages = int(meta.get("totalPages") or 1)
            total_records = int(meta.get("totalRecords", len(rows)))
            if pages > 12:
                raise SourceError("eSankhyiki returned too many pages for this specific filter")
        if index >= pages:
            if len(rows) != total_records:
                raise SourceError("eSankhyiki returned an incomplete paginated result")
            return first_url, rows
    raise SourceError("eSankhyiki page count exceeded the query limit")


def nas_rates(http: HTTP, base: str, series: str, code: int) -> list[Observation]:
    endpoint = "/nas/getNASData"
    url, data = mospi_records(http, endpoint, base_year=base, series=series, indicator_code=code, frequency_code=2)
    published = code == 22
    expected_indicator, expected_unit = ("GDP Growth Rate", "%") if published else ("Gross Domestic Product", "₹ Crore")
    points = []
    for row in data:
        if (row.get("base_year") != base or row.get("series") != series
                or row.get("indicator") != expected_indicator or row.get("frequency") != "Quarterly"
                or row.get("unit") != expected_unit or not re.fullmatch(r"Q[1-4]", str(row.get("quarter", "")))):
            raise SourceError("eSankhyiki NAS series identity, price unit or fiscal quarter changed")
        value = numeric(row["constant_price"])
        if value is None:
            continue
        vintage = normal(row.get("revision"))
        status = "Revised" if "revised" in vintage.lower() else "Provisional" if "provisional" in vintage.lower() else "Published"
        points.append(observation(
            fiscal_quarter(fiscal_year_start(row["year"]), int(row["quarter"][1])),
            value, "% YoY" if published else "INR crore at constant prices", url, "NAS GDP " + str(code),
            "Published real GDP YoY growth" if published else "Official constant-price quarterly GDP level",
            methodology=base, status=status,
        ))
    return points


def fetch_nas_gdp(http: HTTP, previous: list[Observation]) -> Feed:
    title = "eSankhyiki NAS JSON, quarterly GDP growth at constant prices"
    metadata = http.get(MOSPI_API + "/nas/getNasIndicatorList", {"account_code": 1}).json()["data"]
    descriptions = {entry["indicator_code"]: entry["description"] for entry in metadata["quarter_indicator"]}
    if descriptions.get(22) != "GDP Growth Rate" or descriptions.get(5) != "Gross Domestic Product":
        raise SourceError("MoSPI quarterly GDP identifiers or metadata changed")
    bases = sorted({str(row["base_year"]) for row in metadata["base_year"]}, reverse=True)
    supported = {str(entry["series"]) for entry in metadata["frequency"] if entry["description"] == "Quarterly"}
    if not bases or not supported:
        raise SourceError("MoSPI does not advertise any quarterly GDP series")
    current_base = bases[0]
    points_by_date = {}
    for base in bases:
        for series in ("Current", "Back"):
            if series == "Back" and not any("Back" in value for value in supported):
                continue
            rates = nas_rates(http, base, series, 22)
            if not rates:
                rates = yoy_from_levels(nas_rates(http, base, series, 5), 12)
            for point in rates:
                if point.date >= HISTORY_START.isoformat():
                    points_by_date.setdefault(point.date, point)
    if not any(p.methodology == current_base for p in points_by_date.values()):
        raise SourceError(f"MoSPI did not supply usable quarterly real GDP for base {current_base}")
    return Feed(list(points_by_date.values()), title,
                ["Each period uses the latest applicable base. Separate lines mark base-year boundaries."])


def cpi_points(http: HTTP, series: str) -> tuple[list[Observation], list[Observation]]:
    url, rows = mospi_records(http, "/cpi/getCPIData", base_year="2024", series=series,
                             state_code=1, sector_code=3, division_code=0)
    rates, levels = [], []
    seen = set()
    for row in rows:
        if (row.get("base_year") != "2024" or row.get("series") != series or row.get("state") != "All India"
                or row.get("sector") != "Combined" or row.get("division") != "CPI (General)"
                or row.get("group") or row.get("item")):
            raise SourceError("CPI response includes a different geography, sector, index or statistical base")
        if row.get("month") not in calendar.month_name:
            raise SourceError("CPI response month is unrecognized")
        year = int(row["year"])
        month = list(calendar.month_name).index(row["month"])
        period = month_end(year, month)
        if period in seen:
            raise SourceError("MoSPI CPI contains a duplicate combined general index")
        seen.add(period)
        method = "2024 (official linked back series)" if series == "Back" else "2024"
        label = "Rebased history" if series == "Back" else "Published"
        index = numeric(row.get("index"))
        inflation = numeric(row.get("inflation"))
        if index is not None:
            levels.append(observation(period, index, "Index, 2024=100", url, INDICATORS["cpi"].series,
                                      "MoSPI headline index", methodology=method, status=label))
        if inflation is not None:
            rates.append(observation(period, inflation, "% YoY", url, INDICATORS["cpi"].series,
                                     "Published year-over-year inflation", methodology=method, status=label))
    return rates, levels


def fetch_esankhyiki_cpi(http: HTTP, previous: list[Observation]) -> Feed:
    current, current_levels = cpi_points(http, "Current")
    back, back_levels = cpi_points(http, "Back")
    # MoSPI's CPI FAQ defines 2025 as the overlap and the pre-2025 series as linked to base 2024.
    comparable_levels = [replace(point, methodology="2024") for point in back_levels] + current_levels
    current_dates = {point.date for point in current_levels}
    rates = {p.date: p for p in yoy_from_levels(back_levels, 12)}
    for point in yoy_from_levels(comparable_levels, 12):
        if point.date in current_dates:
            if point.date[:4] == "2025":
                point = replace(point, method="YoY from the new index and MoSPI's official linked back-series base")
            rates[point.date] = point
    rates.update({p.date: p for p in back + current})
    if current:
        latest = max(current, key=lambda point: point.date)
        rates[latest.date] = replace(latest, status="Provisional")
    if not current or not back:
        raise SourceError("MoSPI CPI current or official linked back series is missing")
    return Feed([point for point in rates.values() if point.date >= HISTORY_START.isoformat()],
                "eSankhyiki CPI JSON, All India Combined General, published rates with linked-index fallback",
                ["MoSPI linked the pre-2025 index to 2024=100 using the 2025 overlap. The chart marks that boundary."])


def rbi_archive_page(http: HTTP, index: Document, year: int, month: int | None = None) -> Document:
    """Submit the public RBI year/month selector using the form served by the index."""
    forms = index.html().xpath('//form[@method="post" and .//input[@id="hdnYear"]]')
    if not forms:
        raise SourceError("RBI public archive selector is missing")
    form = forms[0]
    fields = {node.get("name"): node.get("value", "") for node in form.xpath('.//input[@type="hidden" and @name]')}
    if "hdnYear" not in fields:
        raise SourceError("RBI archive year field is missing")
    fields["hdnYear"] = str(year)
    if month is not None:
        fields["hdnMonth"] = str(month)
    buttons = form.xpath('.//input[@id="btn" and @name]')
    if buttons:
        fields[buttons[0].get("name")] = buttons[0].get("value", "")
    document = http.form(urljoin(index.url, form.get("action", "")), fields, referer=index.url)
    if document.html().xpath('//*[@id="hdnYear"]/@value') != [str(year)]:
        raise SourceError("RBI archive returned an unexpected year")
    return document


def date_from_rbi_text(value: str) -> date:
    match = re.search(r"([A-Za-z]+\.? \d{1,2},?\s*\d{4}|\d{1,2} [A-Za-z]+\.?,? \d{4})", normal(value))
    if not match:
        raise SourceError("Expected date in RBI period header")
    plain = " ".join(match[1].replace(".", "").replace(",", " ").split())
    return parse_date(plain, ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"))


PR_INDEX = RBI + "BS_PressReleaseDisplay.aspx"
CAB_TITLE = re.compile(r"balance of payments\s+(?:developments\s+)?(?:during|for|in)\s+"
                       r"(?:the\s+)?(?:first|second|third|fourth)\s+quarter", re.I)
CAB_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4}
RATIO = re.compile(r"([\d]+(?:\.\d+)?)\s*(?:per\s*cent|percent|%)\s*of\s*(?:the\s+)?GDP", re.I)


def quarterly_press_point(document: Document, title: str) -> Observation:
    match = re.search(r"\b(first|second|third|fourth)\s+quarter\b", title, re.I)
    if not match:
        raise SourceError("RBI release does not identify a fiscal quarter")
    fiscal = fiscal_year_start(title)
    day = fiscal_quarter(fiscal, CAB_WORDS[match[1].lower()])
    content = document.html()
    publication = publication_date(document)
    for element in content.xpath("//p | //li"):
        line = normal(text(element))
        account = re.search(r"(?:current account (?:balance(?:\s+recorded\s+a)?\s+)?|\bCAD\s*)"
                            r"(deficit|surplus)?\b", line, re.I)
        if not account:
            continue
        tail = line[account.end():account.end() + 200]
        ratio = RATIO.search(tail)
        if not ratio:
            continue
        direction = (account[1] or "").lower()
        if not direction:
            before = "CAD" if "CAD" in account[0] else tail[:ratio.start()]
            direction_match = re.search(r"\b(deficit|surplus|CAD)\b", before)
            if not direction_match:
                continue
            direction = direction_match[0].lower()
        value = float(ratio[1]) * (1 if direction == "surplus" else -1)
        status = "Preliminary" if re.search(r"preliminary data|preliminary estimates", normal(text(content)), re.I) else "Published"
        return observation(day, value, "% of GDP", document.url, INDICATORS["cab"].series,
                           "RBI published current account share of GDP with its signed balance",
                           publication=publication, status=status)
    raise SourceError("Published current account-to-GDP ratio could not be identified in the quarterly RBI release")


def fetch_cab(http: HTTP, previous: list[Observation]) -> Feed:
    index = http.get(PR_INDEX)
    points = {point.date: point for point in previous}
    errors = []
    last_year = today().year
    first_year = last_year - 1 if sum(p.date < f"{last_year - 2}-01-01" for p in previous) >= 20 else HISTORY_START.year
    current = 0
    for year in range(last_year, first_year - 1, -1):
        try:
            archive = rbi_archive_page(http, index, year, 0)
        except SourceError as exc:
            errors.append(f"{year} archive: {exc}")
            continue
        for title, url in dict.fromkeys(anchors(archive)):
            if not CAB_TITLE.search(title) or "prid=" not in url.lower():
                continue
            quarter = re.search(r"(first|second|third|fourth)\s+quarter", title, re.I)
            if not quarter:
                continue
            period = fiscal_quarter(fiscal_year_start(title), CAB_WORDS[quarter[1].lower()])
            key = period.isoformat()
            if period < HISTORY_START or (key in points and year < last_year - 1):
                continue
            try:
                point = quarterly_press_point(http.get(url), title)
                old = points.get(key)
                if old is None or point.publication >= old.publication:
                    points[key] = point
                current += int(year == last_year)
            except SourceError as exc:
                errors.append(f"{key}: {exc}")
    if not current and not any(point.date >= f"{last_year - 1}-12-31" for point in points.values()):
        raise SourceError("RBI did not return a recent quarterly current account release")
    if not current and errors:
        raise SourceError(errors[0])
    notes = [f"Some archived RBI releases could not be read ({len(errors)}). {errors[0]}"] if errors else []
    return Feed(list(points.values()), "RBI public press release archive. Signed published quarterly ratio, release vintage per point.", notes)


WEEKLY_TABLE = r"foreign exchange reserves\s*-\s*weekly"


def handbook_reserves(http: HTTP, index: Document) -> list[Observation]:
    for element in index.html().xpath("//a[@href]"):
        if not re.search(WEEKLY_TABLE, normal(text(element)), re.I):
            continue
        html_url = urljoin(index.url, element.get("href"))
        release = publication_date(index)
        row = element.xpath("ancestor::tr[1]")
        urls = [urljoin(index.url, link) for link in (row[0].xpath(".//a/@href") if row else [])
                if link.lower().endswith(".xlsx")]
        for url in [*urls, html_url]:
            try:
                points = parse_reserves_handbook(http.get(url), release)
                if points:
                    return points
            except (SourceError, ValueError, KeyError):
                continue
        break
    raise SourceError("RBI Handbook weekly totals / USD millions table could not be read")


def reserves_point(day: date, value: float, url: str, publication: str) -> Observation:
    return observation(day, value / 1000, "USD millions", url, INDICATORS["reserves"].series,
                       "Official total in USD millions divided by 1,000", original=value, publication=publication)


def parse_reserves_handbook(document: Document, release: str) -> list[Observation]:
    rows = source_rows(document)
    usd = r"(?:US\s*\$|USD)\s*(?:million|mn)"
    currency = re.compile(usd + r"|(?:₹|Rs\.?)\s*(?:crore|cr\.?)", re.I)
    total_offset = None
    expect_units = False
    points = []
    for row in rows:
        labels = [normal(cell) for cell in row]
        if "total" in [value.lower() for value in labels] and any(
                "foreign currency assets" in value.lower() for value in labels):
            expect_units = True
        units = [value for value in labels if currency.search(value)]
        if expect_units and len(units) >= 2 and any(re.search(usd, value, re.I) for value in units[-2:]):
            total_offset = next(i for i, value in enumerate(reversed(units[-2:]), 1) if re.search(usd, value, re.I))
            expect_units = False
            continue
        if total_offset is None or len(row) < 11:
            continue
        if isinstance(row[0], (date, datetime)):
            day = row[0].date() if isinstance(row[0], datetime) else row[0]
        elif re.fullmatch(r"\d{1,2}-[A-Za-z]{3}-\d{2,4}", labels[0]):
            day = parse_date(labels[0], ("%d-%b-%y", "%d-%b-%Y"))
        else:
            continue
        observations = [cell for cell in row[1:] if normal(cell)]
        if len(observations) != 10:
            continue
        value = numeric(observations[-total_offset])
        parts = [numeric(observations[index - total_offset]) or 0 for index in (2, 4, 6, 8)]
        # All four USD components have to reconcile to the source total after independent rounding.
        if value is not None and abs(sum(parts) - value) > 5:
            raise SourceError("RBI Handbook reserve components do not reconcile to the reported USD total")
        if value is not None and day >= HISTORY_START:
            points.append(reserves_point(day, value, document.url, release))
    return points


def wss_archives(document: Document) -> list[tuple[date, str, str]]:
    result = []
    release = None
    for row in document.html().xpath("//tr"):
        cells = row.xpath("./td | ./th")
        if len(cells) == 1 and re.fullmatch(r"\d{1,2}\s+[A-Za-z]{3}\s+\d{4}", text(cells[0])):
            release = parse_date(text(cells[0]), ("%d %b %Y",))
        if release is None or len(cells) < 2:
            continue
        links = cells[0].xpath('.//a[@href and contains(translate(@href,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"wssview.aspx")]')
        if links and text(links[0]).lower() == "foreign exchange reserves":
            archive = urljoin(document.url, links[0].get("href"))
            sheets = [urljoin(document.url, url) for url in row.xpath(".//a/@href") if url.lower().endswith(".xlsx")]
            result.append((release, archive, sheets[0] if sheets else ""))
    if not result:
        raise SourceError("RBI WSS index did not list foreign exchange reserves")
    return result


def parse_wss(document: Document, release: str) -> Observation:
    day, column = None, None
    for row in source_rows(document):
        labels = [normal(cell) for cell in row]
        for label in labels:
            if re.search(r"\bAs on\s+(?:[A-Za-z]+\.?\s+\d|\d{1,2}\s+[A-Za-z])", label, re.I):
                day = date_from_rbi_text(label)
                break
        if day is not None and column is None:
            for index, label in enumerate(labels):
                if re.search(r"(?:US\$|USD)\s*(?:mn|million)", label, re.I):
                    column = index if index >= 2 else 2
                    break
        if labels and day and column is not None and len(row) > column and re.search(
                r"^\s*(?:1\.?\s+)?total reserves\b", labels[0], re.I):
            value = numeric(row[column])
            if value is not None:
                return reserves_point(day, value, document.url, release)
    raise SourceError("RBI WSS total reserves / USD millions table or as-of date was missing")


def fetch_reserves(http: HTTP, previous: list[Observation]) -> Feed:
    points = {point.date: point for point in previous}
    notes = []
    index = http.get(HANDBOOK)
    editions = index.html().xpath('//*[@id="hdnYear"]/@value')
    if not editions:
        raise SourceError("RBI Handbook edition was missing")
    current_edition = int(editions[0])
    complete_history = len(previous) >= 480
    years = [current_edition] if complete_history else list(range(current_edition, HISTORY_START.year - 1, -2))
    for year in reversed(years):
        try:
            book = index if year == current_edition else rbi_archive_page(http, index, year)
            for point in handbook_reserves(http, book):
                points[point.date] = point
        except SourceError as exc:
            notes.append(f"RBI Handbook {year}: {exc}")
    archives = wss_archives(http.get(WSS))
    largest = max(points, default=HISTORY_START.isoformat())
    floor = date.fromisoformat(largest) - timedelta(days=4)
    recent = sorted((record for record in archives if record[0] >= floor), reverse=True)[:32]
    if archives and not recent:
        recent = [max(archives)]
    successes = 0
    for release, url, sheet in recent:
        try:
            try:
                sheet_doc = http.get(sheet) if sheet and release == recent[0][0] else None
                point = parse_wss(sheet_doc, release.isoformat()) if sheet_doc and sheet_doc.content.startswith(b"PK") else None
            except (SourceError, ValueError, KeyError):
                point = None
            if point is None:
                point = parse_wss(http.get(url), release.isoformat())
            points[point.date] = point
            successes += 1
        except SourceError as exc:
            notes.append(f"WSS {release.isoformat()}: {exc}")
    if not successes:
        raise SourceError(notes[-1] if notes else "No recent RBI weekly reserves table was retrievable")
    return Feed(list(points.values()), "RBI Handbook weekly workbooks and WSS downloads. USD millions converted to USD billions.", notes)


OIL_MONTHS = tuple(calendar.month_name[month] for month in (4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3))
PPAC_ARCHIVE_WORKBOOK = (PPAC + "download.php?file=reports/"
                         "1781174974_Crude_PP_1_a_InternationalPrice(C)_01.04.2026.xlsx")
MOPNG_OIL = ("https://www.mopng.gov.in/files/TableManagements/"
             "2026-02-25-141451-b06fw-IPNG_Statistics-Report_2024-25.pdf")


def ppac_fiscal_points(year: int, prices: list[Any], as_of: date, published: str, url: str) -> list[Observation]:
    if len(prices) != 12:
        raise SourceError("PPAC monthly table must have exactly April through March")
    points = []
    for label, raw in zip(OIL_MONTHS, prices, strict=True):
        month = list(calendar.month_name).index(label)
        period = month_end(year + (month < 4), month)
        value = numeric(raw)
        if value is None:
            continue
        incomplete = (period.year, period.month) == (as_of.year, as_of.month) and period > as_of
        if period > as_of and not incomplete:
            raise SourceError("PPAC assigned an observation to a future month")
        if period >= HISTORY_START:
            points.append(observation(
                as_of if incomplete else period, value, "USD/barrel", url, INDICATORS["oil"].series,
                "Reported monthly average of daily Indian Basket FOB prices",
                publication=published, status="Month to date" if incomplete else "Completed month",
                reference_period=period.strftime("%Y-%m"),
            ))
    return points


def ppac_public_report(http: HTTP, document: Document) -> tuple[str, str, dict, list[dict]]:
    page = document.html()
    years = page.xpath('//*[@id="financialYear"]/option[@selected]/@value')
    units = page.xpath('//*[@id="getReportBy"]/option[contains(.,"$/bbl")]/@value')
    identifiers = page.xpath('//*[@id="page_id"]/@value')
    body = document.content.decode(errors="replace")
    endpoint = re.search(r"""['"]([^'"]+/getInternationalPricesCrudeOil)['"]""", body)
    if not (years and units and identifiers and endpoint):
        raise SourceError("The public PPAC monthly USD-per-barrel report selector changed")
    form_url = endpoint[1]
    if urlsplit(form_url).hostname != urlsplit(PPAC).hostname:
        raise SourceError("PPAC report selector redirected to an unexpected host")
    report = http.form(form_url, {"financialYear": years[0], "reportBy": units[0], "pageId": identifiers[0]},
                       referer=document.url).json()
    data = report.get("result")
    if isinstance(data, dict):
        data = list(data.values())
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise SourceError("The public PPAC report selector did not return a monthly table")
    year = fiscal_year_start(years[0])
    row = next((r for r in data if normal(r.get("title")) == f"{year}-{(year + 1) % 100:02}"), None)
    url = row.get("file_name", "") if row else ""
    if not url.startswith(PPAC + "download.php?file=reports/") or not url.lower().endswith(".xlsx"):
        raise SourceError("The public PPAC Excel download was not advertised")
    published = parse_date(str(row["modified_date"]), ("%d-%m-%Y",)).isoformat()
    return url, published, row, data


def parse_ppac_workbook(document: Document, publication: str) -> list[Observation]:
    rows = workbook_rows(document, "CRUDE PRICE (CURRENT)")
    first_rows = " ".join(normal(cell) for row in rows[:8] for cell in row)
    if "Crude Oil FOB Price (Indian Basket)" not in first_rows or not re.search(r"\$\s*/\s*bbl", first_rows, re.I):
        raise SourceError("PPAC workbook does not identify the Indian Basket in USD per barrel")
    report_text = " ".join(normal(cell) for row in rows for cell in row)
    match = re.search(r"as on\s+(\d{1,2}[.-]\d{1,2}[.-]\d{4})\s+is\s*\$", report_text, re.I)
    if not match:
        raise SourceError("PPAC workbook does not identify the latest pricing date")
    as_of = parse_date(match[1], ("%d.%m.%Y", "%d-%m-%Y"))
    if stamp := re.search(r"Table Posted:\s*\((\d{1,2}\.\d{1,2}\.\d{4})\)", report_text, re.I):
        publication = parse_date(stamp[1], ("%d.%m.%Y",)).isoformat()
    for i, row in enumerate(rows):
        labels = [x.strftime("%B") if isinstance(x, (date, datetime)) else normal(x).title() for x in row]
        if all(month in labels for month in OIL_MONTHS):
            for data in rows[i + 1:i + 5]:
                if normal(data[0]) and re.fullmatch(r"20\d\d-\d{2,4}", normal(data[0])):
                    return ppac_fiscal_points(fiscal_year_start(data[0]),
                                              [data[labels.index(month)] for month in OIL_MONTHS],
                                              as_of, publication, document.url)
    raise SourceError("The PPAC workbook April–March fiscal-year row was missing")


def parse_mopng_oil(document: Document) -> list[Observation]:
    content = pdf_pages(document, r"Month-wise\s*&\s*Year-wise Average International Crude Oil Prices\s*\(Indian Basket\)")
    points = []
    for page in content:
        lines = page.splitlines()
        heading = next((i for i, line in enumerate(lines) if "Year/Month" in line), None)
        if heading is None:
            continue
        years = [fiscal_year_start(label) for label in re.findall(r"\b20\d{2}[-–]\d{2}\b", lines[heading].split("%", 1)[0])]
        for line in lines[heading + 1:]:
            data = normal(line).split()
            month_label = next((label for label in OIL_MONTHS if data and data[0].lower() == label.lower()), "")
            if not month_label:
                continue
            month = list(calendar.month_name).index(month_label)
            if len(data) < 1 + len(years):
                raise SourceError("MoPNG crude basket table column count changed")
            for raw, year in zip(data[1:], years):
                period = month_end(year + (month < 4), month)
                value = numeric(raw)
                if value is not None and value <= 0:
                    raise SourceError("MoPNG price column includes a non-price value")
                if period >= HISTORY_START and value is not None:
                    points.append(observation(period, value, "USD/barrel", document.url, INDICATORS["oil"].series,
                                              "PPAC monthly basket averages published in MoPNG petroleum statistics",
                                              status="Completed month", reference_period=period.strftime("%Y-%m")))
    if not points:
        raise SourceError("MoPNG April–March oil table could not be read")
    return points


def fetch_oil(http: HTTP, previous: list[Observation]) -> Feed:
    points = {p.reference_period or p.date[:7]: p for p in previous if p.status not in PARTIAL}
    notes = []
    if not any(p.date < "2025-01-01" for p in previous) or any(p.value <= 0 for p in points.values()):
        try:
            archive = http.get(MOPNG_OIL, limit=58_000_000)
            for point in parse_mopng_oil(archive):
                points[point.reference_period] = point
        except (SourceError, ValueError, OSError) as exc:
            notes.append(f"MoPNG historical table could not be read. {safe_error(exc)}")
    if "2026-03" not in points:
        try:
            for point in parse_ppac_workbook(http.get(PPAC_ARCHIVE_WORKBOOK), "2026-06-11"):
                points[point.reference_period] = point
        except (SourceError, ValueError) as exc:
            notes.append(f"Archived PPAC workbook could not be read. {safe_error(exc)}")
    url, release, row, public_rows = ppac_public_report(http, http.get(PPAC_PRICE))
    try:
        current = parse_ppac_workbook(http.get(url), release)
    except (SourceError, ValueError, OSError):
        notes.append("The PPAC workbook was unavailable. The same official public table supplied current prices.")
        footnotes = " ".join(normal(item.get("title")) for item in public_rows)
        cutoff = re.search(r"as on\s+(\d{1,2}\.\d{1,2}\.\d{4})\s+is\s*\$", footnotes, re.I)
        if not cutoff:
            raise SourceError("PPAC public price table did not report its pricing cutoff")
        current = ppac_fiscal_points(fiscal_year_start(row["title"]),
                                     [row.get(month.lower()) for month in OIL_MONTHS],
                                     parse_date(cutoff[1], ("%d.%m.%Y",)), release, PPAC_PRICE)
    for point in current:
        points[point.reference_period] = point
    return Feed(list(points.values()), "PPAC public monthly Excel downloads and MoPNG's archived PPAC history.", notes)


# Equivalent official publications provide a fallback for hosts that cannot reach the MoSPI API.

PIB_RELEASES = "https://www.pib.gov.in/AllRelease.aspx?lang=1&reg=1"


def recent_pib_releases(http: HTTP, label: str, reference: str) -> list[str]:
    try:
        links = documents_matching(http.get(PIB_RELEASES), label)
    except SourceError:
        links = []
    return list(dict.fromkeys([reference, *links[:5]]))


def gdp_handbook_levels(document: Document, base: str) -> list[Observation]:
    heading = normal(text(document.html()))
    if not re.search(r"Gross Domestic Product.*?At Constant Prices", heading, re.I) or base not in heading:
        raise SourceError("RBI constant-price GDP table or base is unrecognized")
    unit = "INR crore" if "Crore" in heading else "INR billion" if "Billion" in heading else ""
    if not unit:
        raise SourceError("RBI constant-price GDP table unit is missing")
    data = {}
    periods = []
    for row in source_rows(document):
        if not row:
            continue
        if "Item / Year" in row[0]:
            counts = {}
            periods = []
            for label in row[1:]:
                if re.fullmatch(r"\d{4}[-–]\d{2}", label):
                    year = fiscal_year_start(label)
                    counts[year] = counts.get(year, 0) + 1
                    periods.append(fiscal_quarter(year, counts[year]))
        elif len(row) == 1 + len(periods) and re.fullmatch(
            r"(?:9\.\s*)?(?:Gross Domestic Product|GDP at market prices)", row[0], re.I
        ):
            for period, cell in zip(periods, row[1:], strict=True):
                value = numeric(cell)
                if value is not None:
                    data[period] = value
    publication = publication_date(document)
    levels = [observation(period, value, unit, document.url, "MoSPI GDP via RBI Handbook",
                          "Official real quarterly GDP level", methodology=base, publication=publication)
              for period, value in data.items()]
    return yoy_from_levels(levels, 12)


def gdp_press_release(document: Document) -> Observation:
    release = document.html().xpath('//*[@id="pibReleaseBody"]')
    body = normal(text(release[0])) if release else ""
    identity = re.search(r"Quarterly Estimates of Gross Domestic Product.*?\(Q([1-4]),[^)]*\).*?"
                         r"Financial Year\s*\(FY\)\s*(20\d{2}-\d{2})", body, re.I)
    base = re.search(r"\bConstant\s*\((20\d{2}-\d{2})\)", body, re.I)
    if not identity or not base:
        raise SourceError("MoSPI PIB release does not identify a quarterly real GDP vintage")
    value = matched_number(r"Real GDP or GDP at Constant Prices.{0,320}?growth rate of\s*([+-]?[\d.]+)\s*%", body)
    day = fiscal_quarter(fiscal_year_start(identity[2]), int(identity[1]))
    return observation(day, value, "% YoY", document.url, "MoSPI quarterly GDP release",
                       "Published year-over-year real GDP growth", methodology=base[1],
                       publication=publication_date(document), status="Subject to revision")


def fetch_gdp(http: HTTP, previous: list[Observation]) -> Feed:
    try:
        return fetch_nas_gdp(http, previous)
    except (SourceError, ValueError, TypeError, KeyError) as exc:
        notes = [f"eSankhyiki GDP was unavailable. {safe_error(exc)}"]
    points = {}
    for identity, base in (("18626", "2011-12"), ("21966", "2011-12"),
                           ("23331", "2011-12"), ("23983", "2022-23")):
        try:
            for point in gdp_handbook_levels(http.get(RBI + f"PublicationsView.aspx?id={identity}"), base):
                points[point.date] = point
        except (SourceError, ValueError):
            notes.append(f"RBI Handbook GDP table {identity} was unavailable.")
    for url in recent_pib_releases(http, r"quarterly estimates of gross domestic product", GDP_RELEASE):
        try:
            point = gdp_press_release(http.get(url))
            points[point.date] = point
        except (SourceError, ValueError):
            continue
    return Feed([p for p in points.values() if p.date >= HISTORY_START.isoformat()],
                "Official fallback: RBI Handbook GDP levels and MoSPI quarterly PIB releases", notes)


def cpi_handbook_rates(document: Document) -> list[Observation]:
    active, base = False, ""
    output = []
    for row in source_rows(document):
        if not row:
            continue
        title = row[0]
        if "CPI Combined: All India General Index" in title:
            active, base = True, ""
        elif active and re.match(r"^CPI(?:\s|[-:])", title):
            break
        if not active:
            continue
        if base_match := re.search(r"Base\s*:\s*(2012|2024)\s*=\s*100", " ".join(row), re.I):
            base = base_match[1]
        if base and len(row) == 13 and re.fullmatch(r"\d{4}[-–]\d{2}", title):
            year = fiscal_year_start(title)
            for month_name, raw in zip(OIL_MONTHS, row[1:], strict=True):
                month = list(calendar.month_name).index(month_name)
                value = numeric(raw)
                if value is not None:
                    output.append(observation(month_end(year + (month < 4), month), value, "% YoY", document.url,
                                              "All India Combined General CPI", "Published rate via RBI Handbook",
                                              methodology=base, status="Rounded as published"))
    return output


def cpi_press_rates(document: Document) -> list[Observation]:
    output = []
    for rows in tables(document.html()):
        if not rows or rows[0][:3] != ["Month", "Index", "Inflation (%)"]:
            continue
        if len(rows) < 5 or rows[1][:6] != ["Rural", "Urban", "Combined", "Rural", "Urban", "Combined"]:
            continue
        for row in rows:
            if len(row) == 7 and re.fullmatch(r"[A-Za-z]{3}-\d{2}", row[0]):
                day = parse_date(row[0], ("%b-%y",))
                value = numeric(row[6])
                if value is not None:
                    output.append(observation(month_end(day.year, day.month), value, "% YoY", document.url,
                                              "All India Combined General CPI", "Published MoSPI rate",
                                              methodology="2024", publication=publication_date(document)))
        if output:
            output[-1] = replace(output[-1], status="Provisional")
            return output
    raise SourceError("MoSPI monthly release has no Combined General inflation time series")


def fetch_cpi(http: HTTP, previous: list[Observation]) -> Feed:
    try:
        return fetch_esankhyiki_cpi(http, previous)
    except (SourceError, ValueError, TypeError, KeyError) as exc:
        notes = [f"eSankhyiki CPI was unavailable. {safe_error(exc)}"]
    points = {}
    for identity in ("22712", "23416", "24068"):
        try:
            for point in cpi_handbook_rates(http.get(RBI + f"PublicationsView.aspx?id={identity}")):
                points[point.date] = point
        except (SourceError, ValueError):
            notes.append(f"RBI Handbook CPI table {identity} was unavailable.")
    for url in recent_pib_releases(http, r"press release.*consumer price index", CPI_RELEASE):
        try:
            for point in cpi_press_rates(http.get(url)):
                prior = points.get(point.date)
                if prior is None or point.publication >= prior.publication:
                    points[point.date] = point
        except (SourceError, ValueError):
            continue
    return Feed([p for p in points.values() if p.date >= HISTORY_START.isoformat()],
                "Official fallback: MoSPI monthly PIB releases and RBI Handbook inflation tables", notes)


ADAPTERS = {
    "gdp": fetch_gdp, "cpi": fetch_cpi, "repo": fetch_repo, "fiscal": fetch_fiscal,
    "oil": fetch_oil, "cab": fetch_cab, "fx": fetch_fx, "reserves": fetch_reserves,
}


# Cache storage and refresh orchestration

def empty_state() -> dict:
    return {"schema": SCHEMA, "sources": {}, "events": [], "last_complete": "",
            "last_attempt": "", "verification": [], "revisions": []}



def import_legacy_cache(directory: Path) -> dict:
    """Read completed source snapshots written by the preceding dashboard format."""
    state = empty_state()
    for key in INDICATORS:
        filename = "ca.json" if key == "cab" else f"{key}.json"
        try:
            prior = json.loads((directory / filename).read_text(encoding="utf-8"))
            if not prior["rows"] or not prior["last_success"]:
                continue
            points = []
            for row in prior["rows"]:
                day = date.fromisoformat(row["date"])
                status = {"Revised Estimate": "Revised estimate", "Budget Estimate": "Budget estimate"}.get(
                    row.get("status"), row.get("status", "Published"))
                points.append(observation(day, float(row["value"]), row["original_units"], row["source_url"],
                                          row["series_id"], row["transformation"], original=float(row["original_value"]),
                                          methodology=row.get("methodology") or "", publication=row.get("release_date") or "",
                                          status=status, retrieved_at=row.get("retrieved_utc") or prior["last_success"]))
            points, notes = validate_feed(key, Feed(points, "Previous dashboard cache"), [], prior["last_success"])
            state["sources"][key] = {
                "observations": [asdict(point) for point in points], "last_success": prior["last_success"],
                "last_attempt": prior.get("last_attempt", ""), "method": "Previous dashboard cache",
                "warnings": notes, "error": "Waiting for a fresh source check after the dashboard upgrade.",
                "outcome": "Cached data", "legacy": True,
            }
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return state


def read_state(raw: bytes) -> dict:
    value = json.loads(raw)
    if (not isinstance(value, dict) or value.get("schema") != SCHEMA
            or not isinstance(value.get("sources"), dict) or not isinstance(value.get("events"), list)):
        raise SourceError("Cache schema is invalid")
    return value


class Store:
    """Atomic local snapshots, with an opt-in S3 snapshot and distributed refresh lease."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.legacy_directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "state.json"
        self.lock = FileLock(str(directory / "refresh.lock"))
        self.bucket = setting("INDIA_MACRO_S3_BUCKET")
        self.key = setting("INDIA_MACRO_S3_KEY", "india-macro/state.json")

    def read_local(self) -> dict:
        try:
            return read_state(self.path.read_bytes())
        except FileNotFoundError:
            return import_legacy_cache(self.legacy_directory)
        except (OSError, ValueError, TypeError):
            return empty_state()

    def write_local(self, state: dict) -> None:
        with tempfile.NamedTemporaryFile(dir=self.directory, mode="w", encoding="utf-8", delete=False) as temp:
            path = Path(temp.name)
            try:
                json.dump(state, temp, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                temp.flush()
                os.fsync(temp.fileno())
                temp.close()
                os.replace(path, self.path)
            finally:
                path.unlink(missing_ok=True)

    def s3(self) -> Any:
        import boto3
        from botocore.config import Config

        credentials = {name.lower(): value for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
                                                        "AWS_SESSION_TOKEN")
                       if (value := setting(name))}
        return boto3.client("s3", region_name=setting("AWS_REGION"),
                            config=Config(connect_timeout=4, read_timeout=9, retries={"max_attempts": 1}),
                            **credentials)

    def read(self) -> tuple[dict, str | None]:
        if not self.bucket:
            return self.read_local(), None
        from botocore.exceptions import ClientError

        try:
            item = self.s3().get_object(Bucket=self.bucket, Key=self.key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "404", "NotFound"}:
                return self.read_local(), None
            raise
        with item["Body"] as body:
            raw = body.read(28_000_001)
        if len(raw) > 28_000_000:
            raise SourceError("Shared cache exceeds the configured maximum read size")
        return read_state(raw), item["ETag"]

    def write(self, state: dict, etag: str | None) -> str | None:
        if not self.bucket:
            self.write_local(state)
            return None
        conditions = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
        item = self.s3().put_object(
            Bucket=self.bucket, Key=self.key, ContentType="application/json", **conditions,
            Body=json.dumps(state, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(),
        )
        self.write_local(state)
        return item["ETag"]


def make_store() -> Store:
    directory = setting("INDIA_MACRO_CACHE_DIR") or setting("INDIA_MACRO_CACHE")
    if directory:
        return Store(Path(directory).expanduser())
    digest = hashlib.sha256(str(ROOT_DIR).encode()).hexdigest()[:12]
    store = Store(Path(tempfile.gettempdir()) / f"india-macro-{digest}")
    store.legacy_directory = Path.home() / ".india-macro"
    return store


def prior_points(source: dict) -> list[Observation]:
    try:
        return [Observation(**row) for row in source.get("observations", [])]
    except (TypeError, KeyError):
        return []


def validate_feed(indicator: str, feed: Feed, previous: list[Observation],
                  retrieved_at: str) -> tuple[list[Observation], list[str]]:
    spec = INDICATORS[indicator]
    points = sorted(feed.points, key=lambda point: point.date)
    if len(points) < spec.minimum:
        raise SourceError(f"Expected at least {spec.minimum} usable observations, received {len(points)}")
    seen = set()
    warnings = list(feed.notes)
    unusual = 0
    for point in points:
        day = date.fromisoformat(point.date)
        if point.date in seen:
            raise SourceError(f"The source reported duplicate observations for {point.date}")
        seen.add(point.date)
        if not date(1900, 1, 1) <= day <= today() + timedelta(days=740):
            raise SourceError(f"Observation date is outside the supported range: {point.date}")
        if day > today() and point.status not in ESTIMATES:
            raise SourceError(f"Future date without estimate status: {point.date}")
        if point.publication and date.fromisoformat(point.publication) > today():
            raise SourceError(f"Publication date lies in the future: {point.publication}")
        if not math.isfinite(point.value) or not math.isfinite(point.original_value):
            raise SourceError(f"Non-finite observation for {point.date}")
        if urlsplit(point.source_url).scheme != "https" or not point.original_units:
            raise SourceError("Observation provenance or numeric units are missing")
        if not spec.limits[0] < point.value < spec.limits[1]:
            unusual += 1
        if indicator in {"gdp", "cab"} and (day.month not in {3, 6, 9, 12} or day != month_end(day.year, day.month)):
            raise SourceError("Quarterly observation has an invalid period boundary")
        if indicator == "fiscal" and (day.month, day.day) != (3, 31):
            raise SourceError("Fiscal observation has an invalid period boundary")
    if unusual:
        warnings.append(f"{unusual} published observations fall outside the review range and are retained.")
    if previous:
        previous_dates = {point.date for point in previous}
        missing = previous_dates - seen
        if (points[-1].date < max(previous_dates)
                or len(missing) > max(1, math.ceil(len(previous_dates) * .02))):
            raise SourceError(f"Latest series regressed or {len(missing)} dates disappeared from the prior coverage")
        old_methods = {point.methodology for point in previous if point.methodology}
        new_methods = {point.methodology for point in points if point.methodology}
        if new_methods - old_methods:
            warnings.append("A new methodology was reported. Inspect source and revision details.")
    return [replace(point, retrieved_at=point.retrieved_at or retrieved_at) for point in points], warnings


def economic_signature(point: Observation) -> tuple:
    return (point.value, point.original_value, point.original_units, point.methodology, point.status)


def revision_changes(indicator: str, points: list[Observation], old: list[Observation],
                     stamp: str) -> list[dict]:
    old_by_date = {point.date: point for point in old}
    return [
        {"indicator": indicator, "date": point.date, "prior_value": previous.value,
         "new_value": point.value, "prior_status": previous.status, "new_status": point.status,
         "prior_methodology": previous.methodology, "methodology": point.methodology,
         "prior_publication": previous.publication, "publication": point.publication,
         "source_url": point.source_url, "recorded_at": stamp}
        for point in points if (previous := old_by_date.get(point.date))
        and economic_signature(previous) != economic_signature(point)
    ]


def safe_error(exc: Exception) -> str:
    if isinstance(exc, SourceError):
        return str(exc)[:330]
    return f"{type(exc).__name__} while reading or validating the source"


def retrieve_one(indicator: str, adapter: Callable, old: dict) -> tuple[dict, dict, list[dict]]:
    previous = prior_points(old)
    started = now().isoformat()
    state = {**old, "last_attempt": started}
    revisions = []
    result = {"indicator": indicator, "previous_success": old.get("last_success", ""),
              "previous_observation": max((point.date for point in previous), default="")}
    try:
        comparable_prior = [] if old.get("legacy") else previous
        with HTTP() as http:
            feed = adapter(http, comparable_prior)
        stamp = now().isoformat()
        points, warnings = validate_feed(indicator, feed, comparable_prior, stamp)
        revisions = revision_changes(indicator, points, previous, stamp)
        changed = {point.date for point in previous} != {point.date for point in points} or bool(revisions)
        outcome = "Revised" if revisions else "Updated" if changed else "Unchanged"
        state.pop("legacy", None)
        state.update(observations=[asdict(point) for point in points], last_success=stamp,
                     method=feed.method, warnings=warnings, error="", outcome=outcome)
        result.update(ok=True, outcome=outcome, error="", retrieved_count=len(points))
    except Exception as exc:
        state["error"] = safe_error(exc)
        points = previous
        result.update(ok=False, outcome="Cached data" if previous else "Data unavailable",
                      error=state["error"], retrieved_count=0)
    result.update(last_success=state.get("last_success", ""),
                  latest_observation=max((point.date for point in points), default=""),
                  visible_count=len(points), revision_count=len(revisions))
    return state, result, revisions


def elapsed_seconds(stamp: str) -> float:
    return (now() - datetime.fromisoformat(stamp)).total_seconds() if stamp else math.inf


def refresh(store: Store, trigger: str, interval: int, *, force: bool = False,
            adapters: dict | None = None, verify: bool = False) -> tuple[dict, dict | None]:
    """Persist one refresh event across independent sources and return the committed state."""
    selected = ADAPTERS if adapters is None else adapters
    with store.lock.acquire(timeout=0):
        state, etag = store.read()
        age = elapsed_seconds(state.get("last_attempt", ""))
        if age < (MIN_DEMO_INTERVAL if force else interval):
            return state, None
        lease = state.get("lease")
        if lease and elapsed_seconds(lease["started_at"]) < 900:
            return state, None
        started = now()
        refresh_id = str(uuid.uuid4())
        if store.bucket:
            state["lease"] = {"id": refresh_id, "started_at": started.isoformat()}
            etag = store.write(state, etag)

        previous_complete = state.get("last_complete", "")
        with ThreadPoolExecutor(max_workers=min(4, len(selected))) as pool:
            jobs = {key: pool.submit(retrieve_one, key, adapter, state["sources"].get(key, {}))
                    for key, adapter in selected.items()}
            details = []
            for key, job in jobs.items():
                source, detail, revisions = job.result()
                state["sources"][key] = source
                details.append(detail)
                state["revisions"] = (state.get("revisions", []) + revisions)[-250:]

        if verify:
            state["verification"] = verify_observations(state)
        elif state.get("verification"):
            state["verification"] = compare_references(state, state["verification"])
        completed = now()
        success = [detail["indicator"] for detail in details if detail["ok"]]
        failure = [detail["indicator"] for detail in details if not detail["ok"]]
        complete = set(success) == set(INDICATORS) and not failure
        if complete:
            state["last_complete"] = completed.isoformat()
        state.pop("lease", None)
        event = {"refresh_id": refresh_id, "trigger": trigger, "started_at": started.isoformat(),
                 "completed_at": completed.isoformat(), "duration_seconds": round((completed - started).total_seconds(), 3),
                 "attempted": list(selected), "succeeded": success, "failed": failure,
                 "previous_complete": previous_complete, "last_complete": state.get("last_complete", ""),
                 "status": "Complete" if complete else "Partial" if success else "Failed", "sources": details}
        state.update(last_attempt=completed.isoformat(), events=(state["events"] + [event])[-80:])
        store.write(state, etag)
        return state, event


def observation_rows(key: str, points: Iterable[Observation], display: str | None = None) -> list[dict]:
    spec = INDICATORS[key]
    return [{"indicator": key, "indicator_name": spec.title, "units": spec.units,
             "native_frequency": spec.frequency, "display_frequency": display or spec.display,
             "source_agency": spec.agency, **asdict(point)} for point in points]


def csv_text(rows: list[dict]) -> str:
    return pd.DataFrame(rows).to_csv(index=False, lineterminator="\n")


def refresh_log_rows(events: list[dict]) -> list[dict]:
    rows = []
    for event in reversed(events):
        event_fields = {key: (" / ".join(value) if isinstance(value, list) else value)
                        for key, value in event.items() if key != "sources"}
        rows.extend({**event_fields, **source, "refresh_status": event["status"]} for source in event["sources"])
    return rows


# Independent source comparisons

PPAC_NOV_SNAPSHOT = (PPAC + "download.php?file=rep_studies/"
                     "1795591196_1795087072_Final_Snapshot_of_Indias_Oil_Gas_data_Oct_2026_V2_A5%20%281%29.pdf")
BUDGET_GLANCE = UNION_BUDGET + "doc/Budget_at_Glance/bag1.pdf"
CPI_GAZETTES = (
    (date(2016, 8, 5), date(2021, 4, 1), "https://dea.gov.in/files/circular_document/Inflation_target_Notification_dt_05082016.pdf"),
    (date(2021, 4, 1), date(2026, 4, 1), "https://www.rbi.org.in/scripts/FS_Overview.aspx?fn=2752"),
    (date(2026, 4, 1), date(2031, 4, 1), "https://egazette.gov.in/WriteReadData/2026/271285.pdf"),
)


@dataclass(frozen=True)
class Reference:
    period: str
    url: str
    tolerance: float
    transformation: str
    vintage: str
    parse: Callable[[Document], float]


def matched_number(pattern: str, content: str) -> float:
    found = re.search(pattern, content, re.I)
    if not found or (value := numeric(found[1])) is None:
        raise SourceError("The independent reference observation was not found")
    return value


def verify_gdp_release(document: Document) -> float:
    body = " ".join(text(item) for item in document.html().xpath('//*[@id="pibReleaseBody"]'))
    return matched_number(r"Real GDP or GDP at Constant Prices in Q\s*1 of FY 2026-27"
                          r".{0,360}?growth rate of\s*([\d.]+)\s*%", normal(body))


def verify_cpi_release(document: Document) -> float:
    for rows in tables(document.html()):
        if not any("October, 2026 (Provisional)" in row for row in rows[:2]):
            continue
        for row in rows:
            if "Inflation (%)" in row and "CPI (General)" in row:
                values = [numeric(cell) for cell in row[row.index("CPI (General)") + 1:] if cell]
                if len(values) == 6 and values[-1] is not None:
                    return values[-1]
    raise SourceError("The provisional October 2026 All-India Combined CPI column was missing")


def verify_repo_release(document: Document) -> float:
    body = normal(text(document.html()))
    return matched_number(r"policy repo rate.{0,210}?from\s+[\d.]+\s+per cent to\s+([\d.]+)\s+per cent"
                          r".{0,45}?immediate effect", body)


def pdf_reference_text(document: Document) -> Iterable[str]:
    if not document.content.startswith(b"%PDF"):
        raise SourceError("Official reference did not return a PDF")
    with pypdfium2.PdfDocument(document.content) as pdf:
        for page in pdf:
            try:
                fragment = page.get_textpage()
                try:
                    yield normal(fragment.get_text_bounded())
                finally:
                    fragment.close()
            finally:
                page.close()


def verify_budget(document: Document) -> float:
    for page in pdf_reference_text(document):
        if re.search(r"17\.\s*Fiscal Deficit", page, re.I) and "Actuals" in page:
            return matched_number(r"17\.\s*Fiscal Deficit.{0,450}?\((\d+\.\d+)\)", page)
    raise SourceError("Budget at a Glance actual gross fiscal deficit ratio was missing")


def verify_oil_snapshot(document: Document) -> float:
    for page in pdf_reference_text(document):
        if re.search(r"average Indian Basket crude oil price", page, re.I):
            return matched_number(r"average Indian Basket crude oil price was USD\s+([\d.]+)\s*/bbl"
                                  r"\s+during October 2026", page)
    raise SourceError("October completed-month PPAC snapshot price was missing")


def verify_cab_release(document: Document) -> float:
    body = normal(text(document.html()))
    return -matched_number(r"current account deficit stood at\s+([\d.]+)\s+per cent of GDP\s+in Q1:?\s*2026-27", body)


def verify_h10(document: Document) -> float:
    if "INDIA" not in normal(text(document.html())).upper() or "RUPEES" not in normal(text(document.html())).upper():
        raise SourceError("Federal Reserve H.10 release identity was missing")
    for rows in tables(document.html()):
        for row in rows:
            if len(row) == 2 and row[0].upper() == "20-NOV-26":
                value = numeric(row[1])
                if value is not None:
                    return value
    raise SourceError("H.10 November 20, 2026, exchange rate was missing")


REFERENCES = {
    "gdp": Reference("2026-06-30", GDP_RELEASE, .05, "MoSPI headline real YoY growth, one decimal", "2026-08-31", verify_gdp_release),
    "cpi": Reference("2026-10-31", CPI_RELEASE, .005, "Combined general CPI YoY from the October (provisional) column", "2026-11-12", verify_cpi_release),
    "repo": Reference("2026-10-07", REPO_RELEASE, .005, "RBI rate effective on announcement date", "2026-10-07", verify_repo_release),
    "fiscal": Reference("2025-03-31", BUDGET_GLANCE, .05, "Union Budget Actuals rounded to one decimal. RBI uses a two-decimal GDP share.",
                        "Union Budget 2026–27, FY 2024–25 Actuals", verify_budget),
    "oil": Reference("2026-10-31", PPAC_NOV_SNAPSHOT, .005, "Published completed-month average, USD per barrel",
                     "PPAC November 2026 Oil & Gas Snapshot", verify_oil_snapshot),
    "cab": Reference("2026-06-30", CAB_POLICY, .05, "RBI published deficit with a negative sign, one decimal",
                     "October 2026 RBI monetary policy publication", verify_cab_release),
    "fx": Reference("2026-11-20", H10, .00005, "Dated H.10 quote, rupees per U.S. dollar", "H.10 historical table", verify_h10),
    "reserves": Reference("2026-11-20", RESERVES_RELEASE, .0005, "WSS USD millions / 1,000", "2026-11-27",
                          lambda document: parse_wss(document, "2026-11-27").value),
}


def compare_references(state: dict, references: list[dict]) -> list[dict]:
    result = []
    for row in references:
        points = state["sources"].get(row["indicator"], {}).get("observations", [])
        application = next((p for p in points if p["date"] == row["reference_period"]), None)
        official = row.get("official_value")
        delta = application["value"] - official if application and official is not None else None
        verdict = "Not verified"
        if delta is not None:
            verdict = "Pass" if abs(delta) <= row["tolerance"] + 1e-10 else "Fail"
        result.append({**row, "application_value": application["value"] if application else None,
                       "application_publication": application["publication"] if application else "",
                       "application_source_url": application["source_url"] if application else "",
                       "difference": round(delta, 8) if delta is not None else None,
                       "result": verdict, "compared_at": now().isoformat()})
    return result


def verify_observations(state: dict) -> list[dict]:
    def check(item: tuple[str, Reference]) -> dict:
        indicator, reference = item
        row = {"indicator": indicator, "reference_period": reference.period,
               "official_value": None, "units": INDICATORS[indicator].units,
               "transformation": reference.transformation, "reference_vintage": reference.vintage,
               "source_url": reference.url, "tolerance": reference.tolerance,
               "checked_at": now().isoformat(), "error": ""}
        try:
            with HTTP() as http:
                row["official_value"] = reference.parse(http.get(reference.url))
        except Exception as exc:
            row["error"] = safe_error(exc)
        return row

    with ThreadPoolExecutor(max_workers=4) as pool:
        refs = list(pool.map(check, REFERENCES.items()))
    return compare_references(state, refs)


# Display windows, freshness, and chart generation

def latest_point(key: str, points: list[Observation]) -> Observation | None:
    usable = [point for point in points if point.status not in ESTIMATES and date.fromisoformat(point.date) <= today()]
    return max(usable, key=lambda point: point.date, default=None)


def next_release(key: str, point: Observation) -> date:
    day = date.fromisoformat(point.date)
    if key in {"cpi", "oil"}:
        year, month = divmod(day.year * 12 + day.month, 12)
        day = month_end(year, month + 1)
    elif key in {"gdp", "cab"}:
        year, month = divmod(day.year * 12 + day.month + 2, 12)
        day = month_end(year, month + 1)
    return day + timedelta(days=INDICATORS[key].lag)


def freshness(key: str, source: dict, point: Observation | None, checks: list[dict]) -> str:
    if point is None:
        return "Data unavailable"
    if source.get("error"):
        return "Cached data"
    if (today() > next_release(key, point)
            or any(row["indicator"] == key and row["result"] == "Fail" for row in checks)
            or any("review range" in note or "new methodology" in note for note in source.get("warnings", []))):
        return "Verification required"
    return "Updated" if source.get("outcome") in {"Updated", "Revised"} else "Awaiting next release"


def period_label(key: str, point: Observation) -> str:
    day = date.fromisoformat(point.date)
    if key in {"cab", "gdp"}:
        first = calendar.month_abbr[day.month - 2]
        return f"{first}–{day:%b %Y}"
    if key == "fiscal":
        return f"FY {day.year - 1}–{day.year % 100:02}"
    if key == "oil" and point.status in PARTIAL:
        return f"{day:%b %Y} to {day.day} {day:%b}"
    if key in {"cpi", "oil"}:
        return day.strftime("%b %Y")
    return f"{day:%b} {day.day}, {day:%Y}"


def formatted(key: str, value: float, *, exact: bool = False) -> str:
    precision = INDICATORS[key].precision
    if key == "fx" and not exact:
        precision = 2
    number = f"{value:,.{precision}f}".replace("-", "−")
    if key == "fx":
        return "₹" + number
    if key == "oil":
        return "$" + number
    if key == "reserves":
        return "$" + number + "B"
    return number + "%"


def window_points(key: str, points: list[Observation], start: date, end: date,
                  *, native: bool = False) -> tuple[list[Observation], str]:
    if not native and key in {"repo", "fx"}:
        points = latest_in_month(points, end)
        frequency = "Month-end"
    elif not native and key == "reserves" and (end - start).days > 730:
        points = latest_in_month(points, end)
        frequency = "Month-end (weekly source)"
    else:
        frequency = INDICATORS[key].frequency if native else INDICATORS[key].display
    return [p for p in points if start.isoformat() <= p.date <= end.isoformat()], frequency


def chart_segments(points: list[Observation], frequency: str) -> list[list[Observation]]:
    chunks: list[list[Observation]] = []
    max_gap = 105 if frequency == "Quarterly" else 40 if "Month" in frequency else 12 if frequency == "Weekly" else 7
    for point in points:
        previous = chunks[-1][-1] if chunks else None
        if (previous is None or point.methodology != previous.methodology or point.status in PARTIAL
                or (date.fromisoformat(point.date) - date.fromisoformat(previous.date)).days > max_gap):
            chunks.append([])
        chunks[-1].append(point)
    return chunks


def chart(key: str, points: list[Observation], start: date, end: date, frequency: str,
          *, detail: bool = False) -> go.Figure:
    spec = INDICATORS[key]
    fig = go.Figure()

    def custom(data: list[Observation]) -> list[list[str]]:
        return [[period_label(key, p), formatted(key, p.value, exact=True), p.status, p.methodology,
                 p.publication or "—"] for p in data]

    def xy(data: list[Observation]) -> dict:
        return {"x": [p.date for p in data], "y": [p.value for p in data], "customdata": custom(data),
                "hovertemplate": "%{customdata[0]} · %{x|%d %b %Y}<br><b>%{customdata[1]}</b>"
                "<br>%{customdata[2]} %{customdata[3]}<br>Publication %{customdata[4]}<extra></extra>"}

    if key == "cpi":
        for valid_from, valid_through, _ in CPI_GAZETTES:
            left, right = max(valid_from, start), min(valid_through, end)
            if left < right:
                fig.add_shape(type="rect", x0=left.isoformat(), x1=right.isoformat(), y0=2, y1=6,
                              fillcolor="#fff2dd", line_width=0, layer="below")
                fig.add_shape(type="line", x0=left.isoformat(), x1=right.isoformat(), y0=4, y1=4,
                              line={"color": "#916b45", "width": 1, "dash": "dot"}, layer="below")
    if spec.kind in {"bar", "balance"}:
        values = [p.value for p in points]
        colors = [FOREST if spec.kind == "balance" and v >= 0 else spec.color for v in values]
        fig.add_bar(**xy(points), marker={"color": colors, "pattern": {
            "shape": ["/" if p.status in ESTIMATES else "" for p in points]}},
            width=(150 if key == "fiscal" else 56) * 86_400_000)
    else:
        for segment in chart_segments(points, frequency):
            partial = segment[-1].status in PARTIAL
            color = (spec.color if not segment[0].methodology or segment[0].methodology == points[-1].methodology
                     else "#6c7f8c")
            fig.add_scatter(
                **xy(segment), mode="markers" if len(segment) == 1 else "lines",
                line={"color": color, "width": 2, "shape": "hv" if spec.kind == "step" else "linear"},
                marker={"color": spec.color, "symbol": "diamond-open" if partial else "circle", "size": 8 if partial else 6},
                connectgaps=False, name=segment[0].methodology or spec.title,
            )
    if points and spec.kind not in {"bar", "balance"} and points[-1].status not in PARTIAL:
        fig.add_scatter(**xy([points[-1]]), mode="markers",
                        marker={"size": 6, "color": PAPER, "line": {"color": spec.color, "width": 1.8}},
                        showlegend=False)
    if key in {"gdp", "cab", "fiscal"}:
        fig.add_hline(y=0, line_color="#75849a", line_width=1.25, layer="below")
    values = [p.value for p in points]
    if key in {"gdp", "cab", "fiscal"}:
        values.append(0)
    if key == "cpi" and any(start < stop and end >= begin for begin, stop, _ in CPI_GAZETTES):
        values.extend([2, 6])
    lo, hi = (min(values), max(values)) if values else (0, 1)
    space = max((hi - lo) * .10, abs(hi) * .006, .02)
    legend = detail and len({p.methodology for p in points if p.methodology}) > 1
    fig.update_layout(
        height=350 if detail else 113, autosize=True, margin={"l": 30, "r": 7, "t": 8, "b": 25},
        paper_bgcolor=PAPER, plot_bgcolor=PAPER, showlegend=legend,
        legend={"orientation": "h", "x": 0, "y": 1.12},
        font={"family": "Inter, system-ui, sans-serif", "size": 12 if detail else 10, "color": MUTED},
        hoverlabel={"bgcolor": PAPER, "bordercolor": "#c5cdd9", "font_color": INK},
        xaxis={"type": "date", "range": [start.isoformat(), end.isoformat()], "nticks": 7 if detail else 4,
               "showgrid": False, "ticks": "", "tickformat": "%b %y", "fixedrange": not detail,
               "showline": True, "linecolor": "#9caabd"},
        yaxis={"range": [lo - space, hi + space], "nticks": 6 if detail else 4, "showgrid": True,
               "gridcolor": GRID, "zeroline": False, "fixedrange": not detail,
               "ticksuffix": "%" if "%" in spec.units else ""},
    )
    return fig


# Streamlit dashboard components

WINDOWS = ("1Y", "3Y", "5Y", "10Y", "All", "Custom")
PLOT_CONFIG = {"displayModeBar": False, "responsive": True, "scrollZoom": False}


def utc_label(value: str) -> str:
    if not value:
        return "—"
    moment = datetime.fromisoformat(value).astimezone(UTC)
    return moment.strftime("%d %b %Y, %H:%M:%S UTC")


def dashboard_range(st: Any, window: str, state: dict) -> tuple[date, date]:
    end = today()
    oldest = min((date.fromisoformat(b["date"])
                  for source in state["sources"].values() for b in source.get("observations", [])),
                 default=HISTORY_START)
    if window in {"All", "Custom"}:
        start = oldest
    else:
        year = end.year - int(window[:-1])
        start = date(year, end.month, min(end.day, calendar.monthrange(year, end.month)[1]))
    if window == "Custom":
        selection = st.date_input("Custom chart dates", value=(max(oldest, date(end.year - 5, 1, 1)), end),
                                  min_value=oldest, max_value=end, key="custom-dates")
        if len(selection) == 2:
            start, end = selection
        else:
            st.caption("Choose both ends of the chart window.")
    return (start, end) if start != end else (start - timedelta(days=1), end)


def source_overview(key: str, points: list[Observation], source: dict, checks: list[dict],
                    start: date, end: date) -> tuple[str, str, list[Observation], Observation | None]:
    data, frequency = window_points(key, points, start, end)
    latest = latest_point(key, points)
    return freshness(key, source, latest, checks), frequency, data, latest


def dashboard_card(st: Any, key: str, source: dict, checks: list[dict], start: date, end: date) -> bool:
    from html import escape

    spec = INDICATORS[key]
    points = prior_points(source)
    status, frequency, data, latest = source_overview(key, points, source, checks, start, end)
    with st.container(key=f"card-{key}"):
        figure = "Data unavailable" if latest is None else formatted(key, latest.value)
        period = "—" if latest is None else period_label(key, latest)
        observation_status = "" if latest is None or latest.status in {"Published", "Completed month"} else latest.status
        reading = f"<span role='status'>{escape(observation_status)}</span>" if observation_status else ""
        st.html(f"""
        <div class="im-tile">
          <h3>{escape(spec.title)}</h3>
          <div class="im-meta">{escape(spec.units)} · {escape(frequency)}</div>
          <div class="im-figure{' im-empty' if latest is None else ''}">{escape(figure)}{reading}</div>
          <div class="im-meta">Observation · {escape(period)}</div>
        </div>
        """)
        if data:
            st.plotly_chart(chart(key, data, start, end, frequency), key=f"overview-chart-{key}", config=PLOT_CONFIG,
                            theme=None, width="stretch")
        else:
            message = ("No observations in this window" if points else "Official observations unavailable")
            st.html(f"<div class='im-missing-window'>{message}</div>")
        status_class = "attention" if status in {"Cached data", "Verification required", "Data unavailable"} else ""
        source_url = latest.source_url if latest is not None else spec.url
        if urlsplit(source_url).scheme != "https":
            source_url = spec.url
        note = source.get("error", "") if status in {"Cached data", "Data unavailable"} else ""
        title = ' title="' + escape(note, quote=True) + '"' if note else ""
        st.html(f"""
        <div class="im-note">{escape(spec.note)}</div>
        <div class="im-foot">
          <a href="{escape(source_url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(spec.label)}</a>
          <b class="{status_class}"{title}>{escape(status)}</b>
        </div>
        """)
        if note:
            st.caption(note)
        return st.button("Inspect", key=f"inspect-{key}", help=f"Inspect {spec.title}", width="stretch")


def displayed_published(key: str, point: Observation | None, checks: list[dict]) -> str:
    if not point:
        return "—"
    if point.publication:
        return point.publication
    for row in checks:
        if (row["indicator"] == key and row["reference_period"] == point.date and row["result"] == "Pass"
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["reference_vintage"])):
            return row["reference_vintage"]
    return "—"


def inspect_indicator(st: Any, key: str, state: dict, start: date, end: date) -> None:
    spec = INDICATORS[key]
    source = state["sources"].get(key, {})
    points = prior_points(source)
    latest = latest_point(key, points)

    @st.dialog(spec.title, width="large")
    def details() -> None:
        st.write(spec.definition)
        st.caption(f"{spec.units} · {spec.frequency} source · {spec.note}")
        st.markdown(f"[{spec.label} source]({spec.url})")
        st.write(f"Last attempt · **{utc_label(source.get('last_attempt', ''))}**  \n"
                 f"Last successful retrieval · **{utc_label(source.get('last_success', ''))}**  \n"
                 f"Latest publication · **{displayed_published(key, latest, state.get('verification', []))}**")
        if source.get("error"):
            st.warning(source["error"])
        if source.get("method"):
            st.caption(source["method"])
        for note in source.get("warnings", []):
            st.caption(note)
        if not points:
            return
        native = st.toggle("Show native frequency", key=f"native-{key}") if key in {"repo", "fx", "reserves"} else False
        chosen, frequency = window_points(key, points, start, end, native=native)
        if chosen:
            st.plotly_chart(chart(key, chosen, start, end, frequency, detail=True),
                            config={**PLOT_CONFIG, "displayModeBar": True}, theme=None, key=f"detail-chart-{key}")
        else:
            st.info("No official observations fall within the selected chart window.")
        if key == "cpi":
            st.caption("The dotted line marks 4% and shading marks 2%–6% during the notified target periods.")
            st.markdown(" · ".join(f"[{left.year}–{right.year}]({url})" for left, right, url in CPI_GAZETTES))
        if key == "fiscal":
            st.caption("Hatched bars indicate budget or revised estimates. These observations are included in the data table and export.")
        natural = list(reversed(points))
        st.dataframe(pd.DataFrame({"Period": [period_label(key, point) for point in natural],
                                  "Dated observation": [p.date for p in natural],
                                  spec.units: [p.value for p in natural], "Status": [p.status for p in natural],
                                  "Methodology": [p.methodology for p in natural],
                                  "Publication": [p.publication for p in natural]}),
                     hide_index=True, height=230, width="stretch")
        st.download_button(f"Download {spec.title} CSV", csv_text(observation_rows(key, points)), f"india-{key}.csv",
                           "text/csv", on_click="ignore")
        revisions = [row for row in state["revisions"] if row["indicator"] == key]
        if revisions:
            st.caption(f"{len(revisions)} changes recorded in the retained revision log.")

    details()


def provenance(st: Any, state: dict) -> None:
    from platform import python_version

    checks = state.get("verification", [])
    with st.expander("Data sources and methodology", key="data-sources"):
        st.caption(f"Python {python_version()} · Release and retrieval timestamps are recorded separately.")
        rows = []
        for key, spec in INDICATORS.items():
            source = state["sources"].get(key, {})
            points = prior_points(source)
            latest = latest_point(key, points)
            rows.append({"Indicator": spec.title, "Status": freshness(key, source, latest, checks),
                         "Source": spec.url, "Method": source.get("method", spec.series),
                         "Native frequency": spec.frequency, "Chart frequency": spec.display,
                         "Latest period": period_label(key, latest) if latest else "—",
                         "Publication": displayed_published(key, latest, checks),
                         "Last attempt (UTC)": utc_label(source.get("last_attempt", "")),
                         "Last success (UTC)": utc_label(source.get("last_success", "")),
                         "Coverage start": points[0].date if points else "—",
                         "Error or notes": " ".join(filter(None, [source.get("error"), *source.get("warnings", [])]))})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                     column_config={"Source": st.column_config.LinkColumn("Official source", display_text="Open source ↗")})
        data = [row for key in INDICATORS for row in observation_rows(key, prior_points(state["sources"].get(key, {})))]
        if data:
            st.download_button("Download combined data (CSV)", csv_text(data), "india-macro-observations.csv",
                               "text/csv", on_click="ignore")
    with st.expander("Verification and refresh history", key="refresh-history"):
        if checks:
            st.dataframe(pd.DataFrame(checks), hide_index=True, width="stretch",
                         column_config={"source_url": st.column_config.LinkColumn("Reference source", display_text="Open release ↗")})
            st.download_button("Download verification checks (CSV)", csv_text(checks), "india-macro-verification.csv",
                               "text/csv", on_click="ignore")
        else:
            st.caption("Independent checks are recorded during the first refresh or with the headless verification command.")
        if state["events"]:
            events = refresh_log_rows(state["events"])
            st.dataframe(pd.DataFrame(events[:48]), hide_index=True, width="stretch")
            st.download_button("Download refresh history (CSV)", csv_text(events), "india-macro-refresh.csv",
                               "text/csv", on_click="ignore")
        if state["revisions"]:
            st.download_button("Download recorded revisions (CSV)", csv_text(state["revisions"]), "india-macro-revisions.csv",
                               "text/csv", on_click="ignore")
        if not state["events"]:
            st.caption("Refresh events appear here after the first source check.")
    with st.expander("How the indicators relate"):
        st.write("Higher imported crude costs can increase the import bill and put pressure on consumer prices, "
                 "the current account and the rupee. Policy tightening in response to inflation may raise financing "
                 "costs and slow demand. Reserves provide a source of external liquidity, and their USD value also "
                 "moves with gold and currency valuation. A larger central fiscal deficit can limit policy flexibility. "
                 "These channels are conditional. The charts report observed outcomes across different release calendars.")


def render_dashboard(st: Any, state: dict, store: Store, *, interval: int, demo: bool,
                     status_message: str = "") -> None:
    from html import escape

    with st.container(key="dashboard"):
        last_attempt = state.get("last_attempt", "")
        last_complete = state.get("last_complete", "")
        next_check = (datetime.fromisoformat(last_attempt) + timedelta(seconds=interval)).isoformat() if last_attempt else ""
        st.html(f"""
        <header class="im-header">
          <div class="im-brand">
            <span class="im-wheel" aria-hidden="true"></span>
            <div><div class="im-name">INDIA / MACRO INTELLIGENCE</div>
            <div class="im-kicker">Country research workspace</div></div>
          </div>
          <div class="im-header-right">
            <div><strong>Last successful complete refresh</strong><br>
            <span class="im-status">{escape(utc_label(last_complete) if last_complete else 'Awaiting eight-source refresh')}</span></div>
          </div>
        </header>
        <div class="im-intro">
          <div class="im-kicker">Emerging markets / India</div>
          <h1>Economic Resilience</h1>
          <p>Can India sustain rapid growth while maintaining monetary and external financial stability?</p>
        </div>
        """)
        if status_message:
            st.warning(status_message)
        with st.container(key="controls"):
            first, second, third = st.columns([1.4, 1.2, .52], gap="small")
            with first, st.container(key="indicator-selector"):
                expanded = st.radio("Indicators to show", ("All 8 indicators", "6 core indicators"),
                                    horizontal=True, key="dashboard-view") == "All 8 indicators"
                st.caption("The full view adds the central government fiscal deficit and Indian basket crude oil price.")
            with second:
                window = st.radio("Chart window", WINDOWS, index=2, horizontal=True, key="historical-window")
            with third:
                manual = st.button("Refresh data", key="manual-refresh", width="stretch")
                st.caption(f"Interval · {interval} sec" if demo else "Interval · 24 hours" if interval == NORMAL_INTERVAL
                           else f"Interval · {interval / 3600:g} hours")
            begin, end = dashboard_range(st, window, state)
        if manual:
            try:
                with st.spinner("Checking official data sources…"):
                    _, event = refresh(store, "Manual", interval, force=True, verify=not state["verification"])
                if event is None:
                    st.info("A refresh ran recently or is in progress. The minimum time between checks is 60 seconds.")
                else:
                    st.rerun()
            except Timeout:
                st.info("A refresh is already running in another session.")
            except Exception as exc:
                st.warning(f"Refresh storage could not be updated ({type(exc).__name__}).")
        stamp = f"Last attempt · {utc_label(last_attempt)}"
        next_label = f"Next active check · {utc_label(next_check)}"
        mode = "Refresh demonstration" if demo else "Official sources"
        counts = sum(bool(s.get("observations")) for s in state["sources"].values())
        st.html(f"<div class='im-strip{' demo' if demo else ''}'><strong>{mode} · {counts}/8 series available</strong>"
                f"<span>{escape(stamp)}</span><span>{escape(next_label)}</span></div>")
        shown = [list(GROUPS[0][2] + GROUPS[1][2]), list(GROUPS[2][2] + GROUPS[3][2])]
        if not expanded:
            shown = [[key for key in row if key not in {"fiscal", "oil"}] for row in shown]
        groups = {key: (label, question) for label, question, keys in GROUPS for key in keys}
        selected = None
        with st.container(key="overview"):
            for row_key, keys in zip(("rowone", "rowtwo"), shown, strict=True):
                with st.container(key=row_key):
                    columns = st.columns(len(keys), gap="small")
                    for index, (column, key) in enumerate(zip(columns, keys, strict=True)):
                        label, question = groups[key]
                        shares_heading = index > 0 and groups[keys[index - 1]][0] == label
                        spans_pair = index + 1 < len(keys) and groups[keys[index + 1]][0] == label
                        group_style = " im-companion" if shares_heading else " im-pair" if spans_pair else ""
                        with column:
                            st.html(f"<div class='im-group{group_style}'>"
                                    f"{escape(label)} <small>{escape(question)}</small></div>")
                            if dashboard_card(st, key, state["sources"].get(key, {}), state["verification"], begin, end):
                                selected = key
        if selected:
            inspect_indicator(st, selected, state, begin, end)
        provenance(st, state)
        def store_demo_preference() -> None:
            st.session_state["demonstration-enabled"] = st.session_state["refresh-demo"]

        st.toggle("Automatic refresh demonstration", value=demo, key="refresh-demo", on_change=store_demo_preference,
                  help="Temporarily use the configured demonstration interval. Turn it off after collecting evidence.")


def streamlit_app() -> None:
    import streamlit as st

    os.environ["INDIA_MACRO_UI"] = "1"
    st.set_page_config(page_title="India / Macro Intelligence", page_icon="🇮🇳", layout="wide")
    st.html(STYLE)
    store = make_store()
    try:
        legacy_seconds = max(MIN_DEMO_INTERVAL, round(float(setting("INDIA_MACRO_REFRESH_HOURS", 24)) * 3600))
    except (ValueError, TypeError, OverflowError):
        legacy_seconds = NORMAL_INTERVAL
    interval = interval_setting("INDIA_MACRO_REFRESH_SECONDS", legacy_seconds, MIN_DEMO_INTERVAL)
    default_demo = str(setting("INDIA_MACRO_DEMO", "")).lower() in {"1", "true"}
    demo = st.session_state.get("demonstration-enabled", default_demo)
    if demo:
        interval = interval_setting("INDIA_MACRO_DEMO_SECONDS", MIN_DEMO_INTERVAL, MIN_DEMO_INTERVAL)
    message = ""
    try:
        state, _ = store.read()
        first_session_run = not st.session_state.get("dashboard-loaded")
        if first_session_run and elapsed_seconds(state.get("last_attempt", "")) >= interval:
            with st.spinner("Retrieving official economic data…"):
                try:
                    state, _ = refresh(store, "Startup", interval, verify=not state["verification"])
                except Timeout:
                    message = "The initial source check is running in another session."
        st.session_state["dashboard-loaded"] = True
    except Exception as exc:
        state = store.read_local()
        message = f"Refresh storage is temporarily unavailable ({type(exc).__name__})."

    visible_stamp = state.get("last_attempt", "")
    check_interval = min(interval, MIN_DEMO_INTERVAL)

    @st.fragment(run_every=check_interval)
    def update_during_session() -> None:
        try:
            current, _ = store.read()
            if elapsed_seconds(current.get("last_attempt", "")) >= interval:
                current, _ = refresh(store, "Automatic", interval, verify=not current["verification"])
            if current.get("last_attempt", "") != visible_stamp:
                st.rerun()
        except Timeout:
            pass
        except Exception as exc:
            st.caption(f"Automatic refresh check could not reach storage ({type(exc).__name__}).")

    update_during_session()
    render_dashboard(st, state, store, interval=interval, demo=demo, status_message=message)


# Executable software checks and headless commands

def self_test() -> bool:
    import unittest
    from unittest.mock import patch

    def fixture(key: str, day: date, value: float, **metadata: str) -> Observation:
        return observation(day, value, INDICATORS[key].units, "https://test.invalid/isolated-fixture",
                           INDICATORS[key].series, "Isolated test fixture", **metadata)

    def gdp_fixture(last_value: float = 6.0) -> list[Observation]:
        return [fixture("gdp", fiscal_quarter(year, quarter), last_value,
                        methodology="2022-23", status="Provisional" if quarter == 4 else "Published")
                for year in (2022, 2023) for quarter in range(1, 5)]

    class EconomicTests(unittest.TestCase):
        def test_fiscal_year_and_quarter(self) -> None:
            self.assertEqual(fiscal_year_start("FY 2025–26"), 2025)
            self.assertEqual(fiscal_quarter(2025, 1), date(2025, 6, 30))
            self.assertEqual(fiscal_quarter(2025, 4), date(2026, 3, 31))
            with self.assertRaises(SourceError):
                fiscal_year_start("2025-27")

        def test_gdp_yoy_and_methodologies(self) -> None:
            levels = [fixture("gdp", date(2021, 6, 30), 100, methodology="2011-12"),
                      fixture("gdp", date(2022, 6, 30), 108, methodology="2022-23"),
                      fixture("gdp", date(2023, 6, 30), 116.64, methodology="2022-23")]
            result = yoy_from_levels(levels, 12)
            self.assertEqual(len(result), 1)
            self.assertAlmostEqual(result[0].value, 8)
            self.assertEqual(result[0].original_value, 116.64)
            self.assertEqual(len(chart_segments(levels[:2], "Quarterly")), 2)

        def test_cpi_yoy_and_missing_periods(self) -> None:
            levels = [fixture("cpi", date(2023, 12, 31), 100, methodology="2024"),
                      fixture("cpi", date(2024, 12, 31), 105, methodology="2024"),
                      fixture("cpi", date(2025, 1, 31), 106, methodology="2024"),
                      fixture("cpi", date(2025, 12, 31), 110, methodology="2012")]
            result = yoy_from_levels(levels, 12)
            self.assertEqual([point.date for point in result], ["2024-12-31"])
            self.assertAlmostEqual(result[0].value, 5)
            gaps = [levels[0], replace(levels[1], date="2024-02-29")]
            self.assertEqual(len(chart_segments(gaps, "Monthly")), 2)

        def test_exchange_rate_quotation_and_month_end(self) -> None:
            points = [fixture("fx", date(2023, 1, 30), 80), fixture("fx", date(2023, 1, 31), 81),
                      fixture("fx", date(2023, 2, 27), 82)]
            selected = latest_in_month(points, date(2023, 2, 28))
            self.assertEqual([point.date for point in selected], ["2023-01-31", "2023-02-27"])
            self.assertLess(1 / points[-1].value, 1 / points[0].value)
            self.assertIn("depreciation", INDICATORS["fx"].note)
            self.assertIsNone(numeric("ND"))  # H.10 marks non-observation days this way.

        def test_reserves_conversion_and_original_units(self) -> None:
            item = reserves_point(date(2024, 5, 10), 654321, "https://test.invalid", "2024-05-17")
            self.assertEqual(item.value, 654.321)
            self.assertEqual(item.original_value, 654321)
            self.assertEqual(item.original_units, "USD millions")

        def test_reserves_merged_headers_and_abbreviated_dates(self) -> None:
            document = Document("https://test.invalid", b"""<table>
              <tr><th>Year / Week Ended</th><th>Foreign Currency Assets</th><th>Total</th></tr>
              <tr><th>Rs. Crore</th><th>USD Million</th><th>Rs. Crore</th><th>USD Million</th></tr>
              <tr><td>06-Apr-18</td><td>9970</td><td>1534</td><td>139740</td><td>21484</td>
              <td>2597530</td><td>399776</td><td>13460</td><td>2071</td><td>2760700</td><td>424865</td></tr>
              </table>""")
            points = parse_reserves_handbook(document, "2018-09-01")
            self.assertEqual(points[0].value, 424.865)
            self.assertEqual(date_from_rbi_text("As on Sep. 04, 2026"), date(2026, 9, 4))

        def test_bop_surplus_and_deficit(self) -> None:
            url = "https://test.invalid/bop"
            label = "Developments during the Fourth Quarter (January-March) of 2022-23"
            for wording, sign in (("deficit", -1), ("surplus", 1)):
                doc = Document(url, f"<p>India's current account {wording} was 1.2 per cent of GDP.</p>".encode())
                point = quarterly_press_point(doc, label)
                self.assertEqual(point.value, sign * 1.2)
                self.assertEqual(point.date, "2023-03-31")

        def test_positive_fiscal_deficit_and_status(self) -> None:
            rows = [["Year", "Gross Fiscal Deficit", "Net Fiscal Deficit"],
                    ["2020-21", "6.75", "5.0"], ["2021-22", "4.1", "3.2"],
                    ["2022-23", "3.9", "2.8"], ["Data for 2021-22 are Revised Estimates and "
                                                "data for 2022-23 are Budget Estimates."]]
            points = fiscal_points(rows, Document("https://test.invalid", b""), "2022-07-20")
            self.assertEqual([p.status for p in points], ["Actual", "Revised estimate", "Budget estimate"])
            self.assertEqual(latest_point("fiscal", points), points[0])
            self.assertGreater(points[0].value, 0)

        def test_ppac_fiscal_columns_and_incomplete_month(self) -> None:
            data = ppac_fiscal_points(2023, list(range(60, 72)), date(2024, 3, 19),
                                      "2024-03-20", "https://test.invalid")
            self.assertEqual(data[0].date, "2023-04-30")
            self.assertEqual(data[9].date, "2024-01-31")
            self.assertEqual(data[-1].reference_period, "2024-03")
            self.assertEqual(data[-1].date, "2024-03-19")
            self.assertEqual(data[-1].status, "Month to date")
            self.assertTrue(all(point.status == "Completed month" for point in data[:-1]))
            self.assertEqual(numeric(0), 0)

        def test_revision_and_provisional_labels(self) -> None:
            old = gdp_fixture()
            revised = replace(old[-1], status="Revised", value=5.8)
            log = revision_changes("gdp", old[:-1] + [revised], old, "test")
            self.assertEqual(len(log), 1)
            self.assertEqual(log[0]["prior_status"], "Provisional")
            self.assertEqual(log[0]["new_status"], "Revised")

    class ReliabilityTests(unittest.TestCase):
        def test_http_timeout_and_error(self) -> None:
            with HTTP() as http:
                with patch.object(http.session, "request", side_effect=requests.Timeout):
                    with self.assertRaisesRegex(SourceError, "timed out"):
                        http.get("https://test.invalid")
                response = requests.Response()
                response.status_code = 503
                error = requests.HTTPError(response=response)
                with patch.object(http.session, "request", side_effect=error):
                    with self.assertRaisesRegex(SourceError, "HTTP 503"):
                        http.get("https://test.invalid")

        def test_bad_csv_empty_and_duplicate(self) -> None:
            for invalid in (b"unexpected,schema\n1,2", b"x,y\n", b""):
                with self.assertRaises(SourceError):
                    records(Document("https://test.invalid", invalid), {"x", "y"})
            points = gdp_fixture()
            with self.assertRaisesRegex(SourceError, "duplicate"):
                validate_feed("gdp", Feed(points + [points[-1]], "test"), [], "test")
            with self.assertRaises(SourceError):
                validate_feed("gdp", Feed([], "test"), [], "test")

        def test_truncation_with_plausible_row_count(self) -> None:
            old = gdp_fixture()
            extra = [fixture("gdp", fiscal_quarter(2024, n), 8) for n in (1, 2)]
            with self.assertRaisesRegex(SourceError, "disappeared"):
                validate_feed("gdp", Feed(old[2:] + extra, "test"), old, "test")

        def test_mixed_refresh_failure_recovery_and_cache_loss(self) -> None:
            def success(http: HTTP, previous: list[Observation]) -> Feed:
                return Feed(gdp_fixture(), "test")

            def failed(http: HTTP, previous: list[Observation]) -> Feed:
                raise SourceError("Test source outage")

            with tempfile.TemporaryDirectory() as directory:
                with patch.dict(os.environ, {"INDIA_MACRO_S3_BUCKET": ""}):
                    store = Store(Path(directory))
                inputs = {"gdp": success, "cpi": failed}
                first, event = refresh(store, "Startup", 0, adapters=inputs)
                self.assertEqual(event["status"], "Partial")
                self.assertEqual(event["succeeded"], ["gdp"])
                self.assertEqual(event["sources"][1]["outcome"], "Data unavailable")
                stamp = first["sources"]["gdp"]["last_success"]
                second, event = refresh(store, "Automatic", 0, adapters={"gdp": failed})
                self.assertEqual(second["sources"]["gdp"]["last_success"], stamp)
                self.assertEqual(len(prior_points(second["sources"]["gdp"])), 8)
                self.assertEqual(event["sources"][0]["outcome"], "Cached data")
                third, event = refresh(store, "Automatic", 0, adapters=inputs)
                self.assertEqual(event["sources"][0]["outcome"], "Unchanged")
                self.assertNotEqual(third["sources"]["gdp"]["last_success"], stamp)
                store.path.unlink()
                self.assertEqual(store.read_local(), empty_state())
                self.assertEqual(refresh(store, "Startup", 0, adapters=inputs)[1]["succeeded"], ["gdp"])

        def test_concurrent_refresh(self) -> None:
            running, finished = threading.Event(), threading.Event()

            def slow(http: HTTP, previous: list[Observation]) -> Feed:
                running.set()
                if not finished.wait(3):
                    raise SourceError("Test interlock timed out")
                return Feed(gdp_fixture(), "test")

            with tempfile.TemporaryDirectory() as directory:
                with patch.dict(os.environ, {"INDIA_MACRO_S3_BUCKET": ""}):
                    store = Store(Path(directory))
                with ThreadPoolExecutor() as pool:
                    job = pool.submit(refresh, store, "Startup", 0, adapters={"gdp": slow})
                    self.assertTrue(running.wait(2))
                    try:
                        with self.assertRaises(Timeout):
                            refresh(store, "Manual", 0, adapters={"gdp": slow})
                    finally:
                        finished.set()
                    self.assertEqual(job.result(timeout=5)[1]["succeeded"], ["gdp"])

        def test_plotted_data_changes_after_refresh(self) -> None:
            begin, end = date(2022, 4, 1), date(2024, 5, 1)
            first = chart("gdp", gdp_fixture(6.0), begin, end, "Quarterly")
            second = chart("gdp", gdp_fixture(8.0), begin, end, "Quarterly")
            self.assertEqual(first.data[0].y[-1], 6.0)
            self.assertEqual(second.data[0].y[-1], 8.0)

    class UITests(unittest.TestCase):
        def test_dashboard_views_filters_and_audit(self) -> None:
            import sys
            from streamlit.testing.v1 import AppTest

            with tempfile.TemporaryDirectory() as directory, patch.object(sys, "argv", [str(__file__)]):
                with patch.dict(os.environ, {"INDIA_MACRO_CACHE_DIR": directory, "INDIA_MACRO_DEMO": "",
                                             "INDIA_MACRO_S3_BUCKET": ""}):
                    store = make_store()
                    state = empty_state()
                    state["last_attempt"] = now().isoformat()
                    for key in INDICATORS:
                        points = [fixture(key, today() - timedelta(days=75), 6.0)]
                        state["sources"][key] = {"observations": [asdict(point) for point in points],
                                                 "outcome": "Updated", "last_success": state["last_attempt"]}
                    state["sources"]["fx"]["error"] = "Test source outage"
                    store.write_local(state)
                    at = AppTest.from_file(str(__file__), default_timeout=20).run()
                    self.assertFalse(at.exception)
                    self.assertEqual(at.radio(key="dashboard-view").value, "All 8 indicators")
                    self.assertTrue(any("central government fiscal deficit and Indian basket crude oil" in note.value
                                        for note in at.caption))
                    self.assertEqual(len(at.get("plotly_chart")), 8)
                    self.assertTrue(any("Cached data" in element.proto.body for element in at.get("html")))
                    self.assertEqual(len(at.get("download_button")), 1)
                    at.radio(key="dashboard-view").set_value("6 core indicators").run()
                    self.assertFalse(at.exception)
                    self.assertEqual(len(at.get("plotly_chart")), 6)
                    at.radio(key="dashboard-view").set_value("All 8 indicators").run()
                    self.assertFalse(at.exception)
                    self.assertEqual(len(at.get("plotly_chart")), 8)
                    at.radio(key="historical-window").set_value("1Y").run()
                    self.assertFalse(at.exception)
                    self.assertEqual(len(at.get("plotly_chart")), 8)
                    at.button(key="inspect-fx").click().run()
                    self.assertFalse(at.exception)
                    at.toggle(key="refresh-demo").set_value(True).run()
                    self.assertTrue(any("Refresh demonstration" in element.proto.body for element in at.get("html")))
                    at.toggle(key="refresh-demo").set_value(False).run()
                    self.assertFalse(any("Refresh demonstration" in element.proto.body for element in at.get("html")))

    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(case)
                               for case in (EconomicTests, ReliabilityTests, UITests))
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


def command_line() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--refresh", action="store_true", help="retrieve and store all eight official series")
    commands.add_argument("--verify", action="store_true", help="refresh independent checks against the cached series")
    commands.add_argument("--self-test", action="store_true", help="run isolated economic, reliability and UI checks")
    args = parser.parse_args()
    if args.self_test:
        return 0 if self_test() else 1
    store = make_store()
    try:
        if args.verify:
            with store.lock.acquire(timeout=0):
                state, etag = store.read()
                if state.get("lease"):
                    raise SourceError("A shared source refresh is in progress")
                state["verification"] = verify_observations(state)
                store.write(state, etag)
            print(json.dumps(state["verification"], ensure_ascii=False, indent=2))
            return 0 if all(row["result"] == "Pass" for row in state["verification"]) else 2
        state, event = refresh(store, "Scheduled / headless", NORMAL_INTERVAL, force=True, verify=True)
        print(json.dumps(event if event else {"status": "Recently checked or refresh in progress",
                                              "last_attempt": state.get("last_attempt", "")},
                         ensure_ascii=False, indent=2))
        if event:
            return 0 if event["status"] == "Complete" else 2 if event["status"] == "Partial" else 3
        return 0
    except (Timeout, SourceError, OSError) as exc:
        print(f"Refresh did not finish: {safe_error(exc)}")
        return 3


if __name__ == "__main__":
    import sys

    if any(arg in {"--refresh", "--self-test", "--verify", "--help", "-h"} for arg in sys.argv[1:]):
        raise SystemExit(command_line())
    streamlit_app()
