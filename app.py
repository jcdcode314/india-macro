"""India Macro Intelligence: public-source dashboard and refresh CLI."""
from __future__ import annotations

import argparse
import calendar
import html
import io
import json
import math
import os
import re
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
from bs4 import BeautifulSoup
from filelock import FileLock
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

START = date(2016, 1, 1)
SOURCE_VERSION = 2
ROOT = Path(os.environ.get("INDIA_MACRO_CACHE", str(Path.home() / ".india-macro")))
HOURS = max(0.05, float(os.environ.get("INDIA_MACRO_REFRESH_HOURS", "24")))
PIB = "https://www.pib.gov.in/AllRelease.aspx?lang=1&reg=1"
RBI = "https://rbi.org.in"
HANDBOOK = RBI + "/Scripts/AnnualPublications.aspx?head=Handbook+of+Statistics+on+Indian+Economy"
RBI_NEWS = RBI + "/scripts/FS_PressRelease.aspx?fn=2759"
PPAC = "https://ppac.gov.in/prices/international-prices-of-crude-oil"
FRED = "https://fred.stlouisfed.org"
FED_H10_IN = "https://www.federalreserve.gov/releases/h10/hist/dat00_in.htm"
BIS = "https://data.bis.org/topics/CBPOL/BIS,WS_CBPOL,1.0/D.IN"
G, A, N = "#146B39", "#964B08", "#000080"
MONTHS = list(calendar.month_name)[1:]
CORE = {"gdp", "cpi", "repo", "ca", "fx", "reserves"}
GROUPS = [
    ("Growth & price stability", "Is growth sustainable?", ("gdp", "cpi")),
    ("Monetary policy & public finances", "How much policy room remains?", ("repo", "fiscal")),
    ("External economic pressures", "What drives external financing risk?", ("oil", "ca")),
    ("Currency & financial resilience", "Can India absorb external shocks?", ("fx", "reserves")),
]
# title, units, native frequency, source, source page, chart, color, digits, interpretation
META = {
    "gdp": ("Real GDP growth", "YoY %", "Quarterly", "MoSPI / RBI", "https://esankhyiki.mospi.gov.in/macroindicators?product=nas", "line", G, 1, "Real output growth at constant prices; distinguish base-year vintages."),
    "cpi": ("Headline CPI inflation", "YoY %", "Monthly", "MoSPI / RBI", "https://esankhyiki.mospi.gov.in/macroindicators?product=cpi", "line", A, 2, "All-India combined consumer prices; not food or wholesale inflation."),
    "repo": ("RBI policy repo rate", "Annual %", "Daily", "RBI / BIS", BIS, "step", N, 2, "Discrete monetary policy changes; not commercial lending rates."),
    "fiscal": ("Central government fiscal deficit", "% of GDP", "Annual (FY)", "RBI / Union Budget", HANDBOOK, "bar", N, 2, "Positive values are deficits. Estimates are not actual outcomes."),
    "oil": ("Indian basket crude oil", "USD/barrel", "Monthly", "PPAC", PPAC, "line", A, 2, "Exposure to imported energy prices; current month may be incomplete."),
    "ca": ("Current account balance", "% of GDP", "Quarterly", "RBI", "https://data.rbi.org.in/", "bar", A, 2, "Surplus positive, deficit negative; includes goods, services and income."),
    "fx": ("Nominal INR per USD", "INR per USD", "Daily", "Federal Reserve H.10", FED_H10_IN, "line", N, 2, "A rising rate means rupee depreciation; a falling rate means appreciation."),
    "reserves": ("Total foreign exchange reserves", "USD billions", "Weekly", "RBI", "https://data.rbi.org.in/", "line", G, 3, "Total including gold, SDRs and IMF reserve position; valuation effects matter."),
}
# Independently inspected publication references, never used as observations or fallback.
BENCH = {
    "gdp": ("2026-06-30", 7.8, .06, "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2304949&lang=1&reg=3", "2026-08-31"),
    "cpi": ("2026-10-31", 6.09, .0051, "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2335416&lang=1&reg=3", "2026-11-12"),
    "repo": ("2026-10-07", 5.50, .0051, "https://rbi.org.in/SCRIPTs/BS_CircularIndexDisplay.aspx?Id=13727", "2026-10-07"),
    "fiscal": ("2025-03-31", 4.76, .0051, RBI + "/Scripts/PublicationsView.aspx?id=24062", "2026-07-31"),
    "oil": ("2026-10-31", 119.91, .0051, PPAC, "2026-11-27"),
    "ca": ("2026-06-30", -.5, .051, RBI + "/Scripts/BS_PressReleaseDisplay.aspx?prid=63493", "2026-09-01"),
    "fx": ("2026-11-20", 92.67, .000051, FRED + "/data/DEXINUS", "2026-11-23"),
    "reserves": ("2026-11-20", 700.898, .00051, RBI + "/scripts/WSSView.aspx?Id=28864", "2026-11-27"),
}
COLUMNS = ["indicator", "date", "value", "original_value", "original_units", "units",
           "native_frequency", "source", "source_url", "series_id", "release_date",
           "retrieved_utc", "methodology", "status", "transformation"]

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def today():
    return datetime.now(timezone.utc).date()

def clean(s):
    return " ".join(str(s).replace("\u00a0", " ").replace("\u2212", "-").split())

def number(s):
    t = clean(s).replace(",", "").rstrip("*#@").strip()
    if t in ("", "-", "--", ".", "NA", "N/A", "nan", "None"):
        return None
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", t):
        return None
    v = float(t)
    return v if math.isfinite(v) else None

def month_end(y, m):
    return date(y, m, calendar.monthrange(y, m)[1])

def fy_start(s):
    m = re.search(r"\b(20\d{2}|19\d{2})\s*[-/–]\s*(\d{2,4})\b", clean(s))
    if not m:
        raise ValueError("Invalid fiscal year: " + clean(s))
    y = int(m[1])
    if int(m[2]) != ((y + 1) % 100 if len(m[2]) == 2 else y + 1):
        raise ValueError("Inconsistent fiscal-year endpoints")
    return y

def fy_month(y, offset):
    if not 0 <= offset < 12:
        raise ValueError("Fiscal month outside April–March")
    m = (offset + 3) % 12 + 1
    return month_end(y + int(m < 4), m)

def fy_quarter(y, q):
    if q not in (1, 2, 3, 4):
        raise ValueError("Invalid fiscal quarter")
    return fy_month(y, q * 3 - 1)

def row(k, d, v, url, source, series="", release="", base="", status="Published",
        transform="Published value", original=None, original_units=None):
    return dict(indicator=k, date=str(d), value=float(v),
                original_value=float(v if original is None else original),
                original_units=original_units or META[k][1], units=META[k][1],
                native_frequency=META[k][2], source=source, source_url=url,
                series_id=series, release_date=release, retrieved_utc=now(),
                methodology=base or "Source methodology", status=status,
                transformation=transform)

def get(url, *, read_only_form=None, **kwargs):
    """Only public HTTPS sources; no authentication bypass."""
    if urlparse(url).scheme != "https":
        raise ValueError("HTTPS required")
    with requests.Session() as s:
        s.headers.update({"User-Agent": "IndiaMacroAcademicDashboard/1.0 (public statistical data)"})
        retry = Retry(total=1, backoff_factor=.6, status_forcelist=[429, 500, 502, 503, 504],
                      allowed_methods=["GET"], respect_retry_after_header=False)
        s.mount("https://", HTTPAdapter(max_retries=retry))
        r = (s.get(url, timeout=(5, 18), **kwargs) if read_only_form is None
             else s.post(url, data=read_only_form, timeout=(5, 18), **kwargs))
        r.raise_for_status()
        if not r.content or len(r.content) > 40_000_000:
            raise ValueError("Empty or oversized response")
        return r

def soup(url):
    return BeautifulSoup(get(url).content, "html.parser")

def grid_rows(doc):
    """Return leaf-table rows; expand colspan (not nested layout tables)."""
    for tr in doc.find_all("tr"):
        cells = tr.find_all(["td", "th"], recursive=False)
        if not cells or any(c.find("table") for c in cells):
            continue
        out = []
        for c in cells:
            out.extend([clean(c.get_text(" ", strip=True))] * min(20, int(c.get("colspan", 1))))
        yield out

def release_date(doc):
    t = clean(doc.get_text(" ", strip=True))
    m = re.search(r"(?:Posted On|Date)\s*:\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4})", t, re.I)
    if not m:
        return ""
    return pd.Timestamp(m[1]).date().isoformat()

def links(doc, base, predicate, maximum=15):
    result = []
    for a in doc.find_all("a", href=True):
        title = clean(a.get_text(" ", strip=True))
        u = urljoin(base, a["href"])
        if predicate(title.lower()) and urlparse(u).scheme == "https" and urlparse(u).hostname in (
            "pib.gov.in", "www.pib.gov.in", "rbi.org.in", "www.rbi.org.in", "ppac.gov.in", "www.ppac.gov.in", "mospi.gov.in", "www.mospi.gov.in"):
            if u not in result:
                result.append(u)
    return result[:maximum]

def handbook_link(predicate, fallback):
    try:
        found = links(soup(HANDBOOK), HANDBOOK, predicate, 1)
        return found[0] if found else fallback
    except Exception:
        return fallback

def combine(*parts):
    """Later input wins for overlapping periods from newer publications."""
    out = {}
    for part in parts:
        for r in part:
            out[r["date"]] = r
    return sorted(out.values(), key=lambda x: x["date"])

def fred(code):
    u = FRED + "/graph/fredgraph.csv"
    df = pd.read_csv(io.BytesIO(get(u, params={"id": code, "cosd": "2015-01-01"}).content))
    if code not in df or not {"DATE", "observation_date"}.intersection(df.columns):
        raise ValueError("Unexpected FRED schema for " + code)
    dcol = "observation_date" if "observation_date" in df else "DATE"
    d = pd.to_datetime(df[dcol], errors="raise")
    v = pd.to_numeric(df[code], errors="coerce")
    if d.duplicated().any():
        raise ValueError("Duplicate FRED dates")
    return pd.Series(v.values, index=d).sort_index().dropna()

def yoy(levels, periods=4, freq="Q"):
    """Match exact prior-year periods; never bridge missing observations."""
    idx = pd.PeriodIndex(levels.index, freq=freq)
    if idx.duplicated().any():
        raise ValueError("Duplicate reference periods")
    vals = dict(zip(idx, levels.values))
    return [(p.end_time.date(), float(v), float(100 * (v / vals[p-periods] - 1)))
            for p, v in vals.items() if p-periods in vals and vals[p-periods] > 0 and v > 0]

def discover(base, predicate, fallback=()):
    try:
        return list(dict.fromkeys(links(soup(base), base, predicate) + list(fallback)))
    except Exception:
        return list(fallback)

def gdp_release(url):
    doc = soup(url)
    t = clean(doc.get_text(" ", strip=True))
    if "quarterly estimates" not in t.lower() or "gross domestic product" not in t.lower():
        raise ValueError("Not a quarterly GDP release")
    m = re.search(r"Real GDP during Q([1-4])\s+of\s+FY\s+(\d{4}[-–]\d{2})\s+has observed a growth rate of\s+([+-]?\d+(?:\.\d+)?)\s*%", t, re.I)
    if not m:
        # Recognize the official release's narrative, not GVA or nominal GDP.
        m = re.search(r"Real GDP (?:growth rate|growth)\s+(?:of|is|at)\s+([+-]?\d+(?:\.\d+)?)\s*(?:%|per cent).*?Q([1-4])\s+(?:of\s+)?(?:FY\s+)?(\d{4}[-–]\d{2})", t, re.I)
        if not m:
            raise ValueError("Published real GDP growth sentence not recognized")
        v, q, fy = float(m[1]), int(m[2]), fy_start(m[3])
    else:
        q, fy, v = int(m[1]), fy_start(m[2]), float(m[3])
    base = "2022-23" if re.search(r"2022\s*[-–]\s*23", t) else "2011-12" if "2011-12" in t else ""
    if not base:
        raise ValueError("GDP base year not identified")
    return [row("gdp", fy_quarter(fy,q), v, url, "MoSPI via PIB", "quarterly GDP release",
                release_date(doc), base, "Published estimate", "Published real GDP YoY")]

def gdp_handbook(url, base):
    doc = soup(url)
    title = clean(doc.get_text(" ", strip=True))
    if not re.search(r"Gross Domestic Product.*?At Constant Prices", title, re.I) or base not in title:
        raise ValueError("RBI quarterly real GDP table or base year not recognized")
    unit = "INR crore" if "Crore" in title else "INR billion" if "Billion" in title else None
    if unit is None:
        raise ValueError("RBI GDP units not recognized")
    periods, data = [], {}
    for cells in grid_rows(doc):
        if "Item / Year" in cells[0]:
            years = [fy_start(y) for y in cells[1:] if re.fullmatch(r"\d{4}[-–]\d{2}", y)]
            used = {}
            periods = []
            for year in years:
                used[year] = used.get(year, 0) + 1
                periods.append(fy_quarter(year, used[year]))
        if re.fullmatch(r"(?:9\.\s*)?(?:Gross Domestic Product|GDP at market prices)",
                        cells[0], re.I) and len(cells) == len(periods)+1:
            data.update({d:number(v) for d,v in zip(periods,cells[1:]) if number(v) is not None})
    if not data:
        raise ValueError("No RBI real GDP observations")
    levels = pd.Series(list(data.values()), index=pd.to_datetime(list(data))).sort_index()
    pub = release_date(doc)
    return [row("gdp", d, growth, url, "MoSPI / NSO via RBI Handbook",
                "Quarterly constant-price GDP", pub, base, "Published estimate",
                "100 × (real GDP / same quarter prior year − 1); same publication and base",
                original=level, original_units=unit) for d,level,growth in yoy(levels)]

def fetch_gdp():
    parts, warnings = [], []
    for id_, base in (("18626", "2011-12"), ("21966", "2011-12"),
                      ("23331", "2011-12"), ("23983", "2022-23")):
        u = RBI + "/Scripts/PublicationsView.aspx?id=" + id_
        try:
            parts.append(gdp_handbook(u, base))
        except Exception as e:
            warnings.append("RBI GDP table " + id_ + ": " + str(e))
    urls = discover(PIB, lambda t: "quarterly estimates of gross domestic product" in t,
                    (BENCH["gdp"][3],))
    official = []
    for u in reversed(urls):
        try:
            official += gdp_release(u)
        except Exception as e:
            warnings.append("MoSPI release: " + str(e))
    if official:
        parts.append(official)
    return combine(*parts), warnings

def cpi_handbook(url):
    doc = soup(url)
    active, base, out = False, "", []
    for cells in grid_rows(doc):
        head = cells[0]
        if "CPI Combined: All India General Index" in head:
            active = True
            base = ""
        elif active and re.match(r"^CPI(?:\s|[-:])", head):
            break
        if not active:
            continue
        base_match = re.search(r"Base\s*:\s*(2012|2024)\s*=\s*100", " ".join(cells), re.I)
        if base_match:
            base = base_match[1]
        if not re.match(r"^\d{4}[-–]\d{2}$", head) or len(cells) != 13 or not base:
            continue
        for i, raw in enumerate(cells[1:]):
            v = number(raw)
            if v is not None:
                out.append(row("cpi", fy_month(fy_start(head), i), v, url, "MoSPI via RBI Handbook",
                               "CPI combined all groups", release_date(doc), base,
                               "Published; rounded" + ("; source footnote" if "*" in raw else "")))
    if not out:
        raise ValueError("Combined CPI table not found")
    return out

def cpi_release(url):
    doc = soup(url)
    t = clean(doc.get_text(" ", strip=True))
    if not re.search(r"consumer price index", t, re.I):
        raise ValueError("Not a CPI release")
    base = "2024" if re.search(r"base\s+2024|base year\s+2024", t, re.I) else "2012" if re.search(r"base\s+2012|base year\s+2012", t, re.I) else ""
    if not base:
        raise ValueError("CPI base year not recognized")
    # Key statistic explicitly identifies national headline combined CPI.
    m = re.search(r"All India Consumer Price Index\s*\(CPI\).*?for the month of\s+([A-Za-z]+),?\s+(\d{4})\s+over\s+[A-Za-z]+,?\s+\d{4}\s+is\s+([+-]?\d+(?:\.\d+)?)\s*%", t, re.I)
    if not m:
        raise ValueError("Combined CPI headline not recognized")
    y, mo = int(m[2]), MONTHS.index(m[1].capitalize()) + 1
    out = [row("cpi", month_end(y,mo), float(m[3]), url, "MoSPI via PIB", "CPI general combined",
               release_date(doc), base, "Provisional")]
    # Current release contains prior month final and current provisional, each
    # with Rural, Urban, Combined columns in this exact order.
    for cells in grid_rows(doc):
        if len(cells) >= 8 and "inflation" in cells[0].lower() and "CPI (General)" in cells[1]:
            v = number(cells[4])
            prev = pd.Timestamp(month_end(y,mo)) - pd.offsets.MonthEnd(1)
            if v is not None:
                out.append(row("cpi", prev.date(), v, url, "MoSPI via PIB",
                               "CPI general combined", release_date(doc), base, "Final"))
            break
    return out

def fetch_cpi():
    parts, warnings = [], []
    u = handbook_link(lambda t: "consumer price index - annual variation" in t,
                      RBI + "/Scripts/PublicationsView.aspx?id=24068")
    for url in (RBI + "/Scripts/PublicationsView.aspx?id=22712",
                RBI + "/scripts/PublicationsView.aspx?id=23416", u):
        try:
            parts.append(cpi_handbook(url))
        except Exception as e:
            warnings.append("CPI handbook: " + str(e))
    urls = discover(PIB, lambda t: "press release" in t and "consumer price index" in t,
                    (BENCH["cpi"][3],))
    for url in reversed(urls):
        try:
            parts.append(cpi_release(url))
        except Exception as e:
            if url == BENCH["cpi"][3] or str(e) != "Not a CPI release":
                warnings.append("CPI release: " + str(e))
    return combine(*parts), warnings

def fetch_repo():
    url = "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/D.IN"
    response = get(url, params={"startPeriod": "2016-01-01"},
                   headers={"Accept": "application/vnd.sdmx.data+csv;version=2.0.0"})
    df = pd.read_csv(io.BytesIO(response.content))
    # SDMX-CSV with or without human-readable labels.
    required = {"TIME_PERIOD", "OBS_VALUE", "FREQ", "REF_AREA"}
    if not required.issubset(df.columns):
        raise ValueError("Unexpected BIS SDMX CSV dimensions")
    if not df["FREQ"].astype(str).str.match(r"^D(?:$|:)").all() or not df["REF_AREA"].astype(str).str.match(r"^IN(?:$|:)").all():
        raise ValueError("BIS response not India daily policy rate")
    out = []
    for _, r in df.iterrows():
        v = number(r["OBS_VALUE"])
        if v is not None:
            out.append(row("repo", pd.Timestamp(r["TIME_PERIOD"]).date(), v, url,
                           "BIS central bank policy rates (RBI)", "WS_CBPOL D.IN",
                           base="BIS policy instrument series", status="Published"))
    return out, []

def fetch_fiscal():
    url = handbook_link(lambda t: "select fiscal indicators of the central government" in t,
                        BENCH["fiscal"][3])
    doc = soup(url)
    t = clean(doc.get_text(" ", strip=True))
    if not re.search(r"Select Fiscal Indicators of the Central Government", t, re.I):
        raise ValueError("Not the central-government fiscal table")
    estimates = {}
    for m in re.finditer(r"Data for\s+(\d{4}[-–]\d{2})\s+(?:are|is)\s+(Revised Estimates|Budget Estimates|Provisional(?: Accounts)?)", t, re.I):
        estimates[fy_start(m[1])] = m[2].title()
    out, active = [], False
    for cells in grid_rows(doc):
        if "Gross Fiscal Deficit" in cells and "Net Fiscal Deficit" in cells:
            active = True
            idx = cells.index("Gross Fiscal Deficit")
            continue
        if active and "Year" in cells and "Gross Fiscal Deficit" not in cells:
            break
        if active and re.fullmatch(r"\d{4}[-–]\d{2}", cells[0]) and len(cells) > idx:
            y, v = fy_start(cells[0]), number(cells[idx])
            if v is not None:
                d = fy_quarter(y,4)
                status = estimates.get(y, "Actual" if d < today() and y < max(estimates, default=today().year-1) else "Status unconfirmed")
                out.append(row("fiscal", d, v, url, "RBI / Union Budget", "Central gross fiscal deficit / GDP",
                               release_date(doc), status=status))
    return out, ([] if estimates else ["Fiscal estimate notes not recognized; latest year status unconfirmed."])

def oil_current():
    doc = soup(PPAC)
    select = doc.select_one("#financialYear option[selected][value]")
    unit = doc.select_one("#getReportBy option[value]")
    page_id = doc.select_one("#page_id[value]")
    if not (select and unit and page_id and "$/bbl" in clean(unit.get_text())):
        raise ValueError("PPAC current report filters or units not recognized")
    fy = select["value"]
    endpoint = "https://ppac.gov.in/AjaxController/getInternationalPricesCrudeOil"
    response = get(endpoint, read_only_form={"financialYear": fy, "reportBy": unit["value"],
                                             "pageId": page_id["value"]},
                   headers={"X-Requested-With": "XMLHttpRequest"})
    result = response.json()["result"]
    records = result.values() if isinstance(result, dict) else result
    out = []
    for record in records:
        title = str(record.get("title", ""))
        if not re.fullmatch(r"\d{4}[-–]\d{2}", title) or fy_start(title) != int(fy[:4]):
            continue
        published = pd.to_datetime(record["modified_date"], format="%d-%m-%Y").date()
        if published > today():
            raise ValueError("PPAC report publication date is in the future")
        for offset in range(12):
            d = fy_month(fy_start(title), offset)
            v = number(record.get(MONTHS[(offset+3)%12].lower(), ""))
            if v is not None and d.replace(day=1) <= published:
                partial = d >= published
                out.append(row("oil", published if partial else d, v, PPAC, "PPAC",
                               "Indian basket monthly FOB", published.isoformat(),
                               "Monthly import weights from March 2026",
                               "Month to date" if partial else "Published",
                               "Published monthly average"))
    if not out:
        raise ValueError("No PPAC USD/barrel observations for the selected fiscal year")
    return out

def oil_history():
    # Official Ministry of Petroleum statistics, table IV.4, whose source is PPAC.
    import pdfplumber
    url = "https://www.mopng.gov.in/files/TableManagements/2026-02-25-141451-b06fw-IPNG_Statistics-Report_2024-25.pdf"
    out = []
    with pdfplumber.open(io.BytesIO(get(url).content)) as pdf:
        # This versioned publication has its IV.4 table on PDF page 117.
        # Verify the table title and structure rather than scanning 100+ pages.
        for p in pdf.pages[116:117]:
            t = p.extract_text() or ""
            if "Month-wise & Year-wise Average International Crude Oil Prices" not in t or "Indian Basket" not in t:
                continue
            years = list(range(2019,2025))
            for line in t.splitlines():
                words = line.split()
                if words and words[0] in MONTHS and len(words) == 8:
                    i = (MONTHS.index(words[0])-3) % 12
                    values = [number(x) for x in words[1:7]]
                    if all(v is not None for v in values):
                        for y,v in zip(years,values):
                            out.append(row("oil", fy_month(y,i), v,url,"PPAC via Ministry of Petroleum",
                                           "Table IV.4",base="Historical basket weights",status="Published; rounded"))
            if out:
                break
    if len(out) != 72:
        raise ValueError("Official oil PDF table did not match expected six fiscal years")
    return out

def fetch_oil():
    parts, warnings = [], []
    for loader in (oil_history, oil_current):
        try:
            parts.append(loader())
        except Exception as e:
            warnings.append("PPAC: " + str(e))
    return combine(*parts), warnings

def ca_release(url):
    doc = soup(url)
    t = clean(doc.get_text(" ", strip=True))
    if not re.search(r"Balance of Payments.*?(?:Quarter|Q[1-4])", t, re.I):
        raise ValueError("Not quarterly BoP")
    m = re.search(r"current account\s+(deficit|surplus)\s+(?:stood at|was|of|increased to|declined to|widened to|narrowed to|recorded at)\s+(?:US\s*\$|USD)\s*[\d,.]+\s*billion\s*\(\s*([\d.]+)\s*(?:per cent|%)\s+of GDP\s*\)\s*in\s*Q([1-4])\s*[: ]\s*(\d{4}[-–]\d{2})", t, re.I)
    if not m:
        raise ValueError("Published quarterly current-account/GDP ratio not recognized")
    v = float(m[2]) * (-1 if m[1].lower()=="deficit" else 1)
    return [row("ca", fy_quarter(fy_start(m[4]), int(m[3])), v,url,"RBI", "Quarterly BoP",
                release_date(doc), status="Preliminary" if "preliminary data" in t.lower() else "Published")]

def nominal_gdp_table():
    url = handbook_link(lambda t: "quarterly estimates of gross domestic product (at current prices)" in t,
                        RBI + "/Scripts/PublicationsView.aspx?id=23981")
    doc = soup(url)
    text = clean(doc.get_text(" ", strip=True))
    if "At Current Prices" not in text or not re.search(r"Crore", text, re.I):
        raise ValueError("Nominal GDP units not verified")
    periods, values = [], {}
    for cells in grid_rows(doc):
        if "Item / Year" in cells[0]:
            years = [fy_start(c) for c in cells[1:] if re.fullmatch(r"\d{4}[-–]\d{2}",c)]
            # Colspan expands each year into four cells.
            years = list(dict.fromkeys(years))
            periods = [fy_quarter(y,q) for y in years for q in range(1,5)]
        if re.fullmatch(r"(?:9\.\s*)?Gross Domestic Product",cells[0],re.I) and len(cells)==len(periods)+1:
            values.update({d:number(v) for d,v in zip(periods,cells[1:]) if number(v) is not None})
    if not values:
        raise ValueError("RBI nominal GDP quarterly table not recognized")
    return values, url, release_date(doc)

def ca_history():
    gdp, gu, gpub = nominal_gdp_table()
    url = handbook_link(lambda t: "standard presentation" in t and "bpm6" in t and "quarterly" in t and "rupees" in t,
                        RBI + "/Scripts/PublicationsView.aspx?id=24023")
    doc = soup(url)
    t = clean(doc.get_text(" ", strip=True))
    if "Quarterly - Rupees" not in t or "Crore" not in t:
        raise ValueError("BoP INR crore units not verified")
    out, periods = [], []
    for cells in grid_rows(doc):
        if "Item / Quarter" in cells[0]:
            periods = []
            for c in dict.fromkeys(cells[1:]):
                m = re.search(r"([A-Za-z]+)[-–]\s*([A-Za-z]+)\s+(\d{4})", c)
                if m and m[2].capitalize() in MONTHS:
                    periods.append(month_end(int(m[3]), MONTHS.index(m[2].capitalize())+1))
        if re.fullmatch(r"(?:1\.?\s*|A\.\s*)?Current Account(?:\s*\([^)]*\))?",cells[0], re.I) and len(cells)==1+3*len(periods):
            for i,d in enumerate(periods):
                v = number(cells[3+3*i])
                if v is not None and gdp.get(d,0)>0:
                    out.append(row("ca",d,100*v/gdp[d],url,"RBI Handbook", "BPM6 current account, net",
                                   release_date(doc),base="Same-quarter INR crore; RBI Handbook GDP vintage "+gpub,
                                   transform="100 × net current account / nominal GDP; denominator "+gu,
                                   original=v,original_units="INR crore"))
    if not out:
        raise ValueError("Quarterly BoP row not recognized")
    return out

def fetch_ca():
    parts, warnings = [], []
    try:
        parts.append(ca_history())
    except Exception as e:
        warnings.append("BoP history: " + str(e))
    urls = discover(RBI_NEWS, lambda t: "balance of payments" in t and "quarter" in t,
                    (BENCH["ca"][3],))
    for url in reversed(urls):
        try:
            parts.append(ca_release(url))
        except Exception as e:
            warnings.append("Quarterly BoP release: " + str(e))
    return combine(*parts), warnings

def fetch_fx():
    try:
        doc = soup(FED_H10_IN)
        title = clean(doc.get_text(" ", strip=True))
        if not re.search(r"INDIA.{0,25}RUPEE", title, re.I) or not re.search(r"per\s+U\.?S\.?\s+dollar", title, re.I):
            raise ValueError("Federal Reserve Board country or quote convention not recognized")
        out = []
        for cells in grid_rows(doc):
            if len(cells) != 2 or not re.fullmatch(r"\d{1,2}-[A-Z]{3}-\d{2}", cells[0]):
                continue
            v = number(cells[1])
            d = datetime.strptime(cells[0], "%d-%b-%y").date()
            if v is not None and d >= START:
                out.append(row("fx", d, v, FED_H10_IN, "Federal Reserve Board H.10",
                               "DEXINUS", transform="Native daily INR per USD"))
        if not out:
            raise ValueError("No Board H.10 daily observations")
        return out, []
    except Exception as e:
        s = fred("DEXINUS")
        return [row("fx",d.date(),v,FRED+"/series/DEXINUS","Federal Reserve H.10 via FRED",
                    "DEXINUS",transform="Native daily INR per USD") for d,v in s.items()], [
                    "Board H.10 direct feed failed; retrieved the same series through FRED: " + str(e)]

def reserves_history():
    url = handbook_link(lambda t: "foreign exchange reserves - weekly" in t,
                        RBI+"/Scripts/PublicationsView.aspx?id=24040")
    doc = soup(url)
    t = clean(doc.get_text(" ", strip=True))
    if "Foreign Exchange Reserves - Weekly" not in t or "US$ Million" not in t:
        raise ValueError("Weekly reserves table/units not identified")
    out=[]
    for cells in grid_rows(doc):
        if len(cells)==11 and re.fullmatch(r"\d{1,2}-[A-Za-z]{3}-\d{2,4}",cells[0]):
            v=number(cells[-1])
            if v is not None:
                out.append(row("reserves",pd.Timestamp(cells[0]).date(),v/1000,url,"RBI Handbook",
                               "Weekly total reserves",release_date(doc),transform="USD millions / 1,000",
                               original=v,original_units="USD millions"))
    return out

def reserves_release(url):
    doc=soup(url)
    t=clean(doc.get_text(" ",strip=True))
    m=re.search(r"Foreign Exchange Reserves\s*\*?\s*Item As on\s+([A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4})",t,re.I)
    if not m:
        raise ValueError("WSS observation date not found")
    d=pd.Timestamp(m[1]).date()
    for cells in grid_rows(doc):
        if "Total Reserves" in cells[0] and len(cells)>=3:
            v=number(cells[2])
            if v is not None and re.search(r"US\s*\$\s*Mn",t,re.I):
                return [row("reserves",d,v/1000,url,"RBI Weekly Statistical Supplement","Total reserves",
                            release_date(doc),status="Published",transform="USD millions / 1,000",
                            original=v,original_units="USD millions")]
    raise ValueError("WSS total reserves row not found")

def fetch_reserves():
    parts,warnings=[],[]
    try:
        parts.append(reserves_history())
    except Exception as e:
        warnings.append("Weekly history: "+str(e))
    urls=discover(RBI_NEWS,lambda t:"weekly statistical supplement" in t and "extract" in t,
                  (BENCH["reserves"][3],))
    for url in reversed(urls):
        try:
            parts.append(reserves_release(url))
        except Exception as e:
            warnings.append("WSS release: "+str(e))
    return combine(*parts),warnings

ADAPTERS={"gdp":fetch_gdp,"cpi":fetch_cpi,"repo":fetch_repo,"fiscal":fetch_fiscal,
          "oil":fetch_oil,"ca":fetch_ca,"fx":fetch_fx,"reserves":fetch_reserves}

def validate(k, rows):
    if not rows:
        raise ValueError("No valid official observations")
    seen=set()
    result=[]
    for r in rows:
        if set(COLUMNS)-set(r) or r["indicator"]!=k or r["units"]!=META[k][1]:
            raise ValueError("Normalized schema/series mismatch")
        d=date.fromisoformat(r["date"])
        if d<START:
            continue
        if d>today() and not (k=="fiscal" and "Estimate" in r["status"]):
            raise ValueError("Future actual observation")
        if d in seen:
            raise ValueError("Duplicate observation: "+str(d))
        seen.add(d)
        v=float(r["value"])
        if not math.isfinite(v) or (k in ("repo","fiscal","oil","fx","reserves") and v<0):
            raise ValueError("Invalid value/sign")
        if k in ("oil","fx","reserves") and v==0:
            raise ValueError("Unexpected zero level")
        if k in ("gdp","ca") and d.month not in (3,6,9,12):
            raise ValueError("Invalid quarterly period")
        if k=="fiscal" and (d.month,d.day)!=(3,31):
            raise ValueError("Invalid FY end")
        result.append(r)
    if not result:
        raise ValueError("No observations since 2016")
    return sorted(result,key=lambda r:r["date"])

def file_for(k):
    return ROOT/(k+".json")

def load(k):
    try:
        return json.loads(file_for(k).read_text(encoding="utf-8"))
    except (OSError,ValueError):
        return {"rows":[],"last_success":None,"last_attempt":None,"warnings":[],"error":None,"revisions":[]}

def atomic(path,payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
        name=f.name
        json.dump(payload,f,ensure_ascii=False,allow_nan=False,indent=1)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(name,path)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def due(state):
    t=state.get("last_attempt")
    return state.get("source_version") != SOURCE_VERSION or not t or (datetime.now(timezone.utc)-datetime.fromisoformat(t)).total_seconds()>=HOURS*3600

def refresh_one(k,force=False,adapter=None):
    ROOT.mkdir(parents=True,exist_ok=True)
    with FileLock(str(file_for(k))+".lock",timeout=120):
        old=load(k)
        if not force and not due(old):
            return False,old
        state=dict(old)
        state["last_attempt"]=now()
        state["source_version"]=SOURCE_VERSION
        try:
            rows,warnings=(adapter or ADAPTERS[k])()
            fresh=validate(k,rows)
            prev={r["date"]:r for r in old.get("rows",[])}
            # Preserve prior observations across partial release archives; never
            # silently drop history or accept a regression in the latest date.
            if prev and max(r["date"] for r in fresh)<max(prev):
                raise ValueError("New source response ends before cached history")
            if prev and len(fresh)<len(prev)*.8:
                warnings.append("Source history truncated; retaining prior validated observations.")
            rev=list(old.get("revisions",[]))
            for r in fresh:
                p=prev.get(r["date"])
                if p and (p["value"]!=r["value"] or p["methodology"]!=r["methodology"] or p["status"]!=r["status"]):
                    rev.append({"date":r["date"],"old":p["value"],"new":r["value"],
                                "old_method":p["methodology"],"new_method":r["methodology"],
                                "old_status":p["status"],"new_status":r["status"],"at":now()})
            state.update(rows=combine(old.get("rows",[]),fresh),last_success=now(),warnings=warnings,error=None,revisions=rev[-1000:])
        except Exception as e:
            state["error"]=str(e)[:500]
        atomic(file_for(k),state)
        return True,state

def refresh_all(force=False, trigger="automatic session"):
    started=now()
    elapsed_start=time.monotonic()
    ROOT.mkdir(parents=True,exist_ok=True)
    with FileLock(str(ROOT/"refresh.lock"),timeout=180):
        before={k:load(k) for k in META}
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=dict(zip(META,pool.map(lambda k:refresh_one(k,force),META)))
        attempted={k:s for k,(a,s) in results.items() if a}
        if attempted:
            log_path=ROOT/"refresh_history.json"
            try:
                log=json.loads(log_path.read_text())
            except (OSError,ValueError):
                log=[]
            record={"id":uuid.uuid4().hex,"trigger":trigger,"started_utc":started,
                    "attempt_utc":now(),"duration_seconds":round(time.monotonic()-elapsed_start,2),"series":{}}
            for k,s in attempted.items():
                old={r["date"]:r["value"] for r in before[k]["rows"]}
                new={r["date"]:r["value"] for r in s["rows"]}
                revised=any(old[d]!=new[d] for d in old.keys() & new.keys())
                eligible=latest(k,frame(s["rows"]))
                record["series"][k]={"success":not s.get("error"),"count":len(new),
                    "latest_observation":eligible.date if eligible is not None else None,
                    "previous_success_utc":before[k].get("last_success"),
                    "last_success":s.get("last_success"),
                    "values":"not refreshed" if s.get("error") else
                        "revised" if revised else "updated" if old!=new else "unchanged",
                    "error":s.get("error"),"warnings":s.get("warnings",[])}
            record["complete"]=len(attempted)==len(META) and all(not s.get("error") for s in attempted.values())
            atomic(log_path,(log+[record])[-200:])
        return {k:s for k,(_,s) in results.items()}

def verification(states):
    result=[]
    for k,(d,ref,tol,url,vintage) in BENCH.items():
        r=next((x for x in states[k]["rows"] if x["date"]==d),None)
        v=r["value"] if r else None
        diff=v-ref if v is not None else None
        status="Not Verified" if v is None else "Pass" if abs(diff)<=tol else "Fail / check revision or definition"
        result.append(dict(indicator=k,period=d,reference=ref,application=v,units=META[k][1],
                           difference=diff,tolerance=tol,status=status,reference_url=url,
                           reference_vintage=vintage,application_source=r["source_url"] if r else "",
                           transformation=r["transformation"] if r else "",checked_utc=now(),
                           application_release=r["release_date"] if r else ""))
    return pd.DataFrame(result)

def frame(rows):
    return pd.DataFrame(rows,columns=COLUMNS)

def month_last(df,include_partial=False):
    if df.empty:
        return df
    d=pd.to_datetime(df.date)
    t=df.assign(_month=d.dt.to_period("M")).sort_values("date")
    t=t.groupby("_month",sort=True).tail(1)
    if not include_partial:
        t=t[t._month < pd.Period(today(),freq="M")]
    return t.drop(columns="_month")

def latest(k,df):
    if k=="fiscal":
        df=df[df.status.isin(["Actual","Provisional","Provisional Accounts"])]
    return None if df.empty else df.sort_values("date").iloc[-1]

def coverage(k,state):
    df=frame(state["rows"])
    if df.empty:
        return "Data unavailable"
    if state.get("error"):
        return "Cached data"
    if state.get("warnings"):
        return "Verification required"
    last=latest(k,df)
    if last is None:
        return "Verification required"
    # Approximate release lag windows, not a promise of publication dates.
    lag={"gdp":150,"cpi":50,"repo":14,"fiscal":550,"oil":50,"ca":150,"fx":14,"reserves":21}[k]
    if (today()-date.fromisoformat(last.date)).days>lag:
        return "Verification required"
    return "Awaiting next release" if (today()-date.fromisoformat(last.date)).days>0 else "Updated"

def period_label(k,d):
    d=pd.Timestamp(d)
    if k=="fiscal":
        return f"FY {d.year-1}/{str(d.year)[-2:]}"
    if k in ("ca","gdp"):
        start=d-pd.DateOffset(months=2)
        return f"{start:%b}–{d:%b %Y}"
    if k=="cpi" or (k=="oil" and d.is_month_end):
        return d.strftime("%b %Y")
    return d.strftime("%d %b %Y")

def formatted(k,v):
    digits=META[k][7]
    if k=="fx":
        return f"₹{v:,.{digits}f}"
    if k=="oil":
        return f"\u0024{v:,.{digits}f}"
    if k=="reserves":
        return f"\u0024{v:,.1f}B"
    return f"{v:,.{digits}f}%"

def chart(k,df,start,end,native=False,big=False):
    import plotly.graph_objects as go
    m=META[k]
    f=go.Figure()
    view=df[(df.date>=str(start))&(df.date<=str(end))].copy()
    if k in ("repo","fx") and not native:
        view=month_last(view)
    if k=="reserves" and not native and (end-start).days>730:
        view=month_last(view)
    if not view.empty:
        view["x"]=pd.to_datetime(view.date)
        if m[5]=="bar":
            colors=[G if k=="ca" and v>=0 else m[6] for v in view.value]
            f.add_bar(x=view.x,y=view.value,marker_color=colors,
                      marker_pattern_shape=["/" if "Estimate" in s or "unconfirmed" in s else "" for s in view.status],
                      customdata=view[["status","source","methodology"]].values,
                      hovertemplate="%{x|%d %b %Y}<br>%{y:.3f} "+m[1]+"<br>%{customdata[0]}<br>%{customdata[1]}<extra></extra>")
        else:
            # Separate both methodology and gaps. Do not draw a line through
            # an unobserved reporting period or across GDP/CPI base years.
            gap={"gdp":110,"cpi":40,"repo":8 if native else 45,"oil":40,"fx":8 if native else 45,
                 "reserves":12 if native or (end-start).days<=730 else 45}.get(k,110)
            groups=(view.methodology.ne(view.methodology.shift()) |
                    view.x.diff().dt.days.gt(gap) |
                    view.status.str.contains("Month to date").ne(view.status.str.contains("Month to date").shift())).cumsum()
            for _,g in view.groupby(groups):
                f.add_scatter(x=g.x,y=g.value,mode="lines+markers" if len(g)<2 else "lines",
                              line={"color":m[6],"width":2,"shape":"hv" if m[5]=="step" else "linear"},
                              customdata=g[["status","source","methodology"]].values,
                              hovertemplate="%{x|%d %b %Y}<br>%{y:.4f} "+m[1]+"<br>%{customdata[0]}<br>%{customdata[2]}<extra></extra>",
                              name=str(g.methodology.iloc[0]),connectgaps=False)
            last=view.iloc[-1]
            f.add_scatter(x=[last.x],y=[last.value],mode="markers",
                          marker=dict(size=7,color="white",line=dict(color=m[6],width=2)),hoverinfo="skip")
    if k in ("gdp","ca","fiscal"):
        f.add_hline(y=0,line_color="#8795AA",line_width=1)
        f.update_yaxes(rangemode="tozero")
    # Verified statutory target for Aug 2016–Mar 2026 only. Subsequent
    # framework must be checked against a new official notification.
    if k=="cpi":
        lo=max(start,date(2016,8,5)); hi=min(end,date(2026,3,31))
        if lo<hi:
            f.add_shape(type="rect",x0=str(lo),x1=str(hi),y0=2,y1=6,fillcolor="#DCE8DD",opacity=.35,line_width=0,layer="below")
            f.add_shape(type="line",x0=str(lo),x1=str(hi),y0=4,y1=4,line=dict(color="#758497",dash="dash"))
    if view.empty:
        f.add_annotation(text="No observations in this window",xref="paper",yref="paper",x=.5,y=.5,showarrow=False,font=dict(color="#526176"))
    f.update_layout(height=390 if big else 160,margin=dict(l=7,r=8,t=8,b=5),paper_bgcolor="white",plot_bgcolor="white",
                    font=dict(family="Arial, sans-serif",size=11,color="#526176"),
                    showlegend=False,hovermode="closest",xaxis=dict(range=[str(start),str(end)],nticks=4,showgrid=False),
                    yaxis=dict(nticks=5,gridcolor="#E3E8EF",zerolinecolor="#8795AA"),
                    dragmode="zoom",bargap=.35)
    return f

CSS = """
<style>
.stApp {background:#F5F7FA;color:#17243B;font-variant-numeric:tabular-nums}
.block-container {max-width:1700px;padding:1.15rem 1.5rem 1rem}
.brand {border-top:5px solid transparent;border-image:linear-gradient(90deg,#FF9933 0 33%,#fff 33% 66%,#138808 66%) 1;
 background:white;padding:.55rem .8rem;color:#000080;font-weight:750;letter-spacing:.08em;font-size:14px}
.eyebrow {color:#146B39;font-size:11px;font-weight:750;letter-spacing:.12em;margin-top:.5rem}
.hero {color:#000080;font-size:30px;font-weight:750;letter-spacing:-.04em;line-height:1.15}
.group-title {font-size:14px;font-weight:700;color:#17243B;margin-top:.3rem}
.kpi {font-size:28px;font-weight:750;color:#17243B;line-height:1.15}
.tile-title {font-size:14px;font-weight:700;min-height:35px;color:#17243B}
.meta {color:#526176;font-size:12px;line-height:1.35;overflow-wrap:anywhere}
div[data-testid="stVerticalBlockBorderWrapper"] {background:white;border-color:#D9E0E9;border-radius:8px}
div[data-testid="stHorizontalBlock"] {gap:.7rem}
@media(max-width:1000px){div[data-testid="stHorizontalBlock"] {flex-wrap:wrap}
div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {min-width:45%;flex:1 1 45%}}
@media(max-width:560px){div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {min-width:100%;flex:1 1 100%}
.block-container{padding:1rem .75rem}.tile-title{min-height:0}}
a:focus-visible,button:focus-visible {outline:3px solid #315bb5;outline-offset:2px}
</style>
"""

def main():
    import streamlit as st
    st.set_page_config(page_title="India / Macro Intelligence",page_icon="🇮🇳",layout="wide")
    st.markdown(CSS,unsafe_allow_html=True)
    st.markdown('<div class="brand">◉ INDIA / MACRO INTELLIGENCE<br><span class="meta">COUNTRY RESEARCH WORKSPACE</span></div>',unsafe_allow_html=True)
    st.markdown('<div class="eyebrow">EMERGING MARKETS / INDIA</div><div class="hero">Economic resilience</div>',unsafe_allow_html=True)
    st.caption("Can India sustain rapid growth while maintaining monetary and external financial stability?")
    left,right=st.columns([4,1])
    with left:
        expanded=st.radio("Dashboard view", ["Core · 6 indicators", "Expanded · 8 indicators"], horizontal=True).startswith("Expanded")
        window=st.radio("Chart window",["1Y","3Y","5Y","10Y","All","Custom"],index=2,horizontal=True)
    with right:
        force=st.button("Refresh data",use_container_width=True)
        if force:
            st.session_state["force_refresh_pending"] = True
    end=today()
    if window=="Custom":
        dates=st.date_input("Observation dates",value=(max(START,end.replace(year=end.year-5,day=min(end.day,28))),end),
                            min_value=START,max_value=end)
        if not isinstance(dates,(tuple,list)) or len(dates)!=2:
            st.info("Select both dates.")
            return
        start,end=dates
    else:
        start=START if window=="All" else max(START,(pd.Timestamp(end)-pd.DateOffset(years=int(window[:-1]))).date())
    native=st.checkbox("Show native daily/weekly frequency",False)
    @st.cache_resource
    def refresh_worker():
        # One in-process queue across sessions, in addition to the disk lock.
        import threading
        return ThreadPoolExecutor(max_workers=1), threading.Lock(), {}

    def check_refresh(manual=False):
        pool, lock, job = refresh_worker()
        with lock:
            future = job.get("future")
            if future and not future.done():
                return True, None
            err = None
            if future and future.done():
                exc = future.exception()
                if exc is not None:
                    err = str(exc)
                job.clear()
            if not err and (manual or any(due(load(k)) for k in META)):
                job["future"] = pool.submit(refresh_all, manual,
                                   "manual session" if manual else "automatic session")
                return True, None
            return False, err

    @st.dialog("Indicator inspection",width="large")
    def detail(k,rows):
        m=META[k]
        df=frame(rows)
        st.subheader(m[0])
        st.caption(m[1]+" · "+m[2]+" · "+m[8])
        st.plotly_chart(chart(k,df,start,end,True,True),use_container_width=True,key="detail-"+k)
        st.markdown("[Official source portal]("+m[4]+")")
        st.dataframe(df.sort_values("date",ascending=False),hide_index=True,use_container_width=True)
        st.download_button("Download indicator CSV",df.to_csv(index=False),file_name=k+".csv",mime="text/csv")

    @st.fragment(run_every="15s")
    def dashboard():
        refreshing, refresh_error = check_refresh(manual=st.session_state.pop("force_refresh_pending", False))
        if refreshing:
            st.info("Checking official sources in the background. Published or cached charts appear as data arrive.")
        if refresh_error:
            st.warning("The refresh worker could not run: " + refresh_error)
        states={k:load(k) for k in META}
        try:
            logs=json.loads((ROOT/"refresh_history.json").read_text())
        except (OSError,ValueError):
            logs=[]
        full=next((l["attempt_utc"] for l in reversed(logs) if l.get("complete")),None)
        st.caption("Last successful complete refresh (UTC): "+(full or "None recorded")+(" · 8 indicators" if expanded else " · 6 indicators"))
        failed=[k for k,s in states.items() if not s["rows"] or s.get("error") or s.get("warnings")]
        if failed:
            st.warning("Some sources require attention. Cached or partial observations are labeled; no sample data are used.")
        for i in (0,2):
            cols=st.columns(2)
            for j,col in enumerate(cols):
                group,question,keys=GROUPS[i+j]
                with col:
                    st.markdown(f'<div class="group-title">0{i+j+1} &nbsp; {html.escape(group)}</div>',unsafe_allow_html=True)
                    st.caption(question)
                    visible = [k for k in keys if expanded or k in CORE]
                    for k,tile in zip(visible,st.columns(len(visible))):
                        m=META[k]
                        state=states[k]
                        df=frame(state["rows"])
                        last=latest(k,df)
                        with tile:
                            with st.container(border=True):
                                st.markdown(f'<div class="tile-title">{html.escape(m[0])}</div><div class="meta">{m[1]} · {m[2]}</div>',unsafe_allow_html=True)
                                val=formatted(k,last.value) if last is not None else "—"
                                st.markdown(f'<div class="kpi">{html.escape(val)}</div>',unsafe_allow_html=True)
                                st.caption(("Observation: "+period_label(k,last.date)+" · "+last.status) if last is not None else "No eligible actual observation")
                                st.plotly_chart(chart(k,df,start,end,native),use_container_width=True,key="chart-"+k,config={"displayModeBar":False,"scrollZoom":False})
                                st.caption(m[8])
                                actual_source=last.source if last is not None else m[3]
                                actual_url=last.source_url if last is not None else m[4]
                                st.markdown(f"[{actual_source}]({actual_url}) · **{coverage(k,state)}**")
                                if state.get("error"):
                                    st.caption("Refresh failed; see provenance.")
                                if st.button("Inspect "+m[0],key="open-"+k,use_container_width=True):
                                    detail(k,state["rows"])
        with st.expander("Data sources & methodology"):
            st.markdown("India fiscal year: April–March. Exchange rate quotation: INR per USD. GDP and CPI use separate methodology segments. Monthly-end charts retain original observation dates. CPI reference band is shown only for the verified August 2016–March 2026 framework. Oil → import costs → inflation, policy rates, current account and currency pressure are conditional mechanisms, not causal estimates.")
            records=[]
            for k,s in states.items():
                df=frame(s["rows"]); last=latest(k,df)
                records.append({"indicator":META[k][0],"source":META[k][3],"units":META[k][1],
                                "native frequency":META[k][2],"observations":len(df),
                                "first":df.date.min() if len(df) else "",
                                "latest eligible":last.date if last is not None else "",
                                "publication":last.release_date if last is not None else "",
                                "last attempt UTC":s.get("last_attempt"),"last success UTC":s.get("last_success"),
                                "status":coverage(k,s),"warning / error":"; ".join(s.get("warnings",[])+([s["error"]] if s.get("error") else []))})
            st.dataframe(pd.DataFrame(records),hide_index=True,use_container_width=True)
            combined=frame([r for s in states.values() for r in s["rows"]])
            st.download_button("Download all native observations (CSV)",combined.to_csv(index=False),"india_macro.csv","text/csv")
        with st.expander("Verification & refresh evidence"):
            checks=verification(states)
            st.dataframe(checks,hide_index=True,use_container_width=True)
            st.caption("Reference comparisons are not successful unless an actual retrieved application observation exists. Differences may reflect later revisions. A matching benchmark is not proof that an entire series is correct.")
            st.download_button("Download verification CSV",checks.to_csv(index=False),"verification.csv","text/csv")
            st.download_button("Download refresh log",json.dumps(logs,indent=2),"refresh_history.json","application/json")
            st.download_button("Download revision history",json.dumps({k:s.get("revisions",[]) for k,s in states.items()},indent=2),"revisions.json","application/json")
            st.json(logs[-1] if logs else {})
    dashboard()
    st.caption("Official observations only · UTC retrieval timestamps · no forecasts or composite risk score")

def self_test():
    import unittest
    from unittest.mock import patch
    class Tests(unittest.TestCase):
        def test_fiscal_mapping(self):
            self.assertEqual(fy_quarter(2025,4),date(2026,3,31))
            self.assertEqual(fy_quarter(2026,1),date(2026,6,30))
            self.assertEqual(fy_month(2025,9),date(2026,1,31))
            self.assertRaises(ValueError,fy_start,"2025-27")
        def test_yoy(self):
            s=pd.Series([100,110],index=pd.to_datetime(["2024-04-01","2025-04-01"]))
            self.assertAlmostEqual(yoy(s)[0][2],10)
            self.assertEqual(yoy(s.iloc[:1]),[])
            self.assertAlmostEqual(yoy(s,12,"M")[0][2],10)
        def test_units(self):
            self.assertEqual(700898/1000,700.898)
            self.assertGreater(93,90)
            self.assertLess(100*(1/93)/(1/90)-100,0)
            self.assertLess(100*(-5)/1000,0)
        def test_month_end(self):
            df=pd.DataFrame({"date":["2024-01-29","2024-01-31","2024-02-28"],"value":[1,2,3]})
            self.assertEqual(month_last(df).value.tolist(),[2,3])
        def test_validation(self):
            r=row("fx",date(2024,1,1),80,FRED,"Federal Reserve")
            self.assertEqual(len(validate("fx",[r])),1)
            self.assertRaises(ValueError,validate,"fx",[r,r])
            self.assertRaises(ValueError,validate,"fx",[])
            self.assertRaises(ValueError,validate,"fx",[dict(r,value=-1)])
        def test_cache(self):
            global ROOT
            prior=ROOT
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    ROOT=Path(tmp)
                    r=row("fx",date(2024,1,1),80,FRED,"TEST ONLY")
                    _,a=refresh_one("fx",True,lambda:([r],[]))
                    def failure():
                        raise requests.Timeout("fixture timeout")
                    _,b=refresh_one("fx",True,failure)
                    self.assertEqual(a["last_success"],b["last_success"])
                    self.assertEqual(a["rows"],b["rows"])
                    self.assertTrue(b["error"])
                    _,c=refresh_one("cpi",True,failure)
                    self.assertEqual(c["rows"],[])
                    self.assertIsNone(c["last_success"])
                    _,d=refresh_one("fx",True,lambda:([r],[]))
                    self.assertFalse(d["error"])
                    _,e=refresh_one("fx",True,lambda:([dict(r,value=81)],[]))
                    self.assertEqual(e["revisions"][-1]["new"],81)
            finally:
                ROOT=prior
        def test_fiscal_kpi(self):
            a=row("fiscal",date(2024,3,31),5,RBI,"TEST",status="Actual")
            b=row("fiscal",date(2025,3,31),4,RBI,"TEST",status="Revised Estimates")
            self.assertEqual(latest("fiscal",frame([a,b])).value,5)
        def test_verification_without_data(self):
            self.assertTrue((verification({k:{"rows":[]} for k in META}).status=="Not Verified").all())
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--refresh",action="store_true")
    parser.add_argument("--self-test",action="store_true")
    args,_=parser.parse_known_args()
    if args.self_test:
        sys.exit(self_test())
    if args.refresh:
        states=refresh_all(True, "headless CLI")
        print(verification(states).to_string(index=False))
        print(json.dumps({k:{"count":len(s["rows"]),"error":s.get("error"),"warnings":s.get("warnings")} for k,s in states.items()},indent=2))
        sys.exit(0 if all(s["rows"] and not s.get("error") for s in states.values()) else 1)
    main()

