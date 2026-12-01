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
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit
from zipfile import BadZipFile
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
[data-testid="stAppViewContainer"] { background: #f4f6f9; color: #17243b; }
[data-testid="stHeader"] { background: #f4f6f9; }
[data-testid="stMainBlockContainer"] { max-width: 82rem; padding: 2.5rem 2.5rem 4rem; }
[data-testid="stMarkdownContainer"] p { color: #17243b; overflow-wrap: anywhere; }
[data-testid="stCaptionContainer"] { opacity: 1; }
[data-testid="stCaptionContainer"] p { color: #526176; }
[data-testid="stMarkdownContainer"] a, .im-table a { color: #252574; text-underline-offset: .17em; }
.st-key-workspace :focus-visible { outline: 3px solid #000080 !important; outline-offset: 3px; }
.st-key-workspace button { min-height: 2.75rem; white-space: normal; }
.st-key-workspace button[kind="primary"] { background: #000080; border-color: #000080; color: white; }
.st-key-workspace button[kind="primary"] p { color: white; }
.st-key-workspace button:disabled { color: #526176; border-color: #aab6c5; }
.st-key-workspace [data-testid="stMarkdownContainer"] h2 { font-size: 1.45rem; color: #17243b; padding-top: .38rem; }
.st-key-workspace [data-testid="stMarkdownContainer"] h3 { font-size: 1.15rem; color: #17243b; padding: .14rem 0; }
.im-brand { display: flex; align-items: center; gap: .66rem; font-size: .86rem; font-weight: 750;
  color: #000080; letter-spacing: .08em; padding-bottom: .85rem; border-bottom: 1px solid #cdd6e3; }
.im-brand-mark { display: grid; place-items: center; width: 1.85rem; height: 1.85rem; flex: 0 0 auto;
  border: 1px solid #b6c3d5; border-radius: 50%; font-size: 1.1rem; letter-spacing: 0; background: white; }
.im-intro { padding: .25rem 0; }
.im-intro h1 { font-size: clamp(2rem, 4.5vw, 3.25rem); line-height: 1.08; color: #000080;
  margin: .18rem 0 .6rem; padding: 0; letter-spacing: -.045em; overflow-wrap: anywhere; }
.im-intro p { color: #526176; margin: 0; font-size: clamp(1rem, 2vw, 1.13rem); max-width: 58ch; }
.im-kicker { color: #146b39; font-size: .78rem; font-weight: 750; text-transform: uppercase; letter-spacing: .09em; }
.st-key-main-nav [role="radiogroup"] { gap: .38rem; flex-wrap: wrap; }
.st-key-main-nav [role="radiogroup"] label { background: white; border: 1px solid #aab6c5; border-radius: .45rem;
  padding: .32rem .72rem; min-height: 2.75rem; margin: 0; }
.st-key-main-nav [role="radiogroup"] label:has(input:checked) { background: #ebedf9; border-color: #000080; }
.st-key-workspace [role="radiogroup"] label:focus-within { outline: 2px solid #000080; outline-offset: 2px; }
.st-key-main-nav [role="radiogroup"] label p { font-weight: 650; }
.st-key-reading-toolbar [role="radiogroup"] { flex-wrap: wrap; }
.st-key-reading-toolbar [role="radiogroup"] label { min-height: 2.65rem; }
.st-key-reading-toolbar [data-testid="stVerticalBlockBorderWrapper"],
.st-key-reading-toolbar [data-testid="stVerticalBlock"] { min-width: 0; }
.st-key-reading-toolbar [data-testid="stHorizontalBlock"] { column-gap: 1.25rem; }
[class*="st-key-card-grid-"] [data-testid="stHorizontalBlock"] { gap: 1rem; align-items: stretch; }
[class*="st-key-card-grid-"] [data-testid="stColumn"] { min-width: 0; }
:is(.st-key-overview, .st-key-learn) [class*="st-key-indicator-"] { border-color: #cdd6e3; background: white;
  border-radius: .65rem; }
.im-value { font-size: clamp(1.85rem, 4vw, 2.55rem); line-height: 1.05; font-weight: 760;
  letter-spacing: -.04em; color: #17243b; margin: .1rem 0 .38rem; }
.im-unit { display: inline-block; color: #526176; font-size: .89rem; font-weight: 550; letter-spacing: 0; }
.im-value-empty { font-size: 1.06rem; letter-spacing: 0; }
.im-meta, .im-status, .im-caveat, .im-footnote { color: #526176; font-size: .9rem; line-height: 1.45; }
.im-meta strong, .im-status strong { color: #17243b; }
.im-minor { margin-top: .45rem; }
.im-legend { display: flex; flex-wrap: wrap; align-items: center; gap: .25rem .8rem; color: #17243b;
  font-size: .88rem; line-height: 1.35; }
.im-legend-item { display: inline-flex; align-items: center; gap: .35rem; }
.im-key { width: .95rem; height: .18rem; flex: 0 0 auto; background: var(--swatch); }
.im-key.box { height: .66rem; border: 1px solid var(--swatch); }
.im-key.hatch { background: repeating-linear-gradient(135deg, #f1d4ac 0 3px, var(--swatch) 3px 4px); }
.im-key.dots { background: radial-gradient(white .075rem, var(--swatch) .08rem) 0 0 / .26rem .26rem; }
.im-key.diamond { width: .55rem; height: .55rem; margin: 0 .18rem; transform: rotate(45deg);
  background: white; border: 2px solid var(--swatch); }
.im-key.dotted { border-top: 2px dotted var(--swatch); background: none; height: 0; }
.im-key.ring { width: .62rem; height: .62rem; margin: 0 .13rem; border-radius: 50%;
  background: white; border: 2px solid var(--swatch); }
.im-caveat { margin-top: .34rem; }
.im-emphasis { color: #773c07; font-weight: 650; }
.im-table-scroll { display: block; max-width: 100%; overflow-x: auto; }
.im-table { border-collapse: collapse; color: #17243b; width: 100%; font-size: .9rem; background: #fff; }
.im-table caption { text-align: left; color: #526176; padding: 0 0 .35rem; }
.im-table :is(td, th) { padding: .54rem .65rem; border-bottom: 1px solid #cdd6e3; vertical-align: top; text-align: left; }
.im-table th { background: #edf1f7; color: #17243b; }
@media (max-width: 900px) {
  [data-testid="stMainBlockContainer"] { padding-right: 1.6rem; padding-left: 1.6rem; }
}
@media (max-width: 660px) {
  [data-testid="stMainBlockContainer"] { padding: 2.4rem .92rem 2rem; }
  :is([class*="st-key-card-grid-"], .st-key-reading-toolbar) [data-testid="stHorizontalBlock"] { flex-direction: column; }
  :is([class*="st-key-card-grid-"], .st-key-reading-toolbar) [data-testid="stColumn"] { width: 100% !important; flex: 1 1 auto !important; }
}
@media (max-width: 380px) {
  .st-key-main-nav [role="radiogroup"] label { padding-left: .47rem; padding-right: .47rem; }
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
    "repo": Indicator("RBI policy repo rate", "% per year", "Daily", "Effective dated settings",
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
    "fx": Indicator("Nominal INR per USD", "INR/USD", "Daily", "Daily",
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

@dataclass(frozen=True)
class Guidance:
    action: str
    definition: str
    chart_note: str
    reading: str
    importance: str
    limitation: str


GUIDANCE = {
    "gdp": Guidance(
        "Understand GDP growth", "How much the economy’s output changed from the same quarter a year earlier, after adjusting for prices.",
        "Slower positive growth still means output expanded from the same quarter a year earlier.",
        "Gross domestic product (GDP) measures production. A rate above zero means real output grew from the same quarter a year earlier. A lower positive rate means slower year-over-year expansion.",
        "Sustained real growth can support jobs, household income and tax receipts.",
        "The change between two year-over-year growth rates does not measure quarter-to-quarter output growth. A change in statistical base can alter coverage and weights."),
    "cpi": Guidance(
        "Explore inflation", "How fast the prices in India’s headline Consumer Price Index (CPI) rose or fell from the same month a year earlier.",
        "Lower positive inflation still means prices rose from a year earlier.",
        "The index tracks a weighted basket of consumer goods and services. If inflation falls from a positive rate to a smaller positive rate, the basket’s prices are still higher than a year earlier.",
        "Inflation affects purchasing power and informs the Reserve Bank of India’s policy decisions.",
        "The national basket can differ from an individual household’s spending. A lower rate does not by itself tell you whether prices fell from the previous month."),
    "repo": Guidance(
        "Understand the repo rate", "The annualized interest rate the Reserve Bank of India (RBI) sets for overnight borrowing against eligible securities.",
        "Steps show effective changes. One percentage point equals 100 basis points.",
        "A step begins on the first reported effective date of a changed rate. The rate is a policy setting. A higher setting tends to tighten financing conditions over time.",
        "The policy rate helps guide borrowing costs for banks, businesses and households. The effect can take time.",
        "The repo rate alone does not show the loan rate paid by any borrower. The plot stops at the last available dated setting in the selected window."),
    "fiscal": Guidance(
        "Explore the fiscal deficit", "The Union government’s gross borrowing requirement for the fiscal year as a share of gross domestic product (GDP).",
        "Union government only. Fiscal years end in March. Hatching marks estimates.",
        "A higher positive ratio means a wider central government deficit relative to the economy. Actuals and provisional accounts describe reported outcomes. Revised and budget estimates show official expectations.",
        "The ratio helps assess government borrowing needs and room for fiscal policy.",
        "This measure excludes state government finances. It does not show the stock of public debt or how borrowing was spent."),
    "oil": Guidance(
        "Explore India’s crude oil price", "The published average price in U.S. dollars per barrel for the basket of crude grades India imports.",
        "Completed monthly averages. A diamond marks a published month-to-date average when present.",
        "A higher full-month average means the basket cost more in dollars per barrel. Month-to-date averages cover fewer days and are shown separately.",
        "More expensive imported crude can raise India’s import bill and domestic fuel costs. The rupee quote can also affect costs in local currency.",
        "The basket price does not measure import volumes, retail fuel prices or tax changes. The basket’s component weights can change."),
    "cab": Guidance(
        "Understand the current account", "India’s balance of trade in goods and services, income, and transfers, as a share of quarterly gross domestic product (GDP).",
        "The zero line marks balance. Above zero is a surplus. Below zero is a deficit.",
        "A negative bar means payments abroad exceeded receipts on the current account. Goods, services, earnings on income and transfers such as remittances all contribute.",
        "A deficit signals a net financing need for current transactions. Services exports and remittances can offset part of the merchandise deficit.",
        "This figure does not show how the balance was financed or isolate the effects of oil imports. Preliminary releases can be revised."),
    "fx": Guidance(
        "Read the rupee exchange rate", "The number of Indian rupees (INR) needed to buy one U.S. dollar (USD).",
        "Higher = weaker rupee against the dollar.",
        "If the quote rises, buying a dollar takes more rupees, so the rupee has depreciated against the dollar. If it falls, the rupee has appreciated against the dollar.",
        "The dollar quote matters for imports, exports and payments on dollar-denominated debt.",
        "This is a nominal bilateral rate. It does not adjust for inflation or measure the rupee against a trade-weighted basket."),
    "reserves": Guidance(
        "Understand foreign exchange reserves", "India’s total official foreign exchange reserves in U.S. dollar billions, including foreign currency assets, gold, and reserve assets at the International Monetary Fund (IMF).",
        "Changes include valuation effects as well as transactions.",
        "A rise means the total is worth more in dollars on the reported date. The dollar value can change with exchange rates and gold prices.",
        "Reserves provide external liquidity for foreign-currency payments and can help absorb market stress.",
        "Changes in the total do not identify the amount of central bank intervention. Valuation changes and other transactions also affect the total."),
}


@dataclass(frozen=True)
class Lesson:
    title: str
    keys: tuple[str, str]
    question: str
    explanation: str
    check: str
    options: tuple[str, ...]
    answer: str
    feedback: str


LESSONS = (
    Lesson("Growth and prices", ("gdp", "cpi"), "How can growth and inflation both slow while output and prices still rise?",
           "Read the two rates against their own year-ago values. A lower positive GDP rate describes slower expansion. A lower positive inflation rate describes slower increases in prices. The chart periods and statistical bases can differ.",
           "Hypothetical: Inflation falls from 6% to 4% year over year. What does the new rate say about prices?",
           ("Prices are higher than a year earlier", "Prices are lower than a year earlier", "Prices are unchanged from a year earlier"),
           "Prices are higher than a year earlier", "A 4% inflation rate puts the basket 4% above its year-ago level. The annual rate of increase has slowed."),
    Lesson("Policy and public finances", ("repo", "fiscal"), "Which figures show a policy setting, an outcome, and an estimate?",
           "The repo rate is an interest rate the Reserve Bank of India sets on a date. An actual deficit records the Union government’s annual outcome. An estimate shows an expected annual deficit.",
           "A fiscal deficit bar is hatched. What can you conclude about the figure?",
           ("It is an official estimate", "It is a final result", "It is the repo rate"),
           "It is an official estimate", "Hatching identifies a budget or revised estimate. Actual outcomes are shown as solid bars, and provisional accounts have dots."),
    Lesson("Energy and external balance", ("oil", "cab"), "How could dearer crude oil affect the current account?",
           "Higher oil prices can raise the import bill if volumes and other factors hold steady. Compare the monthly oil chart with the quarterly balance. Services, remittances and other trade flows can also move the balance. Moving together does not establish causality.",
           "If oil prices rise and the current account weakens, what can you infer from the two charts alone?",
           ("Oil explains the entire change", "The movements can coexist and other flows may matter", "The current account measures only oil imports"),
           "The movements can coexist and other flows may matter", "The current account includes goods, services, income and transfers. These charts have different reporting periods and cannot isolate oil’s contribution."),
    Lesson("Rupee and reserves", ("fx", "reserves"), "What does a higher dollar quote say about the rupee, and what can reserves tell us?",
           "The exchange rate counts rupees per dollar. A higher quote means a weaker rupee. Reserve changes can reflect transactions, gold prices and the dollar value of other currencies.",
           "Hypothetical: The exchange-rate quote rises from 80 to 88 rupees per dollar. Did the rupee strengthen or weaken against the dollar?",
           ("It strengthened", "It weakened", "It was unchanged"),
           "It weakened", "One dollar now requires more rupees, so the rupee depreciated against the dollar."),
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
    except (BadZipFile, ValueError, OSError, KeyError) as exc:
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
    return Feed(points, "Federal Reserve Board H.10 via FRED CSV. Daily dated rupees per U.S. dollar.")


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
    return Feed(points, "BIS SDMX CSV, RBI source. Daily dated settings from the RBI.")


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
PPAC_HINDI_MONTHS = {
    "अप्रैल": "April", "अप्रेल": "April", "मई": "May", "जून": "June", "जुलाई": "July", "अगस्त": "August",
    "सितंबर": "September", "सितम्बर": "September", "अक्टूबर": "October", "नवंबर": "November", "नवम्बर": "November",
    "दिसंबर": "December", "दिसम्बर": "December", "जनवरी": "January", "फरवरी": "February", "मार्च": "March",
}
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


def ppac_text(value: Any) -> str:
    # The Hindi workbook may insert joiners into otherwise identical month and series labels.
    return normal(value).replace("\u200d", "").replace("\u200c", "")


def ppac_pricing_cutoff(footnotes: str) -> date:
    dated_quote = re.search(r"as on\s+(\d{1,2}[.-]\d{1,2}[.-]\d{4})\s+is\s*\$|"
                            r"(\d{1,2}[.-]\d{1,2}[.-]\d{4})\s+को\s+क्रूड ऑयल इंडियन बास्केट\s*\$",
                            ppac_text(footnotes), re.I)
    if not dated_quote:
        raise SourceError("PPAC did not report a recognizable Indian Basket pricing cutoff")
    return parse_date(dated_quote[1] or dated_quote[2], ("%d.%m.%Y", "%d-%m-%Y"))


def parse_ppac_workbook(document: Document, publication: str) -> list[Observation]:
    rows = workbook_rows(document, "CRUDE PRICE (CURRENT)")
    first_rows = " ".join(ppac_text(cell) for row in rows[:8] for cell in row)
    title = r"Crude Oil FOB Price \(Indian Basket\)|कच्चे तेल की \(एफ\.ओ\.बी\) कीमत \(इंडियन बास्केट\)"
    if not re.search(title, first_rows, re.I) or not re.search(r"\$\s*/\s*(?:bbl\b|बैरल)", first_rows, re.I):
        raise SourceError("PPAC workbook does not identify the Indian Basket in USD per barrel")
    report_text = " ".join(ppac_text(cell) for row in rows for cell in row)
    as_of = ppac_pricing_cutoff(report_text)
    if stamp := re.search(r"Table Posted:\s*\((\d{1,2}\.\d{1,2}\.\d{4})\)", report_text, re.I):
        publication = parse_date(stamp[1], ("%d.%m.%Y",)).isoformat()
    for i, row in enumerate(rows):
        headers = [cell.strftime("%B") if isinstance(cell, (date, datetime)) else ppac_text(cell) for cell in row]
        labels = [PPAC_HINDI_MONTHS.get(label, label.title()) for label in headers]
        if all(month in labels for month in OIL_MONTHS):
            month_columns = [labels.index(month) for month in OIL_MONTHS]
            for data in rows[i + 1:i + 5]:
                if normal(data[0]) and re.fullmatch(r"20\d\d-\d{2,4}", normal(data[0])):
                    # Excel can omit trailing cells for months that have no observations yet.
                    prices = [data[column] if column < len(data) else None for column in month_columns]
                    return ppac_fiscal_points(fiscal_year_start(data[0]), prices, as_of, publication, document.url)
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
        current = ppac_fiscal_points(fiscal_year_start(row["title"]),
                                     [row.get(month.lower()) for month in OIL_MONTHS],
                                     ppac_pricing_cutoff(footnotes), release, PPAC_PRICE)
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


# Shared analysis window and chart observations

WINDOWS = ("1Y", "3Y", "5Y", "10Y", "All", "Custom")
ALL_KEYS = tuple(INDICATORS)
CORE_KEYS = tuple(key for key in ALL_KEYS if key not in {"fiscal", "oil"})
FISCAL_ACCOUNTS = {"Actual", "Provisional"}
NO_COMPARISON = "A comparable change cannot be calculated for this selection."
LEGACY_COLOR = "#596877"
BASELINE = "#64748B"


@dataclass(frozen=True)
class Window:
    start: date
    end: date
    as_of: date
    selection: str = ""

    def includes(self, day: date) -> bool:
        return self.start <= day <= self.end


@dataclass(frozen=True)
class Reading:
    observation: Observation
    period: str
    day: date
    partial: str = ""
    role: str = ""

    @property
    def status(self) -> str:
        return self.observation.status


@dataclass(frozen=True)
class Analysis:
    key: str
    window: Window
    frequency: str
    readings: list[Reading]
    native: list[Reading]
    headline: Reading | None
    latest_estimate: Reading | None
    carrying: tuple[Reading, ...]
    methods: tuple[str, ...]


def day_label(day: date) -> str:
    return f"{day:%b} {day.day}, {day:%Y}"


def period_label(key: str, day: date) -> str:
    if key in {"cab", "gdp"}:
        return f"{calendar.month_abbr[day.month - 2]}–{day:%b %Y}"
    if key == "fiscal":
        return f"FY {day.year - 1}–{day.year % 100:02}"
    if key in {"cpi", "oil"}:
        return f"{day:%b %Y}"
    return day_label(day)


def formatted(key: str, value: float, *, exact: bool = False) -> str:
    precision = INDICATORS[key].precision if key != "fx" or exact else 2
    number = f"{value:,.{precision}f}".replace("-", "−")
    if key == "fx":
        return "₹" + number
    if key == "oil":
        return "$" + number
    if key == "reserves":
        return "$" + number + "B"
    return number + "%"


def dashboard_range(preset: str, keys: tuple[str, ...], points: dict[str, list[Observation]],
                    as_of: date, custom: tuple[date, date] | None = None) -> Window:
    selection = f"{preset}-{len(keys)}"
    if preset == "Custom" and custom:
        return Window(*custom, as_of, f"{selection}-{custom[0]}-{custom[1]}")
    if preset == "All":
        dates = [date.fromisoformat(point.date) for key in keys for point in points[key]]
        return Window(min(dates, default=min(as_of, HISTORY_START)), max(dates, default=as_of), as_of, selection)
    year = as_of.year - int(preset[:-1])
    start = date(year, as_of.month, min(as_of.day, calendar.monthrange(year, as_of.month)[1]))
    return Window(start, as_of, as_of, selection)


def latest_point(key: str, readings: Iterable[Reading]) -> Reading | None:
    return max((reading for reading in readings if reading.status not in ESTIMATES
                and (key != "fiscal" or reading.status in FISCAL_ACCOUNTS)),
               key=lambda reading: reading.day, default=None)


def native_reading(key: str, point: Observation) -> Reading:
    day = date.fromisoformat(point.date)
    partial = f"Month to date through {day_label(day)}" if point.status in PARTIAL else ""
    return Reading(point, period_label(key, day), day, partial)


MONTHLY_SAMPLE = "Monthly last available observation"
REPO_STEPS = "Effective changes and dated settings"


def monthly_readings(key: str, native: list[Reading], window: Window) -> list[Reading]:
    latest = {(reading.day.year, reading.day.month): reading for reading in native}
    samples = []
    for (year, month), reading in latest.items():
        first, last = date(year, month, 1), month_end(year, month)
        partial = (window.start > first or min(window.end, window.as_of) < last
                   or (last - reading.day).days >= (7 if key == "reserves" else 5))
        cutoff = f"Partial month through {day_label(reading.day)}" if partial else ""
        samples.append(replace(reading, period=f"{reading.day:%b %Y}", partial=cutoff,
                               role="Last available observation"))
    return samples


def segment_repo(readings: list[Reading]) -> list[list[Reading]]:
    segments: list[list[Reading]] = []
    for reading in readings:
        if not segments or (reading.day - segments[-1][-1].day).days > 7:
            segments.append([])
        segments[-1].append(reading)
    return segments


def repo_readings(native: list[Reading], window: Window) -> tuple[list[Reading], tuple[Reading, ...]]:
    readings, carried = [], []
    for segment in segment_repo([reading for reading in native if reading.status not in ESTIMATES]):
        if segment[0].day > window.end or segment[-1].day < window.start:
            continue
        chosen = [reading for reading in segment if window.includes(reading.day)]
        if segment[0].day < window.start and (not chosen or chosen[0].day > window.start):
            earlier = [reading for reading in segment if reading.day < window.start]
            setting = earlier[-1]
            for prior in reversed(earlier):
                if prior.observation.value != setting.observation.value:
                    break
                setting = prior
            carried.append(replace(setting, day=window.start, period=day_label(window.start),
                                   role="Carried-in setting"))
            if not chosen and window.end > window.start:
                carried.append(replace(carried[-1], day=window.end, period=day_label(window.end)))
        endpoints = {reading.day for reading in chosen[:1] + chosen[-1:]}
        previous = None
        for reading in segment:
            if reading.day > window.end:
                break
            changed = previous is not None and reading.observation.value != previous.observation.value
            if window.includes(reading.day) and (changed or reading.day in endpoints):
                role = "Effective change" if changed else "Dated setting"
                readings.append(replace(reading, role=role))
            previous = reading
    return readings, tuple(carried)


def window_points(key: str, points: list[Observation], window: Window) -> Analysis:
    source = [native_reading(key, point) for point in sorted(points, key=lambda point: point.date)
              if date.fromisoformat(point.date) <= window.as_of or point.status in ESTIMATES]
    native = [reading for reading in source if window.includes(reading.day)]
    frequency = INDICATORS[key].display
    carrying: tuple[Reading, ...] = ()
    if key == "repo":
        readings, carrying = repo_readings(source, window)
        frequency = REPO_STEPS
    elif ((key == "fx" and (window.end - window.start).days > 92)
          or (key == "reserves" and (window.end - window.start).days > 730)):
        readings = monthly_readings(key, native, window)
        frequency = MONTHLY_SAMPLE
    else:
        readings = native
        if key == "fx":
            frequency = "Daily"
    methods = tuple(dict.fromkeys(reading.observation.methodology for reading in source
                                  if reading.observation.methodology))
    estimate = next((reading for reading in reversed(readings) if reading.status in ESTIMATES), None)
    return Analysis(key, window, frequency, readings, native, latest_point(key, readings), estimate, carrying, methods)


def compatible(first: Reading, second: Reading, key: str) -> bool:
    a, b = first.observation, second.observation
    reported = {"Published", "Provisional"}
    matching_status = a.status == b.status or (key in {"gdp", "cpi"} and {a.status, b.status} <= reported)
    return (not first.partial and not second.partial and matching_status and a.series == b.series
            and a.methodology == b.methodology
            and (key not in {"fx", "oil"} or a.original_units == b.original_units))


def compare_readings(analysis: Analysis) -> str:
    key, latest = analysis.key, analysis.headline
    if latest is None:
        return NO_COMPARISON
    prior = [reading for reading in analysis.readings if reading.day < latest.day]
    if key == "repo":
        changes = [reading for reading in prior if reading.observation.value != latest.observation.value]
        prior = changes or prior
    if not prior or not compatible(prior[-1], latest, key):
        return NO_COMPARISON
    previous = prior[-1]

    def named_period(reading: Reading) -> str:
        qualifier = " (provisional)" if reading.status == "Provisional" else ""
        return reading.period + qualifier

    value = latest.observation.value
    change = value - previous.observation.value
    unit, digits = {
        "repo": ("basis points", 2), "fx": ("INR per USD", 4), "oil": ("USD per barrel", 2),
        "reserves": ("USD billion", 3),
    }.get(key, ("percentage points", 2))
    amount = round(abs(change) * (100 if key == "repo" else 1), digits)
    amount_label = f"{amount:,.{digits}f}".rstrip("0").rstrip(".")
    if amount == 0:
        relative = "unchanged from"
    else:
        if amount == 1 and unit in {"percentage points", "basis points"}:
            unit = unit[:-1]
        relative = f"{amount_label} {unit} {'higher' if change > 0 else 'lower'} than"
    time_prep = "on" if analysis.frequency in {"Daily", "Weekly", REPO_STEPS} else "in"
    return (f"{INDICATORS[key].title} was {formatted(key, value, exact=True)} {time_prep} {named_period(latest)}, "
            f"{relative} {named_period(previous)}.")


def availability(source: dict) -> tuple[str, str]:
    if not source.get("observations"):
        return "Unavailable", "The app has no validated source observations. Check Data & sources for retrieval details."
    if source.get("error"):
        return "Cached", "The last source attempt failed. Showing the last validated data."
    return "Available", "Validated observations are available."


def freshness(key: str, latest: Reading | None, as_of: date) -> tuple[str, str]:
    if latest is None:
        return "Unknown", "No eligible release is available to assess."
    day = latest.day
    if key in {"cpi", "oil", "gdp", "cab"}:
        offset = 3 if key in {"gdp", "cab"} else 1 if latest.status not in PARTIAL else 0
        year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
        day = month_end(year, month + 1)
    due = day + timedelta(days=INDICATORS[key].lag)
    label = day_label(due)
    if as_of > due:
        return "Later release may exist", f"The latest eligible source period is {latest.period}. The usual release threshold was {label}."
    return "Within usual release lag", f"Latest eligible source period {latest.period}. Estimated next-release threshold {label}."


def target_periods(window: Window) -> list[tuple[date, date, str, date, date]]:
    return [(max(begin, window.start), min(stop, window.end + timedelta(days=1), window.as_of + timedelta(days=1)),
             url, begin, stop) for begin, stop, url in CPI_GAZETTES
            if begin <= min(window.end, window.as_of) and window.start < stop]


def chart_segments(readings: list[Reading], frequency: str) -> list[list[Reading]]:
    chunks: list[list[Reading]] = []
    gap = {"Quarterly": 105, "Weekly": 12, "Daily": 7}.get(frequency, 42)
    for reading in readings:
        previous = chunks[-1][-1] if chunks else None
        if (previous is None or reading.observation.methodology != previous.observation.methodology
                or (reading.day - previous.day).days > gap):
            chunks.append([])
        chunks[-1].append(reading)
    return chunks


def methodology_label(key: str, method: str) -> str:
    if key == "cpi" and "linked" in method:
        return "2024 base, linked history"
    return f"{method} base" if method else "Base not reported"


def chart(analysis: Analysis, context: str, *, detail: bool = False) -> go.Figure:
    key, window, frequency = analysis.key, analysis.window, analysis.frequency
    spec = INDICATORS[key]
    fig = go.Figure()
    data = analysis.readings

    def xy(readings: list[Reading]) -> dict:
        return {
            "x": [reading.day.isoformat() for reading in readings],
            "y": [reading.observation.value for reading in readings],
            "customdata": [[reading.period, formatted(key, reading.observation.value, exact=True), reading.status,
                            reading.observation.date, reading.partial, reading.role, reading.observation.methodology]
                           for reading in readings],
            "hovertemplate": ("<b>%{customdata[0]} · %{customdata[1]}</b><br>Source observation %{customdata[3]}"
                              "<br>%{customdata[2]} %{customdata[6]}<br>%{customdata[4]} %{customdata[5]}<extra></extra>"),
        }

    def line(readings: list[Reading], label: str, color: str, shape: str = "linear") -> None:
        fig.add_scatter(**xy(readings), name=label, mode="markers" if len(readings) == 1 else "lines",
                        connectgaps=False, line={"color": color, "width": 2.4, "shape": shape},
                        marker={"size": 7, "color": color})

    values = [reading.observation.value for reading in [*data, *analysis.carrying]]
    if key == "cpi":
        for left, right, *_ in target_periods(window):
            fig.add_shape(type="rect", x0=left.isoformat(), x1=right.isoformat(), y0=2, y1=6,
                          fillcolor="#FFF0D9", line_width=0, layer="below")
            fig.add_shape(type="line", x0=left.isoformat(), x1=right.isoformat(), y0=4, y1=4,
                          line={"color": AMBER, "width": 1.4, "dash": "dot"}, layer="below")
            values.extend([2, 6])
    if key in {"fiscal", "cab"}:
        categories = ([(("Actual",), NAVY, "", "Actual"), (("Provisional",), "#466795", ".", "Provisional"),
                       (ESTIMATES, "#F1D4AC", "/", "Estimate")]
                      if key == "fiscal" else [((), FOREST, "", "Surplus"), ((), AMBER, "", "Deficit"),
                                               ((), BASELINE, "", "Balance")])
        for statuses, color, pattern, name in categories:
            selected = [reading for reading in data if (reading.status in statuses if key == "fiscal"
                        else ("Surplus" if reading.observation.value > 0 else "Deficit"
                              if reading.observation.value < 0 else "Balance") == name)]
            if selected:
                trace = xy(selected)
                if key == "cab":
                    trace["hovertemplate"] = name + " · " + trace["hovertemplate"]
                fig.add_bar(**trace, name=name, width=(175 if key == "fiscal" else 57) * 86_400_000,
                            marker={"color": color, "line": {"color": AMBER if pattern == "/" else color, "width": 1},
                                    "pattern": {"shape": pattern, "fgcolor": AMBER if pattern == "/" else PAPER,
                                                "solidity": .24}})
    elif key == "repo":
        # A dense daily confirmation series can contain long gaps between effective changes.
        # Draw each bounded range separately using the selected native source dates.
        days = [reading.day for reading in data]
        source_segments = segment_repo(analysis.native)
        for source_segment in source_segments:
            first, last = source_segment[0].day, source_segment[-1].day
            points = [reading for reading in data if first <= reading.day <= last]
            carried = [reading for reading in analysis.carrying if reading.day < first
                       and (first - reading.day).days <= 7 and reading.day not in days]
            if points:
                line(carried[:1] + points, "Policy setting", spec.color, "hv")
        if not data and analysis.carrying:
            line(list(analysis.carrying), "Carried-in setting", spec.color, "hv")
        for reading in analysis.carrying[:1]:
            fig.add_scatter(**xy([reading]), mode="markers", name="Carried-in setting",
                            marker={"symbol": "circle-open", "size": 8, "color": spec.color})
    else:
        completed = [reading for reading in data if reading.status not in PARTIAL]
        for segment in chart_segments(completed, frequency):
            method = segment[0].observation.methodology
            is_legacy = analysis.methods and method != analysis.methods[-1]
            label = methodology_label(key, method) if key in {"gdp", "cpi"} else spec.title
            line(segment, label, LEGACY_COLOR if is_legacy else spec.color)
        partial = [reading for reading in data if reading.partial]
        if partial:
            fig.add_scatter(**xy(partial), name="Month to date" if key == "oil" else "Partial month",
                            mode="markers", marker={"symbol": "diamond-open", "size": 9, "color": spec.color})

    if key in {"cab", "gdp", "fiscal"}:
        fig.add_hline(y=0, line_color=BASELINE, line_width=1.5, layer="below")
        values.append(0)
    low, high = (min(values), max(values)) if values else (0, 1)
    pad = max((high - low) * .11, abs(high) * .007, .02)
    left, right = window.start, window.end
    if key in {"cab", "fiscal"}:
        # Keep full-width bars legible when an observation lands on an exact window boundary.
        pad_days = timedelta(days=94 if key == "fiscal" else 32)
        left -= pad_days
        right += pad_days
    if left == right:
        left, right = left - timedelta(days=1), right + timedelta(days=1)
    x_labels = {"type": "date", "range": [left.isoformat(), right.isoformat()], "nticks": 4,
                "showgrid": False, "tickformat": "%d %b" if (right - left).days < 110 else "%b %y",
                "showline": True, "linecolor": BASELINE, "automargin": True}
    if key == "fiscal" and data:
        ticks = data[::max(1, math.ceil(len(data) / 4))]
        x_labels.update(tickmode="array", tickvals=[reading.day.isoformat() for reading in ticks],
                        ticktext=[reading.period for reading in ticks], tickangle=0)
    scope = window.selection or f"{window.start}:{window.end}"
    revision = f"{context}:{key}:{scope}:{frequency}"
    fig.update_layout(height=355 if detail else 244, autosize=True, uirevision=revision, template="none",
                      margin={"l": 9, "r": 12, "t": 12, "b": 17}, showlegend=False, barmode="overlay",
                      paper_bgcolor=PAPER, plot_bgcolor=PAPER, dragmode="zoom" if detail else False,
                      font={"family": "system-ui, sans-serif", "size": 12, "color": MUTED},
                      hoverlabel={"bgcolor": PAPER, "bordercolor": BASELINE, "font_color": INK},
                      xaxis={**x_labels, "fixedrange": not detail},
                      yaxis={"range": [low - pad, high + pad], "nticks": 5, "showgrid": True, "gridcolor": GRID,
                             "zeroline": False, "fixedrange": not detail, "automargin": True,
                             "ticksuffix": "%" if "%" in spec.units else "",
                             "labelalias": {"0%": "0% balance"} if key == "cab" else {}})
    return fig


def data_rows(analysis: Analysis, readings: list[Reading], *, native: bool = False) -> list[dict]:
    key, spec = analysis.key, INDICATORS[analysis.key]
    return [{"Period": reading.period, "Value": reading.observation.value, "Unit": spec.units,
             "Status": reading.status, "Source observation date": reading.observation.date,
             "Partial period": reading.partial, "Display note": reading.role, "Indicator": spec.title,
             "Native frequency": spec.frequency, "Display frequency": spec.frequency if native else analysis.frequency,
             "Source": reading.observation.source_url, "Source agency": spec.agency,
             "Statistical base or method": reading.observation.methodology,
             "Publication date": reading.observation.publication, "Original value": reading.observation.original_value,
             "Original unit": reading.observation.original_units, "Series": reading.observation.series,
             "Transformation": reading.observation.method, "Retrieved at (UTC)": reading.observation.retrieved_at}
            for reading in readings]


# Streamlit dashboard components

NAV_ITEMS = ("Overview", "Learn", "Data & sources")
COVERAGE = ("All 8 indicators", "6 core indicators")
RANGE_LABELS = {"1Y": "Last year", "3Y": "Last 3 years", "5Y": "Last 5 years", "10Y": "Last 10 years",
                "All": "All available dates", "Custom": "Custom dates"}
CHART_ROWS = "Selected chart observations"
NATIVE_ROWS = "Selected native observations"
FULL_ROWS = "All source observations"
PLOT_CONFIG = {"displayModeBar": False, "responsive": True, "scrollZoom": False}


def utc_label(value: str) -> str:
    if not value:
        return "Not recorded"
    moment = datetime.fromisoformat(value).astimezone(UTC)
    return moment.strftime("%d %b %Y, %H:%M:%S UTC")


def link(label: str, url: str) -> str:
    if urlsplit(url).scheme != "https":
        return escape(label)
    return f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(label)}</a>'


def source_link(key: str, reading: Reading | None = None) -> str:
    spec = INDICATORS[key]
    return link(spec.label, reading.observation.source_url if reading is not None else spec.url)


def chart_encoding(st: Any, analysis: Analysis) -> None:
    key = analysis.key
    spec = INDICATORS[key]
    keys = []
    paragraphs = [GUIDANCE[key].chart_note]
    if key in {"gdp", "cpi"}:
        in_range = dict.fromkeys(reading.observation.methodology for reading in analysis.readings)
        for method in in_range:
            older = bool(analysis.methods and method != analysis.methods[-1])
            label = methodology_label(key, method)
            if len(analysis.methods) > 1:
                label += " (gray)" if older else " (current)"
            keys.append((label, LEGACY_COLOR if older else spec.color, ""))
        if len(in_range) > 1:
            paragraphs.append("Separate lines mark a change in statistical base or methodology.")
    if key == "cpi":
        periods = target_periods(analysis.window)
        if periods:
            keys.append(("4% policy target", AMBER, "dotted"))
            notifications = ", ".join(link(f"{begin:%b %Y}–{(stop - timedelta(days=1)):%b %Y}", url)
                                      for _, _, url, begin, stop in periods)
            official = link("RBI policy framework", "https://www.rbi.org.in/scripts/FS_Overview.aspx?fn=2752")
            paragraphs.append("Shading shows the 2%–6% tolerance band during the notified periods. "
                              f"Official periods {notifications}. {official}.")
        elif analysis.readings:
            paragraphs.append("There is no notified policy band for the dates shown.")
    if key == "repo" and analysis.carrying:
        keys.append(("Carried-in setting", NAVY, "ring"))
        actual = day_label(date.fromisoformat(analysis.carrying[0].observation.date))
        paragraphs.append(f"The opening marker carries forward the setting recorded on {actual}.")
    if key == "fiscal":
        keys.extend([("Actual", NAVY, "box"), ("Provisional", "#466795", "box dots"),
                     ("Estimate", AMBER, "box hatch")])
    elif key == "cab":
        keys.extend([("Surplus (+)", FOREST, "box"), ("Deficit (−)", AMBER, "box")])
    elif key == "oil" and any(reading.partial for reading in analysis.readings):
        keys.append(("Month to date", AMBER, "diamond"))
    elif analysis.frequency == MONTHLY_SAMPLE and any(reading.partial for reading in analysis.readings):
        keys.append(("Partial month", spec.color, "diamond"))
    cutoffs = [f"{reading.period} · {reading.partial}" for reading in analysis.readings
               if reading.partial and reading != analysis.headline]
    paragraphs.extend(escape(cutoff) + "." for cutoff in cutoffs[:2])
    items = "".join(f'<span class="im-legend-item"><span aria-hidden="true" class="im-key {style}" '
                    f'style="--swatch:{color}"></span>{escape(label)}</span>' for label, color, style in keys)
    st.html(f'<div class="im-legend" aria-label="Chart legend">{items}</div>'
            f'<p class="im-caveat">{" ".join(paragraphs)}</p>')


def render_reading(st: Any, analysis: Analysis, *, show_source: bool = False) -> None:
    key, latest = analysis.key, analysis.headline
    spec = INDICATORS[key]
    if latest is None:
        text = "No actual or provisional result in this period" if key == "fiscal" else "No observations in this period"
        value = f'<div class="im-value im-value-empty">{text}</div>'
    else:
        unit = {"gdp": "year over year", "cpi": "year over year", "repo": "per year", "fiscal": "of GDP",
                "oil": "USD per barrel", "cab": "of GDP", "fx": "INR per USD", "reserves": "USD billions"}[key]
        label = formatted(key, latest.observation.value, exact=key == "fx")
        status = latest.status
        if key == "cab":
            status += " deficit" if latest.observation.value < 0 else " surplus" if latest.observation.value > 0 else " · balance"
        metadata = [latest.period, status]
        if analysis.frequency == MONTHLY_SAMPLE and not latest.partial:
            metadata.append(f"Observed {day_label(latest.day)}")
        if latest.partial:
            metadata.append(latest.partial)
        value = (f'<div class="im-value">{escape(label)} <span class="im-unit">{escape(unit)}</span></div>'
                 f'<div class="im-meta">{escape(" · ".join(metadata))}</div>')
    estimate = analysis.latest_estimate
    if key == "fiscal" and estimate:
        value += (f'<div class="im-meta im-minor"><strong>Latest estimate in period</strong> · '
                  f'{formatted(key, estimate.observation.value)} of GDP · {escape(estimate.period)} · {escape(estimate.status)}</div>')
    if show_source:
        value += f'<div class="im-meta im-minor">Source · {source_link(key, latest or estimate)}</div>'
    st.html(value)


def checked_reference(key: str, state: dict) -> dict | None:
    return next((row for row in state.get("verification", []) if row["indicator"] == key), None)


def reference_status(row: dict | None) -> tuple[str, str]:
    if row and row["result"] == "Pass":
        return "Reference matched", "One dated observation matched its official reference within the published precision."
    if row and row["result"] == "Fail":
        return "Reference differs", "The dated app value differs from its official reference beyond the stated tolerance."
    if row and row.get("error"):
        return "Reference check incomplete", "The separate official reference could not be retrieved. Rerun reference checks in Data & sources."
    if row:
        return "Reference check incomplete", "The corresponding app observation or official value is unavailable. Rerun reference checks in Data & sources."
    return "Reference check pending", "No independent result has been recorded. Run reference checks in Data & sources."


DETAIL_PLOT_JS = r"""
const viewports = new Map();
export default function({ parentElement, data }) {
  const wrapper = parentElement.querySelector('.im-detail-plot');
  const plot = wrapper.querySelector('.im-plot');
  const controls = wrapper.querySelectorAll('button');
  const { name, title, figure } = data;
  const original = figure.layout;
  const layout = { ...original, xaxis: { ...original.xaxis }, yaxis: { ...original.yaxis } };
  const saved = viewports.get(name);
  if (saved?.revision === layout.uirevision) {
    layout.xaxis.range = saved.x;
    layout.yaxis.range = saved.y;
  } else {
    viewports.delete(name);
  }
  plot.setAttribute('aria-label', `${title} chart. Read the description and data table below.`);
  if (plot.rememberViewport) plot.removeListener('plotly_relayout', plot.rememberViewport);
  let mounted = true;
  function rememberViewport(event) {
    if (!Object.keys(event).some(key => /^[xy]axis\.(range|autorange)/.test(key))) return;
    viewports.set(name, { revision: original.uirevision, x: [...plot.layout.xaxis.range], y: [...plot.layout.yaxis.range] });
  }
  const redraw = () => Plotly.react(plot, figure.data, layout, { displayModeBar: false, scrollZoom: false, responsive: true });
  redraw().then(() => {
    if (!mounted) return;
    plot.rememberViewport = rememberViewport;
    plot.on('plotly_relayout', rememberViewport);
    controls.forEach(button => { button.disabled = false; });
  }).catch(() => {
    plot.textContent = 'The chart could not be displayed. Use the description and table below.';
  });
  function zoom(factor) {
    const range = plot.layout?.xaxis?.range;
    if (!range) return;
    const [start, end] = range.map(day => Date.parse(day.replace(' ', 'T') + (day.includes(' ') ? 'Z' : '')));
    const middle = (start + end) / 2;
    const radius = Math.max(3600000, (end - start) * factor / 2);
    const bounds = original.xaxis.range.map(day => Date.parse(day));
    const next = [Math.max(bounds[0], middle - radius), Math.min(bounds[1], middle + radius)];
    if (next[1] > next[0]) Plotly.relayout(plot, { 'xaxis.range': next.map(day => new Date(day).toISOString()) });
  }
  controls[0].onclick = () => zoom(0.6);
  controls[1].onclick = () => zoom(1 / 0.6);
  controls[2].onclick = () => {
    Plotly.relayout(plot, { 'xaxis.range': original.xaxis.range, 'yaxis.range': original.yaxis.range })
      .then(() => viewports.delete(name));
  };
  return () => { mounted = false; };
}
"""


def detail_plot(st: Any, figure: go.Figure, key: str) -> None:
    from plotly.offline import get_plotlyjs

    @st.cache_resource(show_spinner=False)
    def component() -> Callable:
        # Use the Plotly bundle from the pinned package. The browser keeps the viewport locally.
        bundle = "const Plotly = (() => { const module = { exports: {} };\n" + get_plotlyjs() + "\nreturn module.exports; })();\n"
        return st.components.v2.component(
            "india_macro_detail_chart", isolate_styles=False, js=bundle + DETAIL_PLOT_JS,
            html="""<div class="im-detail-plot"><div class="im-plot" role="img"></div>
                    <div class="im-zoom-controls" role="group" aria-label="Chart zoom">
                    <button type="button" disabled>Zoom in</button><button type="button" disabled>Zoom out</button>
                    <button type="button" disabled>Reset chart zoom</button></div></div>""",
            css=""".im-zoom-controls { display: flex; flex-wrap: wrap; gap: .45rem; }
                   .im-zoom-controls button { background: white; color: #17243b; border: 1px solid #64748b;
                     border-radius: .4rem; padding: .45rem .65rem; cursor: pointer; }
                   .im-plot { min-height: 355px; width: 100%; }
                   .im-plot .svg-container { max-width: 100%; }""",
        )

    component()(key=f"detail-plot-{key}", data={"name": key, "title": INDICATORS[key].title,
                                                "figure": json.loads(figure.to_json())})


def render_chart(st: Any, analysis: Analysis, context: str, *, detail: bool = False) -> None:
    if analysis.readings or analysis.carrying:
        figure = chart(analysis, context, detail=detail)
        if detail:
            detail_plot(st, figure, analysis.key)
            if analysis.readings:
                first, last = analysis.readings[0], analysis.readings[-1]
                if len(analysis.readings) > 1:
                    st.caption(f"The chart shows {len(analysis.readings):,} observations, from {first.period} through {last.period}.")
                else:
                    st.caption(f"The chart shows one observation for {first.period}.")
        else:
            st.plotly_chart(figure, key=str(figure.layout.uirevision), config=PLOT_CONFIG, theme=None, width="stretch")
    else:
        st.info("Choose a wider date range or check source coverage under Data & sources.")
    chart_encoding(st, analysis)


def source_frequency(analysis: Analysis) -> str:
    native = INDICATORS[analysis.key].frequency
    return f"{native} source" + (f" · {analysis.frequency}" if native != analysis.frequency else "")


def open_indicator(st: Any, key: str, context: str) -> None:
    st.session_state["selected-indicator"] = key
    st.session_state["detail-origin"] = "Learn" if context == "learn" else "Overview"


def render_card(st: Any, analysis: Analysis, state: dict, context: str) -> None:
    key = analysis.key
    spec, guidance = INDICATORS[key], GUIDANCE[key]
    with st.container(key=f"indicator-{context}-{key}", border=True, gap="small"):
        st.markdown(f"### {spec.title}")
        st.write(guidance.definition)
        render_reading(st, analysis)
        st.write(compare_readings(analysis))
        render_chart(st, analysis, context)
        source = state["sources"].get(key, {})
        status, reason = availability(source)
        ref_status, _ = reference_status(checked_reference(key, state))
        mark = "im-emphasis" if status != "Available" else ""
        st.html(f'<div class="im-status">{source_link(key, analysis.headline or analysis.latest_estimate)} · '
                f'{escape(source_frequency(analysis))}<br><strong class="{mark}">{status}</strong> · {ref_status}'
                f'{"<br>" + escape(reason) if status != "Available" else ""}</div>')
        st.button(guidance.action, key=f"open-{context}-{key}", on_click=open_indicator, args=(st, key, context))


def render_cards(st: Any, keys: tuple[str, ...], analyses: dict[str, Analysis], state: dict, context: str) -> None:
    if len(keys) == 1:
        render_card(st, analyses[keys[0]], state, context)
        return
    with st.container(key=f"card-grid-{context}-{keys[0]}"):
        for column, key in zip(st.columns(2, gap="medium"), keys, strict=True):
            with column:
                render_card(st, analyses[key], state, context)


def reading_table(st: Any, rows: list[dict], label: str, key: str, *, combined: bool = False) -> None:
    if not rows:
        st.caption("There are no observations to display or download in this scope.")
        return
    headers = ["Period", "Value", "Unit", "Status", "Source observation date", "Partial period", "Display note"]
    if combined:
        headers.insert(4, "Indicator")
    headers.append("Source")
    rows = sorted(rows, key=lambda row: row["Source observation date"], reverse=True)
    page_size = 12
    pages = math.ceil(len(rows) / page_size)
    page = (st.number_input("Table page", min_value=1, max_value=pages, step=1, value=1, key=f"page-{key}")
            if pages > 1 else 1)
    first = (page - 1) * page_size
    visible = rows[first:first + page_size]
    columns = "".join(f'<th scope="col">{column}</th>' for column in headers)
    body = []
    for row in visible:
        cells = []
        for column in headers:
            value = row[column]
            cell = (link("Source record", value) if column == "Source" else f"{value:,.6f}".rstrip("0").rstrip(".")
                    if column == "Value" else escape(value or "—"))
            cells.append(f"<td>{cell}</td>")
        body.append(f'<tr>{"".join(cells)}</tr>')
    caption = f"{label} · rows {first + 1}–{first + len(visible)} of {len(rows):,}"
    st.html(f'<div class="im-table-scroll" tabindex="0" role="region" aria-label="{escape(label)} table">'
            f'<table class="im-table"><caption>{escape(caption)}</caption><thead><tr>{columns}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def observation_scope(st: Any, analyses: list[Analysis], points: dict[str, list[Observation]], key: str) -> None:
    choices = (CHART_ROWS, NATIVE_ROWS, FULL_ROWS) if any(view.native != view.readings for view in analyses) else (CHART_ROWS, FULL_ROWS)
    scope = st.radio("Table and CSV scope", choices, key=f"table-scope-{key}")
    rows = []
    for view in analyses:
        readings = (view.readings if scope == CHART_ROWS else view.native if scope == NATIVE_ROWS
                    else [native_reading(view.key, point) for point in points[view.key]])
        rows.extend(data_rows(view, readings, native=scope != CHART_ROWS))
    if scope == CHART_ROWS:
        note = " A carried-in repo setting is a chart annotation." if any(view.carrying for view in analyses) else ""
        st.caption("The table and CSV use the observations plotted for the selected period." + note)
    elif scope == NATIVE_ROWS:
        st.caption("The table and CSV use all dated source observations within the selected period.")
    else:
        st.caption("The table and CSV use the complete retained native source history for the indicators shown.")
    if rows:
        name = INDICATORS[key].title if key in INDICATORS else "Combined indicator data"
        st.download_button(f"Download {name.lower()} CSV", csv_text(rows), f"india-{key}-{scope.lower().replace(' ', '-')}.csv",
                           "text/csv", on_click="ignore", key=f"csv-{key}")
    reading_table(st, rows, scope, f"{key}-{scope}", combined=key == "combined")


def display_reference(st: Any, key: str, row: dict | None) -> None:
    label, reason = reference_status(row)
    st.markdown(f"**{label}.** {reason}")
    if not row:
        return
    st.caption(f"Reference period {period_label(key, date.fromisoformat(row['reference_period']))} · "
               f"Source check {utc_label(row.get('checked_at', ''))} · "
               f"Cache comparison {utc_label(row.get('compared_at', ''))}")
    st.html(link("Open the independent official reference", row["source_url"]))
    if row.get("error"):
        st.caption(row["error"])


def inspect_indicator(st: Any, analysis: Analysis, state: dict, points: dict[str, list[Observation]], page: str) -> None:
    key = analysis.key
    spec, guidance = INDICATORS[key], GUIDANCE[key]
    with st.container(key="detail"):
        st.button("Back to lesson" if page == "Learn" else "Back to overview", key="close-detail", on_click=st.session_state.update,
                  args=({"selected-indicator": None},))
        st.markdown(f"## {spec.title}")
        st.write(guidance.definition)
        render_reading(st, analysis, show_source=True)
        st.caption(source_frequency(analysis))
        render_chart(st, analysis, "detail", detail=True)
        st.markdown("### What changed")
        st.write(compare_readings(analysis))
        st.markdown("### How to read it")
        st.write(guidance.reading)
        st.markdown("### Why it matters for India")
        st.write(guidance.importance)
        st.markdown("### What it cannot tell us")
        st.write(guidance.limitation)
        details = st.expander("Data, method and verification", key=f"details-{key}", on_change="rerun")
        if details.open:
            with details:
                observation_scope(st, [analysis], points, key)
                source = state["sources"].get(key, {})
                status, availability_reason = availability(source)
                latest = latest_point(key, [native_reading(key, point) for point in points[key]])
                fresh, freshness_reason = freshness(key, latest, analysis.window.as_of)
                st.markdown(f"**{status}.** {availability_reason}  \n**{fresh}.** {freshness_reason}")
                st.caption(f"Last attempted {utc_label(source.get('last_attempt', ''))}. "
                           f"Last successful retrieval {utc_label(source.get('last_success', ''))}.")
                st.write(source.get("method") or spec.series)
                for note in [source.get("error"), *source.get("warnings", [])]:
                    if note:
                        st.caption(note)
                display_reference(st, key, checked_reference(key, state))


def quiz(st: Any, lesson: Lesson, step: int) -> None:
    st.markdown("### Understanding check")
    state, widget = f"quiz-{step}", f"answer-{step}"
    saved = st.session_state.setdefault(state, {"answer": None, "submitted": False, "skipped": False})

    def select() -> None:
        st.session_state[state] = {"answer": st.session_state[widget], "submitted": False, "skipped": False}

    def reset() -> None:
        st.session_state[widget] = None
        st.session_state[state] = {"answer": None, "submitted": False, "skipped": False}

    def finish(skip: bool) -> None:
        st.session_state[state] = {**saved, "submitted": not skip, "skipped": skip}

    if widget not in st.session_state:
        st.session_state[widget] = saved["answer"]
    with st.container(key=f"learning-check-{step}", border=True):
        st.radio(lesson.check, lesson.options, index=None, key=widget, on_change=select,
                 disabled=saved["submitted"] or saved["skipped"])
        if saved["submitted"]:
            message = f'{"Correct." if saved["answer"] == lesson.answer else "That choice misses what the chart measures."} {lesson.feedback}'
            st.success(message) if saved["answer"] == lesson.answer else st.info(message)
        elif saved["skipped"]:
            st.caption("Check skipped. Continue when ready or try again here.")
        with st.container(horizontal=True):
            if saved["submitted"] or saved["skipped"]:
                st.button("Try again", key=f"retry-{step}", on_click=reset)
            else:
                st.button("Check answer", key=f"check-{step}", on_click=finish, args=(False,),
                          disabled=saved["answer"] is None, type="primary")
                st.button("Skip", key=f"skip-{step}", on_click=finish, args=(True,))


def render_learn(st: Any, analyses: dict[str, Analysis], state: dict, scope: tuple[str, ...]) -> None:
    step = st.session_state.setdefault("lesson-step", 0)
    lesson = LESSONS[step]
    with st.container(key="learn"):
        st.markdown("## Read this dashboard in four steps.")
        st.caption(f"Step {step + 1} of {len(LESSONS)}")
        with st.container(horizontal=True):
            st.button("Back", key="lesson-back", disabled=step == 0, on_click=st.session_state.update,
                      args=({"lesson-step": step - 1},))
            st.button("Next", key="lesson-next", disabled=step == len(LESSONS) - 1, on_click=st.session_state.update,
                      args=({"lesson-step": step + 1},))
            st.button("Return to overview", key="lesson-overview", on_click=st.session_state.update,
                      args=({"dashboard-page": "Overview", "selected-indicator": None},))
        st.markdown(f"### {lesson.title}")
        st.markdown(f"**{lesson.question}**")
        st.write(lesson.explanation)
        extra = next((key for key in lesson.keys if key not in scope), None)
        if extra:
            st.caption(f"This lesson includes {INDICATORS[extra].title.lower()}. The Overview still shows six indicators.")
        render_cards(st, lesson.keys, analyses, state, "learn")
        quiz(st, lesson, step)


def refresh_summary(events: list[dict]) -> list[dict]:
    return [{"Completed (UTC)": utc_label(event["completed_at"]), "Trigger": event["trigger"],
             "Outcome": event["status"], "Updated or revised": sum(row["outcome"] in {"Updated", "Revised"}
                                                                   for row in event["sources"]),
             "Unchanged": sum(row["outcome"] == "Unchanged" for row in event["sources"]),
             "Failed": len(event["failed"]), "Last complete (UTC)": utc_label(event["last_complete"])}
            for event in reversed(events)]


def run_reference_checks(store: Store) -> dict:
    with store.lock.acquire(timeout=0):
        state, etag = store.read()
        lease = state.get("lease")
        if lease and elapsed_seconds(lease["started_at"]) < 900:
            raise Timeout(str(store.path))
        if store.bucket:
            state["lease"] = {"id": str(uuid.uuid4()), "started_at": now().isoformat()}
            etag = store.write(state, etag)
        try:
            state["verification"] = verify_observations(state)
        finally:
            state.pop("lease", None)
            store.write(state, etag)
        return state


def audit_table(st: Any, state: dict) -> None:
    events = state["events"]
    checks = state.get("verification", [])
    if checks:
        verification = st.expander("Reference observations, publication vintages and tolerances",
                                   key="verification-audit", on_change="rerun")
        if verification.open:
            with verification:
                st.dataframe(pd.DataFrame(checks), hide_index=True, width="stretch",
                             column_config={"source_url": st.column_config.LinkColumn("Reference source", display_text="Open release")})
                st.download_button("Download verification checks CSV", csv_text(checks), "india-macro-verification.csv",
                                   "text/csv", on_click="ignore")
    st.markdown("### Refresh history")
    if events:
        st.dataframe(pd.DataFrame(refresh_summary(events)), hide_index=True, width="stretch")
        latest_events = {event["refresh_id"]: event for event in reversed(events)}
        selection = st.selectbox("Refresh event to inspect", options=list(latest_events), key="audit-event",
                                 format_func=lambda event_id: f"{utc_label(latest_events[event_id]['completed_at'])} · "
                                                             f"{latest_events[event_id]['trigger']} · {event_id[:8]}")
        details = st.expander("Per-source records for this event", key="event-audit", on_change="rerun")
        if details.open:
            with details:
                st.dataframe(pd.DataFrame(latest_events[selection]["sources"]), hide_index=True, width="stretch")
        st.download_button("Download refresh history with per-source records CSV", csv_text(refresh_log_rows(events)),
                           "india-macro-refresh.csv", "text/csv", on_click="ignore")
    else:
        st.caption("Refresh events appear after the first source check.")
    if state["revisions"]:
        st.download_button("Download recorded revisions CSV", csv_text(state["revisions"]),
                           "india-macro-revisions.csv", "text/csv", on_click="ignore")


def provenance(st: Any, state: dict, store: Store, interval: int, window: Window,
               points: dict[str, list[Observation]], keys: tuple[str, ...], demo: bool) -> None:
    st.markdown("## Data & sources")
    st.write("Availability describes what the app can display. Release freshness follows each series’ typical reporting lag. "
             "Reference checks compare specific dated observations with separate official releases.")
    with st.container(horizontal=True):
        manual = st.button("Refresh official data", key="manual-refresh")
        verify = st.button("Rerun reference checks", key="manual-verification")
    if manual or verify:
        try:
            with st.spinner("Checking the official publications…"):
                if verify:
                    current = run_reference_checks(store)
                else:
                    current, event = refresh(store, "Manual", interval, force=True, verify=not state.get("verification"))
                    if not event:
                        st.info("A source check ran within the last 60 seconds or is in progress.")
                if observe_snapshot(st, current):
                    st.rerun()
        except Timeout:
            st.info("A source check is already running. Try again after it finishes.")
        except Exception as exc:
            st.warning(f"The check could not update storage ({type(exc).__name__}).")
    checks = state.get("verification", [])
    passes = sum(row["result"] == "Pass" for row in checks)
    st.markdown(f"**{passes} of {len(REFERENCES)} dated reference observations passed.** "
                "Coverage is one designated observation per series.")
    st.caption("A source check contacts the reference publisher. A cache comparison can reuse that checked value after a data refresh.")
    table = []
    for key, spec in INDICATORS.items():
        source = state["sources"].get(key, {})
        latest = latest_point(key, [native_reading(key, point) for point in points[key]])
        label, message = availability(source)
        release, freshness_message = freshness(key, latest, window.as_of)
        row = checked_reference(key, state)
        ref_label, ref_message = reference_status(row)
        table.append({"Indicator": spec.title, "Availability": label, "Release freshness": release, "Reference check": ref_label,
                      "Official source": spec.url, "Why this status": " ".join((message, freshness_message, ref_message)),
                      "Source frequency": spec.frequency, "Latest source period": latest.period if latest else "—",
                      "Last successful retrieval (UTC)": utc_label(source.get("last_success", "")),
                      "Reference period": row["reference_period"] if row else "—",
                      "Reference source checked (UTC)": utc_label(row.get("checked_at", "") if row else ""),
                      "Cached value compared (UTC)": utc_label(row.get("compared_at", "") if row else "")})
    st.dataframe(pd.DataFrame(table), hide_index=True, width="stretch",
                 column_config={"Official source": st.column_config.LinkColumn("Official source", display_text="Open source")})
    sources = st.expander("Official source methods and retrieval diagnostics", key="source-methods", on_change="rerun")
    if sources.open:
        with sources:
            for key, spec in INDICATORS.items():
                source = state["sources"].get(key, {})
                st.markdown(f"#### {spec.title}")
                st.html(f"{source_link(key)} · {escape(source.get('method') or spec.series)}")
                for note in [source.get("error"), *source.get("warnings", [])]:
                    if note:
                        st.caption(note)
    st.markdown("### Observations and downloads")
    observation_scope(st, [window_points(key, points[key], window) for key in keys], points, "combined")
    audit_table(st, state)
    from platform import python_version

    st.markdown("### Refresh settings")
    st.toggle("Automatic refresh demonstration", value=demo, key="refresh-demo",
              help="Temporarily check sources more frequently while this page is active.",
              on_change=lambda: st.session_state.update({"demonstration-enabled": st.session_state["refresh-demo"]}))
    st.caption(f"Python {python_version()} · Active-session source interval {interval:,} seconds. "
               "A separate scheduler can refresh a shared store while the page is closed.")


def snapshot_version(state: dict) -> str:
    reference = max((row.get("compared_at", "") for row in state.get("verification", [])), default="")
    return max(state.get("last_attempt", ""), reference)


def observe_snapshot(st: Any, current: dict) -> bool:
    """Keep the newest stored snapshot separately from the snapshot being read."""
    session = st.session_state
    if snapshot_version(current) <= snapshot_version(session["latest-snapshot"]):
        return False
    session["latest-snapshot"] = current
    if session.get("pause-snapshots"):
        return False
    session["visible-snapshot"] = current
    return True


class AutomaticRefresh:
    """One background source refresh at a time per shared store in this process."""

    def __init__(self) -> None:
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="macro-refresh")
        self.lock = threading.Lock()
        self.job = None

    def submit(self, store: Store, trigger: str, interval: int, verify: bool) -> None:
        with self.lock:
            if self.job is None or self.job.done():
                self.job = self.executor.submit(refresh, store, trigger, interval, verify=verify)

    def result(self) -> tuple[dict | None, str]:
        job = self.job
        if job is None or not job.done():
            return None, ""
        try:
            state, _ = job.result()
            return state, ""
        except Timeout:
            return None, ""
        except Exception as exc:
            return None, f"Automatic refresh could not update storage ({type(exc).__name__})."


def refresh_controls(st: Any, store: Store, worker: AutomaticRefresh, interval: int, demo: bool) -> None:
    first_render = True

    @st.fragment(run_every=5)
    def heartbeat() -> None:
        nonlocal first_render
        session = st.session_state
        error = ""
        if not first_render:
            current, error = worker.result()
            if current and observe_snapshot(st, current):
                st.rerun()
            if time.monotonic() - session.get("store-polled-at", 0.0) >= MIN_DEMO_INTERVAL:
                session["store-polled-at"] = time.monotonic()
                try:
                    current, _ = store.read()
                    if observe_snapshot(st, current):
                        st.rerun()
                    if elapsed_seconds(current.get("last_attempt", "")) >= interval:
                        worker.submit(store, "Automatic", interval, verify=not current.get("verification"))
                except Exception as exc:
                    error = f"Automatic refresh could not reach storage ({type(exc).__name__})."
        first_render = False
        displayed, newest = session["visible-snapshot"], session["latest-snapshot"]
        pending = snapshot_version(displayed) < snapshot_version(newest)

        def apply_newer() -> None:
            session["visible-snapshot"] = session["latest-snapshot"]

        st.caption(f"Displayed source refresh attempt {utc_label(displayed.get('last_attempt', ''))} · "
                   f"Last complete refresh {utc_label(displayed.get('last_complete', ''))}")
        with st.container(horizontal=True, vertical_alignment="center"):
            paused = st.toggle("Pause visible updates", key="pause-snapshots",
                               help="Source checks continue in the background. Keep the displayed figures fixed while you read.")
            if not paused and pending:
                apply_newer()
                st.rerun()
            if pending:
                if st.button("Apply newer data", key="apply-snapshot"):
                    apply_newer()
                    st.rerun()
        if pending:
            st.caption(f"Newer snapshot available from {utc_label(snapshot_version(newest))}.")
        if demo:
            st.caption(f"Refresh demonstration is active. Sources are eligible for checking every {interval:,} seconds.")
        if error:
            st.caption(error)

    heartbeat()


def selected_dates(st: Any, points: dict[str, list[Observation]], keys: tuple[str, ...], preset: str, as_of: date) -> Window | None:
    if preset != "Custom":
        return dashboard_range(preset, keys, points, as_of)
    all_range = dashboard_range("All", ALL_KEYS, points, as_of)
    default = dashboard_range("5Y", keys, points, as_of)
    lower = min(date(1980, 1, 1), all_range.start)
    upper = max(as_of, all_range.end)
    selection = st.date_input("Start and end date", key="custom-dates", min_value=lower, max_value=upper,
                              value=st.session_state.get("saved-custom-dates", (default.start, default.end)),
                              format="YYYY-MM-DD", help="Dates are inclusive. Published observation dates determine what falls in this range.")
    st.session_state["saved-custom-dates"] = selection
    if len(selection) != 2:
        st.info("Choose both a start date and an end date to view observations.")
        return None
    return dashboard_range(preset, keys, points, as_of, selection)


def render_dashboard(st: Any, state: dict, store: Store, worker: AutomaticRefresh, *, interval: int, demo: bool) -> None:
    points = {key: prior_points(state["sources"].get(key, {})) for key in ALL_KEYS}
    as_of = today()
    with st.container(key="workspace"):
        st.html('<div class="im-brand"><span class="im-brand-mark" aria-hidden="true">🇮🇳</span>'
                'INDIA / MACRO INTELLIGENCE</div>')
        st.html('<header class="im-intro"><div class="im-kicker">Emerging markets / India</div>'
                '<h1>Economic resilience</h1><p>Can India sustain rapid growth while maintaining '
                'monetary and external financial stability?</p></header>')
        period_intro = st.empty()
        with st.container(key="main-nav"):
            page = st.radio("Dashboard view", NAV_ITEMS, horizontal=True, label_visibility="collapsed", key="dashboard-page")
        with st.container(key="reading-toolbar", border=True):
            left, right = st.columns(2, gap="medium")
            with left:
                preset = st.selectbox("Date range", WINDOWS, index=2, format_func=RANGE_LABELS.get, key="historical-window")
            with right:
                selection = st.radio("Indicators to show", COVERAGE, horizontal=True, key="dashboard-view")
                st.caption("The full view includes the central government fiscal deficit and Indian basket crude oil. "
                           "The six-indicator view leaves those two out.")
            keys = ALL_KEYS if selection == COVERAGE[0] else CORE_KEYS
            window = selected_dates(st, points, keys, preset, as_of)
            if window:
                st.caption(f"Selected period · {day_label(window.start)} to {day_label(window.end)}. Dates are inclusive.")
        historical = preset == "Custom" and window and window.end < as_of
        period_intro.caption("Latest released values for the selected period. These releases may include later revisions."
                             if historical else "Latest available releases. Observation periods differ.")
        refresh_controls(st, store, worker, interval, demo)
        if not window:
            return
        selected = st.session_state.get("selected-indicator")
        if st.session_state.get("detail-origin") != page or (page == "Overview" and selected not in keys):
            selected = None
        if selected:
            analysis = window_points(selected, points[selected], window)
            inspect_indicator(st, analysis, state, points, page)
        elif page == "Learn":
            active = LESSONS[st.session_state.get("lesson-step", 0)].keys
            render_learn(st, {key: window_points(key, points[key], window) for key in active}, state, keys)
        elif page == "Data & sources":
            provenance(st, state, store, interval, window, points, keys, demo)
        else:
            analyses = {key: window_points(key, points[key], window) for key in keys}
            with st.container(key="overview"):
                for lesson in LESSONS:
                    scoped = tuple(key for key in lesson.keys if key in keys)
                    st.markdown(f"## {lesson.title}")
                    render_cards(st, scoped, analyses, state, "overview")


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

    @st.cache_resource(show_spinner=False)
    def worker_for(directory: str, bucket: str | None, object_key: str) -> AutomaticRefresh:
        return AutomaticRefresh()

    worker = worker_for(str(store.directory), store.bucket, store.key)
    if "visible-snapshot" not in st.session_state:
        try:
            state, _ = store.read()
            if elapsed_seconds(state.get("last_attempt", "")) >= interval:
                if any(source.get("observations") for source in state["sources"].values()):
                    worker.submit(store, "Startup", interval, verify=not state.get("verification"))
                else:
                    with st.spinner("Retrieving official economic data…"):
                        state, _ = refresh(store, "Startup", interval, verify=not state.get("verification"))
        except Timeout:
            st.caption("The initial source check is running in another session.")
            state = store.read_local()
        except Exception as exc:
            st.warning(f"Refresh storage is temporarily unavailable ({type(exc).__name__}).")
            state = store.read_local()
        st.session_state["latest-snapshot"] = state
        st.session_state["visible-snapshot"] = state
        st.session_state["store-polled-at"] = time.monotonic()
    render_dashboard(st, st.session_state["visible-snapshot"], store, worker, interval=interval, demo=demo)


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
            self.assertEqual(len(chart_segments([native_reading("gdp", point) for point in levels[:2]], "Quarterly")), 2)

        def test_cpi_yoy_and_missing_periods(self) -> None:
            levels = [fixture("cpi", date(2023, 12, 31), 100, methodology="2024"),
                      fixture("cpi", date(2024, 12, 31), 105, methodology="2024"),
                      fixture("cpi", date(2025, 1, 31), 106, methodology="2024"),
                      fixture("cpi", date(2025, 12, 31), 110, methodology="2012")]
            result = yoy_from_levels(levels, 12)
            self.assertEqual([point.date for point in result], ["2024-12-31"])
            self.assertAlmostEqual(result[0].value, 5)
            gaps = [levels[0], replace(levels[1], date="2024-02-29")]
            self.assertEqual(len(chart_segments([native_reading("cpi", point) for point in gaps], "Monthly")), 2)

        def test_exchange_rate_quotation_and_month_end(self) -> None:
            points = [fixture("fx", date(2023, 1, 30), 80), fixture("fx", date(2023, 1, 31), 81),
                      fixture("fx", date(2023, 2, 27), 82)]
            selected = window_points("fx", points, Window(date(2022, 11, 1), date(2023, 2, 28), date(2025, 3, 1)))
            self.assertEqual([reading.observation.date for reading in selected.readings], ["2023-01-31", "2023-02-27"])
            self.assertIn("1 INR per USD higher than Jan 2023", compare_readings(selected))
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
            self.assertEqual(latest_point("fiscal", [native_reading("fiscal", point) for point in points]).observation, points[0])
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

        def test_ppac_hindi_and_english_workbooks_keep_the_reported_monthly_average(self) -> None:
            from openpyxl import Workbook

            formats = (
                ("Crude Oil FOB Price (Indian Basket)", "($/bbl)", OIL_MONTHS,
                 "Indian Basket as on 30.11.2023 is $93.89/bbl"),
                ("कच्\u200dचे तेल की (एफ.ओ.बी) कीमत (इंडियन बास्\u200dकेट)", "($/बैरल)",
                 tuple("अप्रेल मई जून जुलाई अगस्\u200dत सितंबर अक्\u200dटूबर नवंबर दिसंबर जनवरी फरवरी मार्च".split()),
                 "-30.11.2023 को क्रूड ऑयल इंडियन बास्केट $93.89 /bbl है"),
            )
            for title, unit, months, note in formats:
                with self.subTest(title=title), io.BytesIO() as stream:
                    book = Workbook()
                    sheet = book.active
                    sheet.title = "CRUDE PRICE (CURRENT)"
                    sheet.append([title])
                    sheet.append([unit])
                    sheet.append(["Year", *months])
                    sheet.append(["2023-24", *range(75, 82), 93.275, None, None, None, None])
                    sheet.append([note])
                    book.save(stream)
                    book.close()
                    points = parse_ppac_workbook(Document("https://test.invalid/ppac.xlsx", stream.getvalue()), "2023-12-01")
                    self.assertEqual(len(points), 8)
                    self.assertEqual((points[-1].date, points[-1].status), ("2023-11-30", "Completed month"))
                    self.assertEqual((points[-1].value, points[-1].publication), (93.275, "2023-12-01"))

        def test_ppac_hindi_public_table_fallback_keeps_the_actual_partial_date(self) -> None:
            from unittest.mock import Mock

            report = Document(PPAC_PRICE, b'''
                <select id="financialYear"><option selected value="2024-2025">2024-25</option></select>
                <select id="getReportBy"><option value="1">$/bbl</option></select>
                <input id="page_id" value="181">
                <script>const url = "https://ppac.gov.in/test/getInternationalPricesCrudeOil";</script>
            ''')
            rows = [{"title": "2024-25", "file_name": PPAC + "download.php?file=reports/test.xlsx",
                     "april": 80, "may": 83.28, "modified_date": "18-05-2024"},
                    {"title": "-17.05.2024 को क्रूड ऑयल इंडियन बास्केट $84.89 /bbl है"}]
            http = Mock(spec=HTTP)
            http.get.side_effect = [SourceError("Test archive outage"), report,
                                    Document(rows[0]["file_name"], b"<html>Workbook unavailable</html>")]
            http.form.return_value = Document(PPAC_PRICE, json.dumps({"result": rows}).encode())
            previous = [fixture("oil", date(2024, 3, 31), 75, status="Completed month"),
                        fixture("oil", date(2024, 5, 16), 82, status="Month to date")]
            feed = fetch_oil(http, previous)
            self.assertEqual([point.date for point in feed.points], ["2024-03-31", "2024-04-30", "2024-05-17"])
            current = feed.points[-1]
            self.assertEqual((current.status, current.value, current.source_url), ("Month to date", 83.28, PPAC_PRICE))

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
                summary = refresh_summary(first["events"])
                self.assertEqual((len(summary), summary[0]["Updated or revised"], summary[0]["Failed"]), (1, 1, 1))
                self.assertEqual([row["refresh_id"] for row in refresh_log_rows(first["events"])], [event["refresh_id"]] * 2)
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

        def test_reference_retry_and_cached_comparison_are_separate(self) -> None:
            with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"INDIA_MACRO_S3_BUCKET": ""}):
                store = Store(Path(directory))
                state = empty_state()
                reference = REFERENCES["gdp"]
                point = fixture("gdp", date.fromisoformat(reference.period), 7.1)
                state["sources"]["gdp"] = {"observations": [asdict(point)]}
                store.write_local(state)
                reference = replace(reference, parse=lambda document: float(document.content))
                with patch.dict(REFERENCES, {"gdp": reference}, clear=True):
                    with patch.object(HTTP, "get", side_effect=SourceError("Test reference outage")):
                        failed = run_reference_checks(store)["verification"][0]
                    self.assertEqual(failed["result"], "Not verified")
                    self.assertIn("Rerun reference checks", reference_status(failed)[1])
                    with patch.object(HTTP, "get", return_value=Document(reference.url, b"7.1")):
                        state = run_reference_checks(store)
                    passed = state["verification"][0]
                    self.assertEqual(passed["result"], "Pass")
                    self.assertGreater(passed["checked_at"], failed["checked_at"])
                    recheck = compare_references(state, [passed])[0]
                    self.assertEqual(recheck["checked_at"], passed["checked_at"])
                    self.assertGreater(recheck["compared_at"], passed["compared_at"])

        def test_plotted_data_changes_after_refresh(self) -> None:
            begin, end = date(2022, 4, 1), date(2024, 5, 1)
            window = Window(begin, end, end)
            first = chart(window_points("gdp", gdp_fixture(6.0), window), "detail", detail=True)
            second = chart(window_points("gdp", gdp_fixture(8.0), window), "detail", detail=True)
            self.assertEqual(first.layout.uirevision, second.layout.uirevision)
            self.assertEqual(first.data[0].y[-1], 6.0)
            self.assertEqual(second.data[0].y[-1], 8.0)

    class DisplayTests(unittest.TestCase):
        def test_historical_headline_chart_comparison_and_csv_share_the_scope(self) -> None:
            points = [fixture("gdp", date(2023, 3, 31), 3, methodology="2022-23"),
                      fixture("gdp", date(2023, 6, 30), 5.25, methodology="2022-23"),
                      fixture("gdp", date(2023, 9, 30), 6.5, methodology="2022-23"),
                      fixture("gdp", date(2023, 12, 31), 8, methodology="2022-23")]
            selection = Window(date(2023, 4, 1), date(2023, 9, 30), date(2026, 3, 1))
            result = window_points("gdp", points, selection)
            self.assertEqual(result.headline.observation, points[2])
            self.assertEqual(chart(result, "overview").data[0].x, ("2023-06-30", "2023-09-30"))
            self.assertIn("1.25 percentage points higher than Apr–Jun 2023", compare_readings(result))
            table = data_rows(result, result.readings)
            self.assertEqual(list(table[0])[:4], ["Period", "Value", "Unit", "Status"])
            csv = pd.read_csv(io.StringIO(csv_text(table)))
            self.assertEqual(csv["Value"].tolist(), [5.25, 6.5])
            self.assertEqual(csv["Source observation date"].tolist(), ["2023-06-30", "2023-09-30"])
            empty = window_points("gdp", points, replace(selection, end=date(2023, 4, 1)))
            self.assertIsNone(empty.headline)
            self.assertEqual(empty.readings, [])
            self.assertEqual(compare_readings(empty), NO_COMPARISON)

        def test_history_bounds_follow_selected_indicators(self) -> None:
            day = date(2026, 7, 1)
            points = {key: [] for key in ALL_KEYS}
            points["gdp"] = [fixture("gdp", date(2016, 3, 31), 4)]
            points["fiscal"] = [fixture("fiscal", date(1985, 3, 31), 5, status="Actual"),
                                fixture("fiscal", date(2027, 3, 31), 4, status="Budget estimate")]
            full = dashboard_range("All", ALL_KEYS, points, day)
            core = dashboard_range("All", CORE_KEYS, points, day)
            self.assertEqual((full.start, full.end), (date(1985, 3, 31), date(2027, 3, 31)))
            self.assertEqual(core.start, date(2016, 3, 31))
            self.assertEqual(core.start, core.end)

        def test_estimate_only_fiscal_window(self) -> None:
            points = [fixture("fiscal", date(2025, 3, 31), 5, status="Actual"),
                      fixture("fiscal", date(2026, 3, 31), 4.5, status="Revised estimate"),
                      fixture("fiscal", date(2027, 3, 31), 4, status="Budget estimate")]
            result = window_points("fiscal", points, Window(date(2026, 3, 1), date(2027, 3, 31), date(2026, 11, 30)))
            self.assertIsNone(result.headline)
            self.assertEqual(result.latest_estimate.period, "FY 2026–27")
            self.assertEqual(compare_readings(result), NO_COMPARISON)
            figure = chart(result, "overview")
            self.assertEqual(list(figure.layout.xaxis.ticktext), ["FY 2025–26", "FY 2026–27"])
            self.assertEqual(figure.data[0].marker.pattern.shape, "/")
            self.assertEqual(figure.layout.shapes[0].y0, 0)
            self.assertTrue(all(row["Status"] in ESTIMATES for row in data_rows(result, result.readings)))

        def test_incompatible_bases_and_notified_target_bounds(self) -> None:
            as_of = date(2032, 6, 1)
            for key, first, second, window, methods in (
                ("gdp", date(2023, 3, 31), date(2023, 6, 30), Window(date(2023, 1, 1), date(2023, 6, 30), as_of),
                 ("2011-12", "2022-23")),
                ("cpi", date(2026, 3, 31), date(2026, 4, 30), Window(date(2026, 3, 1), date(2026, 4, 30), as_of),
                 ("2024 (official linked back series)", "2024")),
            ):
                points = [fixture(key, first, 4, methodology=methods[0]), fixture(key, second, 5, methodology=methods[1])]
                result = window_points(key, points, window)
                self.assertEqual(compare_readings(result), NO_COMPARISON)
                self.assertEqual(len(chart(result, "overview").data), 2)
            periods = target_periods(Window(date(2031, 3, 29), date(2031, 4, 7), as_of))
            self.assertEqual((periods[0][0], periods[0][1]), (date(2031, 3, 29), date(2031, 4, 1)))
            self.assertEqual(target_periods(Window(date(2031, 4, 1), date(2032, 6, 1), as_of)), [])
            self.assertEqual(target_periods(Window(date(2016, 1, 1), date(2016, 8, 4), as_of)), [])

        def test_monthly_last_available_uses_dates_inside_window(self) -> None:
            selection = Window(date(2020, 1, 15), date(2023, 6, 23), date(2026, 11, 30))
            for key in ("fx", "reserves"):
                points = [fixture(key, date(2020, 1, 10), 2), fixture(key, date(2020, 1, 30), 3),
                          fixture(key, date(2023, 5, 29), 4), fixture(key, date(2023, 6, 20), 5),
                          fixture(key, date(2023, 6, 28), 6)]
                result = window_points(key, points, selection)
                self.assertEqual(result.frequency, MONTHLY_SAMPLE)
                self.assertEqual([reading.observation for reading in result.readings], points[1:4])
                self.assertTrue(result.readings[0].partial)
                self.assertFalse(result.readings[1].partial)
                self.assertEqual(result.headline.period, "Jun 2023")
                self.assertEqual(result.headline.partial, "Partial month through Jun 20, 2023")
                self.assertEqual(compare_readings(result), NO_COMPARISON)
                self.assertEqual(data_rows(result, result.readings)[-1]["Source observation date"], "2023-06-20")
                self.assertIn("2023-06-20", chart(result, "overview").data[-1].x)

        def test_effective_repo_dates_and_carry_are_separate(self) -> None:
            points = [fixture("repo", date(2024, 1, day), value) for day, value in [(4, 6), (5, 6), (8, 6), (9, 6.25), (10, 6.25)]]
            selection = Window(date(2024, 1, 6), date(2024, 1, 11), date(2026, 1, 1))
            result = window_points("repo", points, selection)
            self.assertEqual(result.carrying[0].day, selection.start)
            self.assertEqual(result.carrying[0].observation.date, "2024-01-04")
            self.assertEqual(result.headline.observation, points[-1])
            figure = chart(result, "overview")
            self.assertEqual(figure.data[0].line.shape, "hv")
            self.assertEqual(figure.data[0].x, ("2024-01-06", "2024-01-08", "2024-01-09", "2024-01-10"))
            self.assertIn("25 basis points higher than Jan 8, 2024", compare_readings(result))
            self.assertNotIn("2024-01-06", [row["Source observation date"] for row in data_rows(result, result.readings)])
            gap = window_points("repo", points, replace(selection, end=date(2024, 1, 7)))
            self.assertIsNone(gap.headline)
            self.assertEqual(len(gap.carrying), 2)
            out = window_points("repo", points, replace(selection, start=date(2024, 1, 11)))
            self.assertFalse(out.carrying)

        def test_oil_month_to_date_and_cab_signs(self) -> None:
            selection = Window(date(2023, 2, 18), date(2023, 6, 30), date(2023, 6, 30))
            oil = [fixture("oil", date(2023, 2, 28), 60, status="Completed month"),
                   fixture("oil", date(2023, 3, 17), 66, status="Month to date")]
            result = window_points("oil", oil, selection)
            self.assertEqual(result.headline.partial, "Month to date through Mar 17, 2023")
            self.assertFalse(result.readings[0].partial)
            self.assertEqual(compare_readings(result), NO_COMPARISON)
            self.assertEqual(chart(result, "overview").data[-1].marker.symbol, "diamond-open")
            cab = [fixture("cab", date(2023, 3, 31), 1, status="Preliminary"),
                   fixture("cab", date(2023, 6, 30), -2, status="Preliminary")]
            result = window_points("cab", cab, selection)
            self.assertEqual([(trace.name, trace.y[0]) for trace in chart(result, "overview").data],
                             [("Surplus", 1), ("Deficit", -2)])
            self.assertIn("3 percentage points lower than Jan–Mar 2023", compare_readings(result))

        def test_paused_snapshot_retains_source_and_reference_timestamps(self) -> None:
            from types import SimpleNamespace

            state = empty_state()
            state["last_attempt"] = "2026-11-24T09:00:00+00:00"
            st = SimpleNamespace(session_state={"latest-snapshot": state, "visible-snapshot": state,
                                                "pause-snapshots": True})
            newer = {**state, "last_attempt": "2026-11-25T09:00:00+00:00"}
            self.assertFalse(observe_snapshot(st, newer))
            self.assertEqual(st.session_state["visible-snapshot"], state)
            self.assertEqual(st.session_state["latest-snapshot"], newer)
            st.session_state["pause-snapshots"] = False
            verified = {**newer, "verification": [{"compared_at": "2026-11-25T10:00:00+00:00"}]}
            self.assertTrue(observe_snapshot(st, verified))
            self.assertEqual(st.session_state["visible-snapshot"], verified)

    class UITests(unittest.TestCase):
        def test_dashboard_scopes_quizzes_and_navigation_without_network(self) -> None:
            import sys
            import streamlit as st
            from streamlit.testing.v1 import AppTest

            # AppTest simulates Streamlit without the browser or the v2 component registry.
            with (patch.object(st.components.v2, "component") as component,
                  tempfile.TemporaryDirectory() as directory, patch.object(sys, "argv", [str(__file__)]),
                  patch.dict(os.environ, {"INDIA_MACRO_CACHE_DIR": directory, "INDIA_MACRO_DEMO": "",
                                          "INDIA_MACRO_S3_BUCKET": ""}),
                  patch.object(requests.Session, "request", side_effect=AssertionError("Unexpected network request")) as request):
                store = make_store()
                state = empty_state()
                state["last_attempt"] = now().isoformat()
                for key in INDICATORS:
                    point = fixture(key, today() - timedelta(days=75), 6.0, status="Actual" if key == "fiscal" else "Published")
                    state["sources"][key] = {"observations": [asdict(point)], "outcome": "Updated",
                                              "last_success": state["last_attempt"]}
                state["sources"]["fx"]["error"] = "Test source outage"
                store.write_local(state)
                at = AppTest.from_file(str(__file__), default_timeout=20).run()
                self.assertFalse(at.exception)
                self.assertEqual(at.radio(key="dashboard-view").value, "All 8 indicators")
                self.assertEqual(len(at.get("plotly_chart")), 8)
                self.assertTrue(any("<strong class=\"im-emphasis\">Cached" in item.proto.body for item in at.get("html")))
                at.radio(key="dashboard-view").set_value("6 core indicators").run()
                self.assertEqual(len(at.get("plotly_chart")), 6)
                at.selectbox(key="historical-window").set_value("Custom").run()
                prior = (today() - timedelta(days=150), today() - timedelta(days=25))
                at.date_input(key="custom-dates").set_value(prior).run()
                self.assertTrue(any("Latest released values for the selected period" in note.value for note in at.caption))
                at.selectbox(key="historical-window").set_value("1Y").run()
                at.selectbox(key="historical-window").set_value("Custom").run()
                self.assertEqual(at.date_input(key="custom-dates").value, prior)
                at.selectbox(key="historical-window").set_value("1Y").run()
                at.radio(key="dashboard-page").set_value("Learn").run()
                self.assertEqual(len(at.get("plotly_chart")), 2)
                self.assertIsNone(at.radio(key="answer-0").value)
                self.assertTrue(at.button(key="check-0").proto.disabled)
                at.radio(key="answer-0").set_value(LESSONS[0].answer).run()
                self.assertFalse(at.success)
                self.assertFalse(at.button(key="check-0").proto.disabled)
                at.button(key="check-0").click().run()
                self.assertTrue(at.success[0].value.startswith("Correct."))
                at.button(key="lesson-next").click().run()
                self.assertTrue(any("This lesson includes central government fiscal deficit" in note.value for note in at.caption))
                at.button(key="skip-1").click().run()
                at.button(key="open-learn-fiscal").click().run()
                self.assertEqual(at.session_state["selected-indicator"], "fiscal")
                self.assertEqual(at.radio(key="dashboard-page").value, "Learn")
                at.button(key="close-detail").click().run()
                at.radio(key="dashboard-page").set_value("Data & sources").run()
                self.assertFalse(at.get("plotly_chart"))
                self.assertEqual(at.radio(key="table-scope-combined").value, CHART_ROWS)
                at.radio(key="table-scope-combined").set_value(FULL_ROWS).run()
                self.assertTrue(any(FULL_ROWS in item.proto.body for item in at.get("html")))
                at.radio(key="dashboard-page").set_value("Learn").run()
                self.assertEqual(at.session_state["lesson-step"], 1)
                self.assertTrue(any("Check skipped" in note.value for note in at.caption))
                at.button(key="lesson-back").click().run()
                self.assertTrue(at.success[0].value.startswith("Correct."))
                at.button(key="retry-0").click().run()
                self.assertIsNone(at.radio(key="answer-0").value)
                at.button(key="lesson-overview").click().run()
                self.assertEqual(at.radio(key="dashboard-page").value, "Overview")
                self.assertEqual(at.radio(key="dashboard-view").value, "6 core indicators")
                self.assertEqual(at.selectbox(key="historical-window").value, "1Y")
                at.button(key="open-overview-fx").click().run()
                self.assertEqual(at.session_state["selected-indicator"], "fx")
                at.radio(key="dashboard-page").set_value("Data & sources").run()
                at.toggle(key="refresh-demo").set_value(True).run()
                self.assertTrue(any("Refresh demonstration is active" in note.value for note in at.caption))
                at.radio(key="dashboard-page").set_value("Overview").run()
                self.assertEqual(at.session_state["selected-indicator"], "fx")
                self.assertFalse(at.exception)
                self.assertTrue(component.return_value.called)
                request.assert_not_called()

    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(case)
                               for case in (EconomicTests, DisplayTests, ReliabilityTests, UITests))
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
            state = run_reference_checks(store)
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
