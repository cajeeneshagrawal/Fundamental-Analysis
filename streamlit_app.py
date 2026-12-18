"""Streamlit Community Cloud Dashboard for NSE & BSE Listed Equity Fundamentals."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html
import json
import re
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

from extractor import extract_all, fetch_company_detail, sync_live_prices
from scoring import STYLE_WEIGHTS, score_dataframe

DATA_DIR = Path(__file__).resolve().parent / "data"
CSV_PATH = DATA_DIR / "companies_master.csv"
META_PATH = DATA_DIR / "metadata.json"
ALERTS_PATH = DATA_DIR / "alerts.json"

st.set_page_config(
    page_title="India NSE & BSE Equity Fundamentals Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
      .block-container { padding-top: 2.3rem; padding-bottom: 2rem; }
      header[data-testid="stHeader"] { height: 2.2rem; background: transparent; }
      section[data-testid="stSidebar"] { background-color: #121a29; border-right: 1px solid #25344d; }
      section[data-testid="stSidebar"] .block-container { padding-top: 0.7rem; }
      section[data-testid="stSidebar"] div[data-testid="stVerticalBlock"] { gap: 0.45rem; }
      section[data-testid="stSidebar"] button[data-testid="stNumberInputStepDown"],
      section[data-testid="stSidebar"] button[data-testid="stNumberInputStepUp"] { display: none; }
      section[data-testid="stSidebar"] label { font-size: 11.5px !important; margin-bottom: 2px !important; }
      section[data-testid="stSidebar"] input { font-size: 12.5px !important; }
      div[data-testid="stMetric"] {
        background-color: #121a29;
        border: 1px solid #25344d;
        border-radius: 10px;
        padding: 10px 14px;
      }
      div[data-testid="stRadio"] > div[role="radiogroup"] { gap: 8px; }
      div[data-testid="stRadio"] label {
        background: #121a29;
        border: 1px solid #25344d;
        border-radius: 8px;
        padding: 5px 12px;
      }
      .sig-card-box {
        background-color: #121a29;
        border: 1px solid #25344d;
        border-radius: 10px;
        padding: 12px 14px;
        margin-bottom: 10px;
      }
      .pill-buy { background: rgba(16,185,129,0.2); color: #10b981; padding: 2px 8px; border-radius: 6px; font-weight: 700; font-size: 12px; }
      .pill-sell { background: rgba(239,68,68,0.2); color: #ef4444; padding: 2px 8px; border-radius: 6px; font-weight: 700; font-size: 12px; }
      .pill-hold { background: rgba(148,163,184,0.2); color: #cbd5e1; padding: 2px 8px; border-radius: 6px; font-weight: 700; font-size: 12px; }
      .sb-meta-row { display: flex; justify-content: space-between; font-size: 12px; color: #8ea3c2; margin-bottom: 3px; }
      .sb-meta-row strong { color: #e6edf7; }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=3600, show_spinner=False)
def load_data() -> tuple[pd.DataFrame, Dict]:
    if not CSV_PATH.exists():
        extract_all(DATA_DIR)
    str_cols = {
        "primarySymbol": str,
        "name": str,
        "isin": str,
        "exchange": str,
        "nseSymbol": str,
        "bseCode": str,
        "bseSymbol": str,
        "bseGroup": str,
        "sector": str,
        "industry": str,
    }
    df = pd.read_csv(CSV_PATH, dtype=str_cols, encoding="utf-8-sig") if CSV_PATH.exists() else pd.DataFrame()
    if not df.empty:
        for col in (
            "promoterChange3MPct", "promoterChange6MPct", "fiiChange3MPct", "fiiChange6MPct",
            "diiChange3MPct", "diiChange6MPct", "instChange3MPct", "instChange6MPct",
            "mfHoldingPct", "mfChange3MPct", "mfChange6MPct", "insuranceHoldingPct",
            "promoterHoldingPct", "promoterPledgedOfHoldingPct", "promoterPledgedTotalPct",
            "marketCapCr", "debtToEquity", "roce", "peRatio", "price",
        ):
            if col not in df.columns:
                df[col] = pd.NA
            else:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        unp = (df["promoterHoldingPct"] - df["promoterPledgedTotalPct"]).clip(lower=0.0)
        unp = unp.where(df["promoterPledgedTotalPct"].notna(), df["promoterHoldingPct"].where(df["promoterPledgedOfHoldingPct"] == 0, pd.NA))
        df["unpledgedPromoterPct"] = unp.round(2)
        df["pledgedValueCr"] = ((df["marketCapCr"] * df["promoterPledgedTotalPct"]) / 100.0).round(2)
        df["unpledgedOfPromoterPct"] = (100.0 - df["promoterPledgedOfHoldingPct"]).clip(lower=0.0).round(2)
        df["unpledgedValueCr"] = ((df["marketCapCr"] * df["unpledgedPromoterPct"]) / 100.0).round(2)

        def _risk_tier(v: Any) -> str:
            if pd.isna(v):
                return "No Data"
            fv = float(v)
            if fv == 0:
                return "Clean 0%"
            if fv >= 50:
                return "Critical ≥50%"
            if fv >= 25:
                return "High 25–50%"
            if fv >= 10:
                return "Moderate 10–25%"
            return "Low <10%"

        def _unpl_tier(r: pd.Series) -> str:
            prom = r.get("promoterHoldingPct")
            pl = r.get("promoterPledgedOfHoldingPct")
            unp_eq = r.get("unpledgedPromoterPct")
            if pd.isna(prom) or float(prom) <= 0:
                return "No Prom / Institutional"
            if pd.notna(pl) and float(pl) == 0:
                if pd.notna(unp_eq) and float(unp_eq) >= 50:
                    return "Fortress ≥50% Clean"
                return "100% Unpledged"
            if pd.notna(pl) and float(pl) < 100:
                return "Partially Free"
            return "0% Free (Full Pledged)"

        df["pledgeRiskTier"] = df["promoterPledgedOfHoldingPct"].apply(_risk_tier)
        df["unpledgeTier"] = df.apply(_unpl_tier, axis=1)
    meta = json.loads(META_PATH.read_text(encoding="utf-8-sig")) if META_PATH.exists() else {}
    return df, meta


def _txt(v: object) -> str:
    if v is None or pd.isna(v):
        return "—"
    s = str(v).strip()
    return s if s else "—"


def _fnum(v: object, suffix: str = "", prefix: str = "", dec: int = 2) -> str:
    if v is None or pd.isna(v):
        return "—"
    return f"{prefix}{float(v):.{dec}f}{suffix}"


@st.cache_data(ttl=900, show_spinner=False)
def cached_company_detail(symbol: str, bse_code: str) -> Dict:
    return fetch_company_detail(symbol=symbol, bse_code=bse_code)


def fmt_cr(v: Optional[float]) -> str:
    if v is None or pd.isna(v):
        return "—"
    if abs(v) >= 100000:
        return f"₹{v / 100000:.2f}L Cr"
    return f"₹{v:,.1f} Cr"


def filter_exchange(df: pd.DataFrame, ex: str) -> pd.DataFrame:
    if ex == "All (NSE & BSE)":
        return df
    if ex == "All NSE Listed":
        return df[df["nseSymbol"].notna() & (df["nseSymbol"].astype(str).str.strip() != "")]
    if ex == "All BSE Listed":
        return df[df["bseCode"].notna() | df["bseSymbol"].notna()]
    return df[df["exchange"] == ex]


def filter_mcap(df: pd.DataFrame, tier: str) -> pd.DataFrame:
    if tier == "All Caps":
        return df
    mc = df["marketCapCr"]
    if tier == "MCap >= ₹500 Cr (Liquid)":
        return df[mc >= 500]
    if tier == "MCap >= ₹100 Cr":
        return df[mc >= 100]
    if tier == "Large Cap (> ₹20,000 Cr)":
        return df[mc > 20000]
    if tier == "Mid Cap (₹5,000 – ₹20,000 Cr)":
        return df[(mc > 5000) & (mc <= 20000)]
    if tier == "Small Cap (₹500 – ₹5,000 Cr)":
        return df[(mc >= 500) & (mc <= 5000)]
    if tier == "Micro Cap (< ₹500 Cr)":
        return df[mc < 500]
    return df


PRESET_DEFAULTS = {
    "All Companies": {},
    "Quality Compounders": {"k_roe": 18.0, "k_roce": 20.0, "k_de": 0.5, "k_fcf": 0.0, "k_pledge": 0.0},
    "High Growth Leaders": {"k_rev": 15.0, "k_pat": 20.0, "k_opm": 15.0},
    "Deep Value + FCF": {"k_pe_min": 1.0, "k_pe_max": 18.0, "k_pb": 2.5, "k_fcf": 0.0, "k_roe": 12.0},
    "Zero-Debt Cash Cows": {"k_de": 0.1, "k_fcf": 100.0, "k_roce": 15.0},
    "High Promoter Skin": {"k_prom": 60.0, "k_pledge": 0.0},
    "Promoter Pledge Monitor (>5%)": {},
}

NUMERIC_KEYS = ["k_eps", "k_opm", "k_rev", "k_pat", "k_roe", "k_roce", "k_pe_min", "k_pe_max", "k_pb", "k_de", "k_fcf", "k_prom", "k_pledge", "k_fii", "k_dii"]


def _apply_preset_cb() -> None:
    preset = st.session_state.get("k_preset", "All Companies")
    for k in NUMERIC_KEYS:
        st.session_state[k] = None
    for k, val in PRESET_DEFAULTS.get(preset, {}).items():
        st.session_state[k] = val


def _reset_screener_cb() -> None:
    st.session_state["k_search"] = ""
    st.session_state["k_preset"] = "All Companies"
    st.session_state["k_ex"] = "All (NSE & BSE)"
    st.session_state["k_sec"] = "All Sectors"
    st.session_state["k_mcap"] = "All Caps"
    st.session_state["k_price_min"] = None
    st.session_state["k_price_max"] = None
    for k in NUMERIC_KEYS:
        st.session_state[k] = None


def _reset_signals_cb() -> None:
    st.session_state["s_style"] = "balanced"
    st.session_state["s_search"] = ""
    st.session_state["s_action"] = "All Rated Signals"
    st.session_state["s_ex"] = "All (NSE & BSE)"
    st.session_state["s_sec"] = "All Sectors"
    st.session_state["s_mcap"] = "MCap >= ₹500 Cr (Liquid)"
    st.session_state["s_price_min"] = None
    st.session_state["s_price_max"] = None
    st.session_state["s_fii"] = None
    st.session_state["s_dii"] = None


def _reset_fii_cb() -> None:
    st.session_state["fii_search"] = ""
    st.session_state["fii_flow"] = "All Companies (With Data)"
    st.session_state["fii_ex"] = "All (NSE & BSE)"
    st.session_state["fii_sec"] = "All Sectors"
    st.session_state["fii_mcap"] = "All Caps"
    for k in ("fii_chg3m_min", "fii_chg3m_max", "dii_chg3m_min", "dii_chg3m_max", "fii_hold_min", "dii_hold_min", "fii_p_min", "fii_p_max"):
        st.session_state[k] = None


def _reset_pledge_cb() -> None:
    st.session_state["pl_search"] = ""
    st.session_state["pl_tier"] = "All Companies (With All Pledge Data)"
    st.session_state["pl_ex"] = "All (NSE & BSE)"
    st.session_state["pl_sec"] = "All Sectors"
    st.session_state["pl_mcap"] = "All Caps"
    for k in ("pl_pct_min", "pl_pct_max", "pl_prom_min", "pl_val_min", "pl_p_min", "pl_p_max"):
        st.session_state[k] = None


def _reset_unpledge_cb() -> None:
    st.session_state["unpl_search"] = ""
    st.session_state["unpl_tier"] = "All Companies (With All Data)"
    st.session_state["unpl_ex"] = "All (NSE & BSE)"
    st.session_state["unpl_sec"] = "All Sectors"
    st.session_state["unpl_mcap"] = "All Caps"
    for k in ("unpl_eq_min", "unpl_prom_min", "unpl_val_min", "unpl_de_max", "unpl_p_min", "unpl_p_max"):
        st.session_state[k] = None


def _reset_news_cb() -> None:
    st.session_state["news_search"] = ""
    st.session_state["news_topic"] = "All Market Topics"
    st.session_state["news_sent"] = "All Sentiment"
    st.session_state["news_src"] = "All Sources"
    st.session_state["news_date_preset"] = "All Available Dates"
    st.session_state["news_date_from"] = None
    st.session_state["news_date_to"] = None


def _apply_news_date_preset_cb() -> None:
    preset = st.session_state.get("news_date_preset", "All Available Dates")
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    today_ist = datetime.now(ist_tz).date()
    if preset == "All Available Dates":
        st.session_state["news_date_from"] = None
        st.session_state["news_date_to"] = None
    elif preset == "Today (IST)":
        st.session_state["news_date_from"] = today_ist
        st.session_state["news_date_to"] = today_ist
    elif preset == "Last 24 Hours":
        st.session_state["news_date_from"] = today_ist - timedelta(days=1)
        st.session_state["news_date_to"] = today_ist
    elif preset == "Last 3 Days":
        st.session_state["news_date_from"] = today_ist - timedelta(days=2)
        st.session_state["news_date_to"] = today_ist
    elif preset == "Last 7 Days":
        st.session_state["news_date_from"] = today_ist - timedelta(days=6)
        st.session_state["news_date_to"] = today_ist


def _on_news_custom_date_cb() -> None:
    st.session_state["news_date_preset"] = "Custom Date Range"


NEWS_DOMESTIC_FEEDS = [
    ("ET Markets", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("ET Stocks", "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms"),
    ("LiveMint Markets", "https://www.livemint.com/rss/markets"),
]

NEWS_INTL_FEEDS = [
    ("CNBC Markets", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839069"),
    ("CNBC World", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
]

_AMBIGUOUS_SYMS = {
    "ALL", "AND", "ARE", "BANK", "BEST", "BIG", "BUY", "CAN", "COAL", "DATA", "DAY", "DEAL",
    "FOR", "GLOBAL", "GOLD", "GOOD", "GREEN", "HIGH", "HOME", "INDIA", "INDIAN", "LIFE", "LIVE",
    "MAX", "NEW", "NOW", "OIL", "ONE", "OUT", "POWER", "RAIL", "RATE", "REAL", "RED", "RISE",
    "SAFE", "SET", "SHARE", "SILVER", "STAR", "STEEL", "SUN", "TECH", "THE", "TOP", "TV", "YES",
}


def _strip_news_html(raw: str, max_len: int = 235) -> str:
    txt = html.unescape(html.unescape(raw or "")).replace("\xa0", " ")
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    if len(txt) > max_len:
        cut = txt[:max_len]
        sp = cut.rfind(" ")
        if sp > max_len - 45:
            cut = cut[:sp]
        txt = cut.rstrip(" ,;:") + "..."
    return txt


def _classify_news_topic(text: str, region: str) -> str:
    t = text.lower()
    if re.search(r"nifty|sensex|s&p 500|nasdaq|dow jones|wall street|ftse|nikkei|gift nifty|global markets|stock market|market live|stocks to watch", t):
        return "Indices & Pulse"
    if re.search(r"q[1-4]|quarter|earnings|profit|revenue|ebitda|dividend|ipo|fii|dii|buyback|result|guidance|outlook|margin", t):
        return "Earnings & Flows"
    if re.search(r"\brbi\b|\bfed\b|federal reserve|sebi|tariff|inflation|cpi|gdp|interest rate|yield|bond|central bank|treasury|repo rate|budget|tax|fiscal", t):
        return "Policy & Macro"
    if re.search(r"crude|oil|brent|wti|gold|silver|rupee|\binr\b|dollar|forex|copper|metal|opec|commodity", t):
        return "Commodities & FX"
    if region == "international":
        return "Global Business"
    return "Corporate & Sectors"


def _classify_news_sentiment(text: str) -> str:
    t = text.lower()
    pos = len(re.findall(r"\b(rally|rallies|surge|surges|soar|soars|jump|jumps|gain|gains|rise|rises|bull|bullish|upgrade|upgrades|beat|beats|record|high|boost|growth|profit|strong|upbeat|buy|outperform)\b", t))
    neg = len(re.findall(r"\b(fall|falls|drop|drops|plunge|plunges|slump|slumps|crash|tank|tanks|sink|sinks|selloff|sell-off|loss|losses|bear|bearish|downgrade|miss|warn|risk|risks|fear|fears|tariff|war|crisis|pledge|default|fraud|decline|slips|tumbles)\b", t))
    if pos > neg:
        return "Bullish"
    if neg > pos:
        return "Cautious"
    return "Neutral"


def _fetch_single_feed(source_name: str, url: str, region: str) -> List[Dict[str, Any]]:
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    items: List[Dict[str, Any]] = []
    try:
        resp = requests.get(url, headers=headers, timeout=12)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        nodes = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
        for n in nodes[:22]:
            def _tag(name: str) -> str:
                el = n.find(name)
                if el is None:
                    el = n.find(f"{{http://www.w3.org/2005/Atom}}{name}")
                if el is None:
                    return ""
                txt = "".join(el.itertext())
                return txt.strip()

            title = _strip_news_html(_tag("title"), 240)
            link = _tag("link")
            if not link:
                lk_el = n.find("{http://www.w3.org/2005/Atom}link")
                if lk_el is not None:
                    link = str(lk_el.attrib.get("href") or "").strip()
            raw_desc = _tag("description") or _tag("summary")
            summary = _strip_news_html(raw_desc, 230) or title
            if not title or len(title) < 8:
                continue

            pub_raw = _tag("pubDate") or _tag("updated") or _tag("published")
            ts_unix = 0
            pub_ist = "Latest"
            date_ist = ""
            if pub_raw:
                try:
                    dt = parsedate_to_datetime(pub_raw)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    dt_ist = dt.astimezone(ist_tz)
                    ts_unix = int(dt.timestamp())
                    pub_ist = dt_ist.strftime("%d %b, %H:%M IST")
                    date_ist = dt_ist.date().isoformat()
                except Exception:
                    pub_ist = pub_raw[:22]

            combined = f"{title} {summary}"
            items.append({
                "title": title,
                "summary": summary,
                "link": link or "#",
                "source": source_name,
                "region": region,
                "topic": _classify_news_topic(combined, region),
                "sentiment": _classify_news_sentiment(combined),
                "pubIst": pub_ist,
                "dateIst": date_ist,
                "ts": ts_unix,
            })
    except Exception:
        pass
    return items


@st.cache_data(ttl=180, show_spinner=False)
def fetch_market_news() -> Dict[str, Any]:
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    dom_items: List[Dict[str, Any]] = []
    intl_items: List[Dict[str, Any]] = []
    tasks = [("domestic", s, u) for s, u in NEWS_DOMESTIC_FEEDS] + [("international", s, u) for s, u in NEWS_INTL_FEEDS]
    with ThreadPoolExecutor(max_workers=7) as ex:
        fut_map = {ex.submit(_fetch_single_feed, s, u, reg): reg for reg, s, u in tasks}
        for fut in as_completed(fut_map):
            reg = fut_map[fut]
            try:
                res = fut.result()
                if reg == "domestic":
                    dom_items.extend(res)
                else:
                    intl_items.extend(res)
            except Exception:
                pass

    def _dedupe_sort(arr: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        seen = set()
        out = []
        for it in sorted(arr, key=lambda x: x["ts"], reverse=True):
            key = re.sub(r"[^a-z0-9]", "", it["title"].lower())[:55]
            if key and key not in seen:
                seen.add(key)
                out.append(it)
        return out[:65]

    return {
        "updatedAt": datetime.now(ist_tz).strftime("%Y-%m-%d %H:%M:%S IST"),
        "domestic": _dedupe_sort(dom_items),
        "international": _dedupe_sort(intl_items),
    }


EVENT_FEEDS = [
    ("NSE Corporate Actions", "NSE", "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml", 120),
    ("NSE Board Meetings", "NSE", "https://nsearchives.nseindia.com/content/RSS/Board_Meetings.xml", 120),
    ("NSE Financial Results", "NSE", "https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml", 120),
    ("NSE Announcements", "NSE", "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml", 700),
    ("BSE Announcements", "BSE", "https://www.bseindia.com/data/xml/announcements.xml", 1800),
]

EVENT_CATEGORIES = [
    "Financial Release",
    "Stock Split",
    "Buyback",
    "Dividend",
    "Bonus / Rights",
    "Fund Raising / Issue",
    "Acquisition / M&A",
    "Board Meeting / AGM",
    "Other Corporate Event",
]


def _classify_event_type(text: str) -> str:
    t = (text or "").lower()
    if re.search(r"sub-?division|stock split|face value split|split.*from rs", t):
        return "Stock Split"
    if re.search(r"buyback|buy-back|buy back|tender offer", t):
        return "Buyback"
    if re.search(r"financial result|unaudited financial|audited financial|quarterly result|quarter ended|half year ended|limited review|relating to:(first|second|third|fourth|annual)", t):
        return "Financial Release"
    if re.search(r"\bbonus\b|rights issue|\brights\s+[0-9]", t):
        return "Bonus / Rights"
    if "dividend" in t:
        return "Dividend"
    if re.search(r"fund ?raising|\bqip\b|preferential|allotment|debenture|\bncd\b|warrant|\bfpo\b|\bipo\b", t):
        return "Fund Raising / Issue"
    if re.search(r"acquir|acquisition|merger|amalgamation|demerger|joint venture|incorporat.*subsidiary|order win|letter of award", t):
        return "Acquisition / M&A"
    if re.search(r"board meeting|\bagm\b|\begm\b|postal ballot|general meeting|book closure|trading window|outcome of board", t):
        return "Board Meeting / AGM"
    return "Other Corporate Event"


def _parse_exchange_dt(raw: str, ist_tz: timezone) -> Optional[datetime]:
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s:
        return None
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y", "%d %b %Y %H:%M:%S"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=ist_tz)
        except Exception:
            pass
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=ist_tz)
        return dt.astimezone(ist_tz)
    except Exception:
        return None


def _norm_ev_co_name(s: str) -> str:
    txt = str(s or "").upper()
    txt = re.sub(r"\b(LIMITED|LTD|PRIVATE|PVT|INDIA|IND|CORP|CORPORATION|CO)\b", "", txt)
    return re.sub(r"[^A-Z0-9]", "", txt)


def _stream_single_event_feed(source_name: str, exchange: str, url: str, max_items: int) -> List[Dict[str, Any]]:
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    out: List[Dict[str, Any]] = []
    resp = None
    try:
        resp = requests.get(url, headers=headers, timeout=16, stream=True)
        resp.raise_for_status()
        resp.raw.decode_content = True
        for _, elem in ET.iterparse(resp.raw, events=("end",)):
            tag = elem.tag.split("}")[-1]
            if tag == "item":
                def _txt_of(child_name: str) -> str:
                    ch = elem.find(child_name)
                    if ch is None:
                        return ""
                    return "".join(ch.itertext()).strip()

                raw_title = _strip_news_html(_txt_of("title"), 240)
                if raw_title:
                    bse_code = ""
                    company_name = raw_title
                    skip_item = False
                    if exchange == "BSE":
                        m_bse = re.search(r"\((\d{6})\)\s*$", raw_title)
                        if m_bse:
                            bse_code = m_bse.group(1)
                            company_name = raw_title[:m_bse.start()].strip()
                        elif re.search(r"\(\d{7,}\)\s*$", raw_title):
                            skip_item = True
                    else:
                        m_nse = re.match(r"^(.*?)\s*-\s*Ex-Date:", company_name)
                        if m_nse:
                            company_name = m_nse.group(1).strip()

                    if not skip_item:
                        desc_clean = _strip_news_html(_txt_of("description"), 240) or raw_title
                        link = _txt_of("link") or "#"
                        dt_obj = _parse_exchange_dt(_txt_of("pubDate"), ist_tz)
                        ts_unix = int(dt_obj.timestamp()) if dt_obj is not None else 0
                        filed_at = dt_obj.strftime("%d %b, %H:%M IST") if dt_obj is not None else "Latest"
                        filed_iso = dt_obj.date().isoformat() if dt_obj is not None else ""

                        event_date = filed_iso
                        is_scheduled = False
                        combined_raw = f"{raw_title} {desc_clean}"
                        m_act = re.search(r"(?:Ex-Date|Meeting Date|RECORD DATE)\s*:\s*([0-9]{2}-[A-Za-z]{3}-[0-9]{4})", combined_raw)
                        if m_act:
                            act_dt = _parse_exchange_dt(m_act.group(1), ist_tz)
                            if act_dt is not None:
                                event_date = act_dt.date().isoformat()
                                is_scheduled = True

                        ev_type = _classify_event_type(combined_raw)
                        out.append({
                            "company": company_name,
                            "bseCode": bse_code,
                            "exchange": exchange,
                            "source": source_name,
                            "eventType": ev_type,
                            "summary": desc_clean,
                            "link": link,
                            "filedAt": filed_at,
                            "filedDateIst": filed_iso,
                            "eventDate": event_date,
                            "isScheduled": is_scheduled,
                            "ts": ts_unix,
                        })
                elem.clear()
                if len(out) >= max_items:
                    break
    except Exception:
        pass
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
    return out


@st.cache_data(ttl=180, show_spinner=False)
def fetch_corporate_events() -> Dict[str, Any]:
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    raw_all: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(_stream_single_event_feed, s, exch, u, mx) for s, exch, u, mx in EVENT_FEEDS]
        for fut in as_completed(futs):
            try:
                raw_all.extend(fut.result())
            except Exception:
                pass

    seen = set()
    deduped = []
    for ev in raw_all:
        key = f"{ev['exchange']}|{_norm_ev_co_name(ev['company'])}|{ev['eventType']}|{ev['eventDate']}|{ev['summary'][:45]}"
        if key not in seen:
            seen.add(key)
            deduped.append(ev)

    priority_cats = {"Stock Split", "Buyback", "Financial Release", "Dividend", "Bonus / Rights"}
    mid_cats = {"Fund Raising / Issue", "Acquisition / M&A", "Board Meeting / AGM"}

    def _prio_key(ev: Dict[str, Any]) -> tuple[int, int]:
        grp = 0 if ev["eventType"] in priority_cats else (1 if ev["eventType"] in mid_cats else 2)
        return (grp, -int(ev["ts"]))

    curated = sorted(deduped, key=_prio_key)[:500]
    curated.sort(key=lambda x: int(x["ts"]), reverse=True)
    return {
        "updatedAt": datetime.now(ist_tz).strftime("%Y-%m-%d %H:%M:%S IST"),
        "events": curated,
    }


def _reset_events_cb() -> None:
    st.session_state["ev_search"] = ""
    st.session_state["ev_cat"] = "All Event Categories"
    st.session_state["ev_ex"] = "All Feeds (NSE & BSE)"
    st.session_state["ev_mcap"] = "All Filings (Matched + Unmatched)"
    st.session_state["ev_sec"] = "All Sectors"
    st.session_state["ev_date_preset"] = "All Available Dates"
    st.session_state["ev_date_from"] = None
    st.session_state["ev_date_to"] = None


def _apply_ev_date_preset_cb() -> None:
    preset = st.session_state.get("ev_date_preset", "All Available Dates")
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    today_ist = datetime.now(ist_tz).date()
    if preset == "All Available Dates":
        st.session_state["ev_date_from"] = None
        st.session_state["ev_date_to"] = None
    elif preset == "Today (IST)":
        st.session_state["ev_date_from"] = today_ist
        st.session_state["ev_date_to"] = today_ist
    elif preset == "Upcoming Ex / Meeting Dates":
        st.session_state["ev_date_from"] = today_ist
        st.session_state["ev_date_to"] = None
    elif preset == "Last 3 Days":
        st.session_state["ev_date_from"] = today_ist - timedelta(days=2)
        st.session_state["ev_date_to"] = today_ist
    elif preset == "Last 7 Days":
        st.session_state["ev_date_from"] = today_ist - timedelta(days=6)
        st.session_state["ev_date_to"] = today_ist


def _on_ev_custom_date_cb() -> None:
    st.session_state["ev_date_preset"] = "Custom Date Range"


def _init_widget_state() -> None:
    defaults = {
        "k_search": "",
        "k_preset": "All Companies",
        "k_ex": "All (NSE & BSE)",
        "k_sec": "All Sectors",
        "k_mcap": "All Caps",
        "s_style": "balanced",
        "s_search": "",
        "s_action": "All Rated Signals",
        "s_ex": "All (NSE & BSE)",
        "s_sec": "All Sectors",
        "s_mcap": "MCap >= ₹500 Cr (Liquid)",
        "fii_search": "",
        "fii_flow": "All Companies (With Data)",
        "fii_ex": "All (NSE & BSE)",
        "fii_sec": "All Sectors",
        "fii_mcap": "All Caps",
        "pl_search": "",
        "pl_tier": "All Companies (With All Pledge Data)",
        "pl_ex": "All (NSE & BSE)",
        "pl_sec": "All Sectors",
        "pl_mcap": "All Caps",
        "unpl_search": "",
        "unpl_tier": "All Companies (With All Data)",
        "unpl_ex": "All (NSE & BSE)",
        "unpl_sec": "All Sectors",
        "unpl_mcap": "All Caps",
        "news_search": "",
        "news_topic": "All Market Topics",
        "news_sent": "All Sentiment",
        "news_src": "All Sources",
        "news_date_preset": "All Available Dates",
        "news_date_from": None,
        "news_date_to": None,
        "ev_search": "",
        "ev_cat": "All Event Categories",
        "ev_ex": "All Feeds (NSE & BSE)",
        "ev_mcap": "All Filings (Matched + Unmatched)",
        "ev_sec": "All Sectors",
        "ev_date_preset": "All Available Dates",
        "ev_date_from": None,
        "ev_date_to": None,
        "a_thr_in": 0.0,
    }
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)
    for k in NUMERIC_KEYS + [
        "k_price_min", "k_price_max", "s_price_min", "s_price_max", "s_fii", "s_dii",
        "fii_chg3m_min", "fii_chg3m_max", "dii_chg3m_min", "dii_chg3m_max",
        "fii_hold_min", "dii_hold_min", "fii_p_min", "fii_p_max",
        "pl_pct_min", "pl_pct_max", "pl_prom_min", "pl_val_min", "pl_p_min", "pl_p_max",
        "unpl_eq_min", "unpl_prom_min", "unpl_val_min", "unpl_de_max", "unpl_p_min", "unpl_p_max",
    ]:
        st.session_state.setdefault(k, None)
    st.session_state.setdefault("nav_view_key", "screener")


def _jump_to_alert_cb(sym: str, price_val: Any) -> None:
    st.session_state["a_sym_pick"] = str(sym).strip()
    if price_val is not None and pd.notna(price_val):
        st.session_state["a_thr_in"] = float(price_val)
    st.session_state["nav_view_key"] = "alerts"


ALERT_RULES: Dict[str, Dict[str, str]] = {
    "price_lte":   {"label": "Live Price ≤ ₹ (Buy Dip)",    "short": "Live Price ≤",         "field": "price",                       "cmp": "lte",  "kind": "price",       "unit": "₹"},
    "price_gte":   {"label": "Live Price ≥ ₹ (Breakout)",   "short": "Live Price ≥",         "field": "price",                       "cmp": "gte",  "kind": "price",       "unit": "₹"},
    "change_gte":  {"label": "1D Change ≥ % (Surge)",       "short": "1D Change ≥",          "field": "changePct",                   "cmp": "gte",  "kind": "price",       "unit": "%"},
    "change_lte":  {"label": "1D Change ≤ % (Drop)",        "short": "1D Change ≤",          "field": "changePct",                   "cmp": "lte",  "kind": "price",       "unit": "%"},
    "pe_lte":      {"label": "P/E Ratio ≤ (Valuation)",     "short": "P/E Ratio ≤",          "field": "peRatio",                     "cmp": "lte",  "kind": "fundamental", "unit": "x"},
    "roce_gte":    {"label": "ROCE ≥ % (Quality)",          "short": "ROCE ≥",               "field": "roce",                        "cmp": "gte",  "kind": "fundamental", "unit": "%"},
    "roe_gte":     {"label": "ROE ≥ %",                     "short": "ROE ≥",                "field": "roe",                         "cmp": "gte",  "kind": "fundamental", "unit": "%"},
    "fii_gte":     {"label": "FII Holding ≥ % (Inst.)",     "short": "FII Holding ≥",        "field": "fiiHoldingPct",               "cmp": "gte",  "kind": "fundamental", "unit": "%"},
    "pledge_gte":  {"label": "Promoter Pledge ≥ % (Risk)",  "short": "Promoter Pledge ≥",    "field": "promoterPledgedOfHoldingPct", "cmp": "gte",  "kind": "fundamental", "unit": "%"},
    "signal_buy":  {"label": "Signal = Buy / Strong Buy",   "short": "Signal = Buy / Strong Buy",     "field": "signalLabel",         "cmp": "buy",  "kind": "fundamental", "unit": ""},
    "signal_sell": {"label": "Signal = Reduce / Strong Sell","short": "Signal = Reduce / Strong Sell","field": "signalLabel",         "cmp": "sell", "kind": "fundamental", "unit": ""},
}


def _load_alerts_state() -> List[Dict[str, Any]]:
    if "alerts_list" not in st.session_state:
        loaded: List[Dict[str, Any]] = []
        if ALERTS_PATH.exists():
            try:
                raw = json.loads(ALERTS_PATH.read_text(encoding="utf-8-sig"))
                if isinstance(raw, list):
                    loaded = raw
            except Exception:
                loaded = []
        st.session_state["alerts_list"] = loaded
    return st.session_state["alerts_list"]


def _save_alerts_state(alerts: List[Dict[str, Any]]) -> None:
    st.session_state["alerts_list"] = alerts
    try:
        ALERTS_PATH.write_text(json.dumps(alerts, indent=2), encoding="utf-8")
    except Exception:
        pass


def _fmt_alert_val(val: Any, unit: str) -> str:
    if val is None or pd.isna(val):
        return "—"
    v = float(val)
    if unit == "₹":
        return f"₹{v:,.2f}"
    if unit == "%":
        return f"{v:.2f}%"
    return f"{v:.2f}"


def _evaluate_alert(alert: Dict[str, Any], row_by_sym: Dict[str, pd.Series]) -> Dict[str, Any]:
    rule_key = str(alert.get("rule") or "price_lte")
    meta = ALERT_RULES.get(rule_key, ALERT_RULES["price_lte"])
    sym = str(alert.get("symbol") or "").strip().upper()
    row = row_by_sym.get(sym)
    thr = alert.get("threshold")
    enabled = alert.get("enabled", True) is not False

    if row is None:
        tgt = meta["short"] if meta["cmp"] in ("buy", "sell") else f"{meta['short']} {_fmt_alert_val(thr, meta['unit'])}"
        return {"meta": meta, "row": None, "triggered": False, "cur_text": "Missing", "dist_text": "—", "target_text": tgt}

    if meta["cmp"] in ("buy", "sell"):
        lbl = row.get("signalLabel")
        sc = row.get("signalScore")
        cur_text = f"{lbl} ({int(sc)}/100)" if pd.notna(lbl) and pd.notna(sc) else "Unrated"
        triggered = False
        if enabled and pd.notna(lbl):
            triggered = (lbl in ("STRONG BUY", "BUY")) if meta["cmp"] == "buy" else (lbl in ("STRONG SELL", "REDUCE"))
        return {"meta": meta, "row": row, "triggered": triggered, "cur_text": cur_text, "dist_text": "MATCHED" if triggered else "Waiting", "target_text": meta["short"]}

    cur_val = row.get(meta["field"])
    cur_text = _fmt_alert_val(cur_val, meta["unit"])
    tgt_text = f"{meta['short']} {_fmt_alert_val(thr, meta['unit'])}"
    triggered = False
    dist_text = "—"
    if enabled and cur_val is not None and pd.notna(cur_val) and thr is not None:
        cv = float(cur_val)
        tv = float(thr)
        triggered = (cv <= tv) if meta["cmp"] == "lte" else (cv >= tv)
        if triggered:
            dist_text = "TRIGGERED"
        elif tv != 0:
            gap = ((cv - tv) / abs(tv)) * 100.0
            dist_text = f"{gap:+.1f}%"
    return {"meta": meta, "row": row, "triggered": triggered, "cur_text": cur_text, "dist_text": dist_text, "target_text": tgt_text}


def main() -> None:
    _init_widget_state()
    if st.session_state.get("live_price_err"):
        st.error(st.session_state.pop("live_price_err"))
    elif st.session_state.get("live_price_msg"):
        st.toast(st.session_state.pop("live_price_msg"), icon="⚡")
    df_raw, meta = load_data()
    if df_raw.empty:
        st.error("Dataset not available yet. Click Refresh below to extract NSE & BSE fundamentals.")
        if st.button("↻ Refresh Live Data", type="primary"):
            extract_all(DATA_DIR)
            load_data.clear()
            st.rerun()
        return

    sectors = ["All Sectors"] + sorted([str(s) for s in df_raw["sector"].dropna().unique()])

    # Pre-score balanced for quick badge counts
    df_scored_default = score_dataframe(df_raw, style="balanced")
    rated_default = df_scored_default[df_scored_default["signalScore"].notna()]
    buy_cnt = int(rated_default["signalLabel"].isin(["STRONG BUY", "BUY"]).sum())
    sell_cnt = int(rated_default["signalLabel"].isin(["STRONG SELL", "REDUCE"]).sum())

    row_by_sym: Dict[str, pd.Series] = {}
    for _, r in df_scored_default.iterrows():
        for col in ("primarySymbol", "nseSymbol", "bseSymbol", "bseCode"):
            val = r.get(col)
            if pd.notna(val) and str(val).strip():
                row_by_sym.setdefault(str(val).strip().upper(), r)

    alerts = _load_alerts_state()
    alert_evals = [(a, _evaluate_alert(a, row_by_sym)) for a in alerts]
    trig_cnt = sum(1 for a, ev in alert_evals if a.get("enabled", True) is not False and ev["triggered"])

    # Slim single-row top navigation & actions bar (zero bulky upper headers/filters)
    nav_keys = ["screener", "signals", "fii", "pledge", "unpledge", "events", "news", "deepdive", "alerts"]
    nav_labels = {
        "screener": "📊 Screener",
        "signals": f"🎯 Signals ({buy_cnt:,} B · {sell_cnt:,} S)",
        "fii": "🏦 FII / DII",
        "pledge": "🔒 Pledge",
        "unpledge": "🔓 Unpledge",
        "events": "📅 Events",
        "news": "📰 News",
        "deepdive": "🔍 Deep Dive",
        "alerts": f"🔔 Alerts ({trig_cnt} Hit)" if trig_cnt else f"🔔 Alerts ({len(alerts)})",
    }
    top_l, top_lp, top_r1, top_r2 = st.columns([5.3, 1.3, 1.2, 1.2])
    with top_l:
        view = st.radio(
            "Navigation",
            nav_keys,
            key="nav_view_key",
            horizontal=True,
            format_func=lambda k: nav_labels[k],
            label_visibility="collapsed",
        )
    with top_lp:
        if st.button("⚡ Live Prices", use_container_width=True, help="Fast-sync intraday NSE & BSE prices (~1.5s) while keeping fundamentals"):
            with st.spinner("Syncing live NSE & BSE prices..."):
                lp_res = sync_live_prices(DATA_DIR)
                if lp_res.get("ok"):
                    st.session_state["live_price_msg"] = f"Live Prices synced: {int(lp_res.get('updatedCount', 0)):,} stocks updated"
                    load_data.clear()
                    st.rerun()
                else:
                    st.session_state["live_price_err"] = f"Live price sync error: {lp_res.get('error') or 'Unknown error'}"
                    st.rerun()
    with top_r1:
        if st.button("↻ Refresh", type="primary", use_container_width=True, help="Re-extract live NSE, BSE, TradingView & Tickertape data"):
            with st.spinner("Extracting live NSE, BSE, TradingView & Tickertape data..."):
                extract_all(DATA_DIR)
                load_data.clear()
                st.rerun()
    with top_r2:
        st.download_button(
            "⬇ Full CSV",
            data=df_raw.to_csv(index=False).encode("utf-8"),
            file_name="nse_bse_companies_fundamentals.csv",
            mime="text/csv",
            use_container_width=True,
        )

    # =========================================================================
    # LEFT SIDEBAR (All Filters + Coverage Footer)
    # =========================================================================
    with st.sidebar:
        st.markdown("### 🇮🇳 NSE & BSE Screener")
        st.caption(f"Live · **{len(df_raw):,}** Companies")
        st.divider()

        if view == "screener":
            active_cnt = 0
            if str(st.session_state.get("k_search") or "").strip():
                active_cnt += 1
            if st.session_state.get("k_ex") != "All (NSE & BSE)":
                active_cnt += 1
            if st.session_state.get("k_sec") != "All Sectors":
                active_cnt += 1
            if st.session_state.get("k_mcap") != "All Caps":
                active_cnt += 1
            for k in NUMERIC_KEYS + ["k_price_min", "k_price_max"]:
                if st.session_state.get(k) is not None:
                    active_cnt += 1
            sh1, sh2 = st.columns([2, 1])
            sh1.markdown("**Screener Filters**")
            sh2.button("↺ Reset", key="btn_reset_scr", on_click=_reset_screener_cb, use_container_width=True)
            st.caption(f"{active_cnt} active filter{'s' if active_cnt != 1 else ''}" if active_cnt else "All companies")

            search_q = st.text_input("Search Symbol / Name / ISIN", key="k_search", placeholder="RELIANCE, 500325, Steel...")
            preset = st.selectbox(
                "Strategy Preset",
                list(PRESET_DEFAULTS.keys()),
                key="k_preset",
                on_change=_apply_preset_cb,
            )
            ex_choice = st.selectbox("Exchange", ["All (NSE & BSE)", "All NSE Listed", "All BSE Listed", "NSE & BSE", "NSE", "BSE"], key="k_ex")
            sec_choice = st.selectbox("Sector", sectors, key="k_sec")
            mcap_choice = st.selectbox(
                "Market Cap Tier",
                ["All Caps", "Large Cap (> ₹20,000 Cr)", "Mid Cap (₹5,000 – ₹20,000 Cr)", "Small Cap (₹500 – ₹5,000 Cr)", "Micro Cap (< ₹500 Cr)"],
                key="k_mcap",
            )

            st.markdown("**Live Price (₹)**")
            cp1, cp2 = st.columns(2)
            price_min = cp1.number_input("Min Price (₹)", step=10.0, key="k_price_min", placeholder="50")
            price_max = cp2.number_input("Max Price (₹)", step=10.0, key="k_price_max", placeholder="1000")

            st.markdown("**Returns & Growth**")
            c1, c2 = st.columns(2)
            eps_min = c1.number_input("Min EPS (₹)", step=1.0, key="k_eps", placeholder="10")
            opm_min = c2.number_input("Min OPM %", step=1.0, key="k_opm", placeholder="15")
            rev_min = c1.number_input("Min Rev Gr %", step=1.0, key="k_rev", placeholder="10")
            pat_min = c2.number_input("Min Profit Gr %", step=1.0, key="k_pat", placeholder="15")
            roe_min = c1.number_input("Min ROE %", step=1.0, key="k_roe", placeholder="15")
            roce_min = c2.number_input("Min ROCE %", step=1.0, key="k_roce", placeholder="18")

            st.markdown("**Valuation, Cash & Debt**")
            c3, c4 = st.columns(2)
            pe_min = c3.number_input("Min P/E", step=1.0, key="k_pe_min", placeholder="5")
            pe_max = c4.number_input("Max P/E", step=1.0, key="k_pe_max", placeholder="30")
            pb_max = c3.number_input("Max P/B", step=0.5, key="k_pb", placeholder="5")
            de_max = c4.number_input("Max Debt/Eq", step=0.1, key="k_de", placeholder="0.5")
            fcf_min = st.number_input("Min FCF (₹ Cr)", step=10.0, key="k_fcf", placeholder="0")

            st.markdown("**Promoter & Institutional**")
            c5, c6 = st.columns(2)
            prom_min = c5.number_input("Min Prom %", step=1.0, key="k_prom", placeholder="50")
            pledge_max = c6.number_input("Max Pledge %", step=1.0, key="k_pledge", placeholder="0")
            fii_min = c5.number_input("Min FII %", step=1.0, key="k_fii", placeholder="10")
            dii_min = c6.number_input("Min DII %", step=1.0, key="k_dii", placeholder="5")

        elif view == "signals":
            sh1, sh2 = st.columns([2, 1])
            sh1.markdown("**Signal Filters**")
            sh2.button("↺ Reset", key="btn_reset_sig", on_click=_reset_signals_cb, use_container_width=True)

            style_label = st.selectbox(
                "Scoring Strategy",
                ["balanced", "quality", "value", "growth"],
                key="s_style",
                format_func=lambda k: {
                    "balanced": "Balanced GARP (Default)",
                    "quality": "Quality & Low Debt",
                    "value": "Deep Value & Cash Yield",
                    "growth": "High Growth Momentum",
                }[k],
            )
            sw = STYLE_WEIGHTS[style_label]
            st.caption(f"Eff {sw['eff']}% · Growth {sw['growth']}% · Margins {sw['margin']}% · Balance {sw['balance']}% · Val {sw['val']}%")

            sig_search = st.text_input("Search Rated Stocks", key="s_search", placeholder="TCS, BEL, JSWSTEEL...")
            sig_action = st.selectbox(
                "Signal Action",
                ["All Rated Signals", "All Buys (Strong Buy + Buy)", "All Sells (Strong Sell + Reduce)", "STRONG BUY", "BUY", "HOLD", "REDUCE", "STRONG SELL"],
                key="s_action",
            )
            sig_ex = st.selectbox("Exchange", ["All (NSE & BSE)", "All NSE Listed", "All BSE Listed", "NSE & BSE", "NSE", "BSE"], key="s_ex")
            sig_sec = st.selectbox("Sector", sectors, key="s_sec")
            sig_mcap = st.selectbox(
                "Liquidity / Market Cap",
                ["MCap >= ₹500 Cr (Liquid)", "MCap >= ₹100 Cr", "Large Cap (> ₹20,000 Cr)", "Mid Cap (₹5,000 – ₹20,000 Cr)", "Small Cap (₹500 – ₹5,000 Cr)", "All Caps"],
                key="s_mcap",
            )
            st.markdown("**Live Price Range (₹)**")
            sp1, sp2 = st.columns(2)
            sig_price_min = sp1.number_input("Min ₹", step=10.0, key="s_price_min", placeholder="50")
            sig_price_max = sp2.number_input("Max ₹", step=10.0, key="s_price_max", placeholder="2000")
            st.markdown("**Institutional Holding (%)**")
            sf1, sf2 = st.columns(2)
            sig_fii_min = sf1.number_input("Min FII %", step=1.0, key="s_fii", placeholder="5")
            sig_dii_min = sf2.number_input("Min DII %", step=1.0, key="s_dii", placeholder="5")

        elif view == "fii":
            fh1, fh2 = st.columns([2, 1])
            fh1.markdown("**FII / DII Flows**")
            fh2.button("↺ Reset", key="btn_reset_fii", on_click=_reset_fii_cb, use_container_width=True)

            fii_search = st.text_input("Search Company / Symbol", key="fii_search", placeholder="RELIANCE, ITC, BEL...")
            fii_flow = st.selectbox(
                "Institutional Flow Pattern",
                [
                    "All Companies (With Data)",
                    "Both FII & DII Buying (3M Δ > 0)",
                    "Both FII & DII Selling (3M Δ < 0)",
                    "Strong FII Buying (3M Δ ≥ +1%)",
                    "Sharp FII Selling (3M Δ ≤ -1%)",
                    "Strong DII Buying (3M Δ ≥ +1%)",
                    "Sharp DII Selling (3M Δ ≤ -1%)",
                    "Rotation: FII Selling · DII Buying",
                    "Rotation: FII Buying · DII Selling",
                ],
                key="fii_flow",
            )
            fii_ex = st.selectbox("Exchange", ["All (NSE & BSE)", "All NSE Listed", "All BSE Listed", "NSE & BSE", "NSE", "BSE"], key="fii_ex")
            fii_sec = st.selectbox("Sector", sectors, key="fii_sec")
            fii_mcap = st.selectbox(
                "Market Cap Tier",
                ["All Caps", "MCap >= ₹500 Cr (Liquid)", "Large Cap (> ₹20,000 Cr)", "Mid Cap (₹5,000 – ₹20,000 Cr)", "Small Cap (₹500 – ₹5,000 Cr)", "Micro Cap (< ₹500 Cr)"],
                key="fii_mcap",
            )
            st.markdown("**FII / DII 3M Change (% pts)**")
            fc1, fc2 = st.columns(2)
            fii_chg3m_min = fc1.number_input("Min FII 3M Δ", step=0.5, key="fii_chg3m_min", placeholder="0.5")
            fii_chg3m_max = fc2.number_input("Max FII 3M Δ", step=0.5, key="fii_chg3m_max", placeholder="5")
            dii_chg3m_min = fc1.number_input("Min DII 3M Δ", step=0.5, key="dii_chg3m_min", placeholder="0.5")
            dii_chg3m_max = fc2.number_input("Max DII 3M Δ", step=0.5, key="dii_chg3m_max", placeholder="5")

            st.markdown("**Holding & Live Price**")
            fc3, fc4 = st.columns(2)
            fii_hold_min = fc3.number_input("Min FII %", step=1.0, key="fii_hold_min", placeholder="5")
            dii_hold_min = fc4.number_input("Min DII %", step=1.0, key="dii_hold_min", placeholder="5")
            fii_p_min = fc3.number_input("Min Price ₹", step=10.0, key="fii_p_min", placeholder="50")
            fii_p_max = fc4.number_input("Max Price ₹", step=10.0, key="fii_p_max", placeholder="2000")

        elif view == "pledge":
            ph1, ph2 = st.columns([2, 1])
            ph1.markdown("**Pledge Monitor**")
            ph2.button("↺ Reset", key="btn_reset_pl", on_click=_reset_pledge_cb, use_container_width=True)

            pl_search = st.text_input("Search Company / Symbol", key="pl_search", placeholder="SHRIRAMFIN, VAML, THELEELA...")
            pl_tier = st.selectbox(
                "Pledge Risk Tier",
                [
                    "All Companies (With All Pledge Data)",
                    "Any Promoter Pledge (> 0%)",
                    "Critical Pledge (≥ 50%)",
                    "High Risk (25% – 50%)",
                    "Moderate (10% – 25%)",
                    "Low Pledge (0.1% – 10%)",
                    "Zero Pledge (0% Clean)",
                    "High Pledge (≥25%) + Debt (D/E ≥ 1)",
                ],
                key="pl_tier",
            )
            pl_ex = st.selectbox("Exchange", ["All (NSE & BSE)", "All NSE Listed", "All BSE Listed", "NSE & BSE", "NSE", "BSE"], key="pl_ex")
            pl_sec = st.selectbox("Sector", sectors, key="pl_sec")
            pl_mcap = st.selectbox(
                "Market Cap Tier",
                ["All Caps", "MCap >= ₹500 Cr (Liquid)", "Large Cap (> ₹20,000 Cr)", "Mid Cap (₹5,000 – ₹20,000 Cr)", "Small Cap (₹500 – ₹5,000 Cr)", "Micro Cap (< ₹500 Cr)"],
                key="pl_mcap",
            )
            st.markdown("**Pledge & Promoter Ranges**")
            pc1, pc2 = st.columns(2)
            pl_pct_min = pc1.number_input("Min Pledged %", step=5.0, key="pl_pct_min", placeholder="5")
            pl_pct_max = pc2.number_input("Max Pledged %", step=5.0, key="pl_pct_max", placeholder="100")
            pl_prom_min = pc1.number_input("Min Prom %", step=5.0, key="pl_prom_min", placeholder="30")
            pl_val_min = pc2.number_input("Min Pledge Cr", step=50.0, key="pl_val_min", placeholder="50")
            pl_p_min = pc1.number_input("Min Price ₹", step=10.0, key="pl_p_min", placeholder="50")
            pl_p_max = pc2.number_input("Max Price ₹", step=10.0, key="pl_p_max", placeholder="2000")

        elif view == "unpledge":
            uh1, uh2 = st.columns([2, 1])
            uh1.markdown("**Unpledged Data**")
            uh2.button("↺ Reset", key="btn_reset_unpl", on_click=_reset_unpledge_cb, use_container_width=True)

            unpl_search = st.text_input("Search Company / Symbol", key="unpl_search", placeholder="RELIANCE, TCS, INFY...")
            unpl_tier = st.selectbox(
                "Unpledged Cleanliness Tier",
                [
                    "All Companies (With All Data)",
                    "100% Unpledged (0% Pledge)",
                    "High Unpledged Skin (≥ 50% Clean)",
                    "Partially Unpledged (1–99% Free)",
                    "100% Unpledged + Low Debt (D/E ≤ 0.5)",
                    "100% Unpledged + ROCE ≥ 15% + P/E ≤ 25",
                ],
                key="unpl_tier",
            )
            unpl_ex = st.selectbox("Exchange", ["All (NSE & BSE)", "All NSE Listed", "All BSE Listed", "NSE & BSE", "NSE", "BSE"], key="unpl_ex")
            unpl_sec = st.selectbox("Sector", sectors, key="unpl_sec")
            unpl_mcap = st.selectbox(
                "Market Cap Tier",
                ["All Caps", "MCap >= ₹500 Cr (Liquid)", "Large Cap (> ₹20,000 Cr)", "Mid Cap (₹5,000 – ₹20,000 Cr)", "Small Cap (₹500 – ₹5,000 Cr)", "Micro Cap (< ₹500 Cr)"],
                key="unpl_mcap",
            )
            st.markdown("**Unpledged & Value Ranges**")
            uc1, uc2 = st.columns(2)
            unpl_eq_min = uc1.number_input("Min Unpledged Eq %", step=5.0, key="unpl_eq_min", placeholder="40")
            unpl_prom_min = uc2.number_input("Min Free % Prom", step=5.0, key="unpl_prom_min", placeholder="90")
            unpl_val_min = uc1.number_input("Min Unpledge Cr", step=50.0, key="unpl_val_min", placeholder="100")
            unpl_de_max = uc2.number_input("Max Debt/Eq", step=0.1, key="unpl_de_max", placeholder="0.5")
            unpl_p_min = uc1.number_input("Min Price ₹", step=10.0, key="unpl_p_min", placeholder="50")
            unpl_p_max = uc2.number_input("Max Price ₹", step=10.0, key="unpl_p_max", placeholder="2000")

        elif view == "events":
            eh1, eh2 = st.columns([2, 1])
            eh1.markdown("**Corporate Events Filters**")
            eh2.button("↺ Reset", key="btn_reset_events", on_click=_reset_events_cb, use_container_width=True)
            st.caption("Financial results, splits, buybacks & corporate actions")
            ev_search = st.text_input("Search Company / Symbol / Purpose", key="ev_search", placeholder="TCS, Bosch, Split, Buyback, Q3...")
            ev_cat = st.selectbox("Event Category", ["All Event Categories"] + EVENT_CATEGORIES, key="ev_cat")
            ev_ex = st.selectbox("Exchange Feed", ["All Feeds (NSE & BSE)", "NSE India Filings", "BSE India Filings"], key="ev_ex")
            ev_mcap = st.selectbox(
                "Company Market Cap",
                ["All Filings (Matched + Unmatched)", "Matched Listed Equity Only", "Large Cap (> ₹20,000 Cr)", "Mid Cap (₹5,000 – ₹20,000 Cr)", "Small Cap (< ₹5,000 Cr)"],
                key="ev_mcap",
            )
            ev_sec = st.selectbox("Sector", sectors, key="ev_sec")
            ev_date_preset = st.selectbox(
                "Event / Filing Date Range",
                ["All Available Dates", "Today (IST)", "Upcoming Ex / Meeting Dates", "Last 3 Days", "Last 7 Days", "Custom Date Range"],
                key="ev_date_preset",
                on_change=_apply_ev_date_preset_cb,
            )
            ed1, ed2 = st.columns(2)
            ev_date_from = ed1.date_input("From Date", key="ev_date_from", on_change=_on_ev_custom_date_cb)
            ev_date_to = ed2.date_input("To Date", key="ev_date_to", on_change=_on_ev_custom_date_cb)
            if st.button("↻ Sync Live Events", use_container_width=True):
                fetch_corporate_events.clear()
                st.rerun()

        elif view == "news":
            nh1, nh2 = st.columns([2, 1])
            nh1.markdown("**Market News Filters**")
            nh2.button("↺ Reset", key="btn_reset_news", on_click=_reset_news_cb, use_container_width=True)
            st.caption("Summary headlines & themes")
            news_search = st.text_input("Search News / Stocks / Topics", key="news_search", placeholder="Nifty, RBI, Fed, Reliance, Oil...")
            news_topic = st.selectbox(
                "Topic Category",
                ["All Market Topics", "Indices & Pulse", "Earnings & Flows", "Policy & Macro", "Commodities & FX", "Corporate & Sectors", "Global Business"],
                key="news_topic",
            )
            news_sent = st.selectbox(
                "Sentiment Tone",
                ["All Sentiment", "Bullish", "Cautious", "Neutral"],
                key="news_sent",
            )
            news_src = st.selectbox(
                "News Source",
                ["All Sources", "ET Markets", "ET Stocks", "LiveMint Markets", "CNBC Markets", "CNBC World", "MarketWatch", "BBC Business"],
                key="news_src",
            )
            news_date_preset = st.selectbox(
                "Date Range",
                ["All Available Dates", "Today (IST)", "Last 24 Hours", "Last 3 Days", "Last 7 Days", "Custom Date Range"],
                key="news_date_preset",
                on_change=_apply_news_date_preset_cb,
            )
            nd1, nd2 = st.columns(2)
            news_date_from = nd1.date_input("From Date", key="news_date_from", on_change=_on_news_custom_date_cb)
            news_date_to = nd2.date_input("To Date", key="news_date_to", on_change=_on_news_custom_date_cb)
            if st.button("↻ Sync Live News", use_container_width=True):
                fetch_market_news.clear()
                st.rerun()

        elif view == "deepdive":
            st.markdown("**Company Selection**")
            det_ex = st.selectbox("Filter Exchange", ["All (NSE & BSE)", "All NSE Listed", "All BSE Listed", "NSE & BSE", "NSE", "BSE"], key="d_ex")
            det_sec = st.selectbox("Filter Sector", sectors, key="d_sec")
            det_df = filter_exchange(df_scored_default, det_ex)
            if det_sec != "All Sectors":
                det_df = det_df[det_df["sector"] == det_sec]
            if det_df.empty:
                det_df = df_scored_default
            options = det_df.apply(lambda r: f"{_txt(r['primarySymbol'])} — {_txt(r['name'])} ({_txt(r['exchange'])})", axis=1).tolist()
            sel_idx = st.selectbox("Choose Company", range(len(options)), format_func=lambda i: options[i])

        else:
            st.markdown("**Create Alert Rule**")
            sym_opts = df_raw["primarySymbol"].dropna().astype(str).tolist()
            a_sym = st.selectbox("Stock Symbol", sym_opts, key="a_sym_pick")
            a_rule = st.selectbox(
                "Condition",
                list(ALERT_RULES.keys()),
                key="a_rule_pick",
                format_func=lambda k: ALERT_RULES[k]["label"],
            )
            needs_thr = ALERT_RULES[a_rule]["cmp"] not in ("buy", "sell")
            a_thr = st.number_input("Target Value", step=10.0, key="a_thr_in", disabled=not needs_thr) if needs_thr else None
            a_note = st.text_input("Note (Optional)", key="a_note_in", placeholder="Buy dip / Exit trigger...")
            if st.button("+ Add Alert Rule", type="primary", use_container_width=True):
                new_item = {
                    "id": f"al_{uuid.uuid4().hex[:8]}",
                    "symbol": str(a_sym).strip().upper(),
                    "rule": a_rule,
                    "threshold": float(a_thr) if a_thr is not None else None,
                    "note": a_note.strip(),
                    "enabled": True,
                    "createdAt": datetime.now().isoformat(timespec="seconds"),
                }
                _save_alerts_state([new_item] + list(alerts))
                st.rerun()

            st.divider()
            a_filter = st.selectbox("Show Rules", ["All Rules", "Triggered Only", "Watching Only"], key="a_filter_sel")
            if st.button("★ Add 3 Quick Examples", use_container_width=True):
                samples = [
                    {"id": f"al_{uuid.uuid4().hex[:8]}", "symbol": "ITC", "rule": "roce_gte", "threshold": 25.0, "note": "High-ROCE compounder monitor", "enabled": True, "createdAt": datetime.now().isoformat(timespec="seconds")},
                    {"id": f"al_{uuid.uuid4().hex[:8]}", "symbol": "RELIANCE", "rule": "price_lte", "threshold": 1300.0, "note": "Target accumulation level", "enabled": True, "createdAt": datetime.now().isoformat(timespec="seconds")},
                    {"id": f"al_{uuid.uuid4().hex[:8]}", "symbol": "BEL", "rule": "fii_gte", "threshold": 15.0, "note": "Institutional holding threshold", "enabled": True, "createdAt": datetime.now().isoformat(timespec="seconds")},
                ]
                existing = {(x.get("symbol"), x.get("rule")) for x in alerts}
                merged = list(alerts) + [s for s in samples if (s["symbol"], s["rule"]) not in existing]
                _save_alerts_state(merged)
                st.rerun()
            if trig_cnt and st.button("✓ Clear Triggered Alerts", use_container_width=True):
                kept = [a for a, ev in alert_evals if not (a.get("enabled", True) is not False and ev["triggered"])]
                _save_alerts_state(kept)
                st.rerun()

        # Compact Exchange Coverage Footer in Sidebar
        st.divider()
        gen_str = str(meta.get("generatedAt") or "—").replace("T", " ")[:16]
        lp_str = str(meta.get("livePricesAt") or meta.get("generatedAt") or "—").replace("T", " ")[:16]
        st.markdown(
            f"""
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:#8ea3c2;margin-bottom:6px;">Exchange Coverage &amp; Sync</div>
            <div class="sb-meta-row"><span>Total / Dual</span><strong>{int(meta.get('totalCompanies', len(df_raw))):,} / {int(meta.get('dualListedCount', 0)):,}</strong></div>
            <div class="sb-meta-row"><span>NSE / BSE</span><strong>{int(meta.get('nseTotalCount', 0)):,} / {int(meta.get('bseTotalCount', 0)):,}</strong></div>
            <div class="sb-meta-row"><span>NSE BhavCopy</span><strong>{meta.get('nseBhavCopyDate') or '—'}</strong></div>
            <div class="sb-meta-row"><span>BSE BhavCopy</span><strong>{meta.get('bseBhavCopyDate') or '—'}</strong></div>
            <div class="sb-meta-row"><span>Updated (IST)</span><strong>{gen_str}</strong></div>
            <div class="sb-meta-row"><span>Live Prices (IST)</span><strong>{lp_str}</strong></div>
            <div class="sb-meta-row"><span>Pre-Market Cron</span><strong>08:30 IST (Mon–Fri)</strong></div>
            """,
            unsafe_allow_html=True,
        )

    # =========================================================================
    # VIEW 1: MARKET SCREENER & ANALYTICS
    # =========================================================================
    if view == "screener":
        df_f = filter_exchange(df_raw, ex_choice)
        df_f = filter_mcap(df_f, mcap_choice)
        if sec_choice != "All Sectors":
            df_f = df_f[df_f["sector"] == sec_choice]
        if search_q.strip():
            q = search_q.strip().lower()
            mask = (
                df_f["primarySymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_f["nseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_f["bseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_f["name"].fillna("").str.lower().str.contains(q, regex=False)
                | df_f["isin"].fillna("").str.lower().str.contains(q, regex=False)
                | df_f["bseCode"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
                | df_f["industry"].fillna("").str.lower().str.contains(q, regex=False)
            )
            df_f = df_f[mask]

        if preset == "Promoter Pledge Monitor (>5%)":
            df_f = df_f[df_f["promoterPledgedOfHoldingPct"] >= 5].sort_values("promoterPledgedOfHoldingPct", ascending=False)
        if price_min is not None:
            df_f = df_f[df_f["price"] >= price_min]
        if price_max is not None:
            df_f = df_f[df_f["price"] <= price_max]
        if eps_min is not None:
            df_f = df_f[df_f["eps"] >= eps_min]
        if rev_min is not None:
            df_f = df_f[df_f["revenueGrowth1Y"] >= rev_min]
        if pat_min is not None:
            df_f = df_f[df_f["netProfitGrowth1Y"] >= pat_min]
        if roe_min is not None:
            df_f = df_f[df_f["roe"] >= roe_min]
        if roce_min is not None:
            df_f = df_f[df_f["roce"] >= roce_min]
        if de_max is not None:
            df_f = df_f[df_f["debtToEquity"] <= de_max]
        if opm_min is not None:
            df_f = df_f[df_f["opmEbitdaPct"] >= opm_min]
        if pe_min is not None:
            df_f = df_f[df_f["peRatio"] >= pe_min]
        if pe_max is not None:
            df_f = df_f[(df_f["peRatio"] > 0) & (df_f["peRatio"] <= pe_max)]
        if pb_max is not None:
            df_f = df_f[(df_f["pbRatio"] > 0) & (df_f["pbRatio"] <= pb_max)]
        if fcf_min is not None:
            df_f = df_f[df_f["freeCashFlowCr"] >= fcf_min]
        if prom_min is not None:
            df_f = df_f[df_f["promoterHoldingPct"] >= prom_min]
        if pledge_max is not None:
            df_f = df_f[df_f["promoterPledgedOfHoldingPct"] <= pledge_max]
        if fii_min is not None:
            df_f = df_f[df_f["fiiHoldingPct"] >= fii_min]
        if dii_min is not None:
            df_f = df_f[df_f["diiHoldingPct"] >= dii_min]

        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Screened Companies", f"{len(df_f):,}")
        med_roe = df_f["roe"].median() if not df_f["roe"].dropna().empty else None
        med_roce = df_f["roce"].median() if not df_f["roce"].dropna().empty else None
        k2.metric("Median ROE / ROCE", f"{med_roe:.1f}% / {med_roce:.1f}%" if (med_roe is not None and med_roce is not None) else "—")
        pe_pos = df_f[(df_f["peRatio"] > 0) & (df_f["peRatio"] < 500)]["peRatio"]
        pb_pos = df_f[(df_f["pbRatio"] > 0) & (df_f["pbRatio"] < 100)]["pbRatio"]
        k3.metric("Median P/E & P/B", f"{pe_pos.median():.1f}x / {pb_pos.median():.1f}x" if (not pe_pos.empty and not pb_pos.empty) else "—")
        fcf_pct = (df_f["freeCashFlowCr"] > 0).mean() * 100 if len(df_f) else 0
        de_pct = (df_f["debtToEquity"] < 0.5).mean() * 100 if len(df_f) else 0
        k4.metric("FCF+ / Low D/E", f"{fcf_pct:.0f}% / {de_pct:.0f}%")
        k5.metric("Pledge Risk (>10%)", f"{int((df_f['promoterPledgedOfHoldingPct'] > 10).sum()):,}")

        ch1, ch2 = st.columns(2)
        with ch1:
            sec_df = (
                df_f.assign(sec=df_f["sector"].fillna("Unclassified"))
                .groupby("sec", as_index=False)
                .agg(Count=("primarySymbol", "count"), Median_ROCE=("roce", "median"))
                .sort_values("Count", ascending=False)
                .head(10)
            )
            fig_sec = px.bar(
                sec_df.sort_values("Count"),
                x="Count", y="sec", orientation="h", color="Median_ROCE", color_continuous_scale="Tealgrn",
                title="Top Sectors by Screened Count & Median ROCE",
                labels={"sec": "Sector", "Median_ROCE": "Median ROCE %"},
                template="plotly_dark", height=310,
            )
            fig_sec.update_layout(margin=dict(l=10, r=10, t=38, b=10), paper_bgcolor="#121a29", plot_bgcolor="#121a29")
            st.plotly_chart(fig_sec, use_container_width=True)

        with ch2:
            scat = df_f[(df_f["peRatio"] > 0) & (df_f["peRatio"] <= 80) & (df_f["roce"] >= -20) & (df_f["roce"] <= 75)].head(200).copy()
            if not scat.empty:
                scat["Tag"] = scat.apply(
                    lambda r: "Pledged >10%" if (pd.notna(r["promoterPledgedOfHoldingPct"]) and r["promoterPledgedOfHoldingPct"] > 10)
                    else ("FCF+" if (pd.notna(r["freeCashFlowCr"]) and r["freeCashFlowCr"] > 0) else "FCF-/NA"),
                    axis=1,
                )
                fig_sc = px.scatter(
                    scat, x="peRatio", y="roce", color="Tag", hover_name="primarySymbol",
                    hover_data=["name", "marketCapCr", "roe", "debtToEquity"],
                    color_discrete_map={"FCF+": "#10b981", "FCF-/NA": "#3b82f6", "Pledged >10%": "#f59e0b"},
                    title="Valuation vs Capital Efficiency (P/E vs ROCE %)",
                    labels={"peRatio": "P/E Ratio", "roce": "ROCE %"},
                    template="plotly_dark", height=310,
                )
                fig_sc.update_layout(margin=dict(l=10, r=10, t=38, b=10), paper_bgcolor="#121a29", plot_bgcolor="#121a29")
                st.plotly_chart(fig_sc, use_container_width=True)
            else:
                st.info("Not enough P/E & ROCE records in current filter.")

        ch3, ch4 = st.columns(2)
        with ch3:
            de_series = df_f["debtToEquity"].apply(
                lambda x: "N/A" if pd.isna(x) else ("Zero/Low (≤0.2)" if x <= 0.2 else ("Moderate (0.2-1)" if x <= 1.0 else "Leveraged (>1)"))
            ).value_counts().reset_index()
            de_series.columns = ["Tier", "Count"]
            fig_de = px.pie(de_series, names="Tier", values="Count", hole=0.45, title="Debt / Equity Distribution (Screened)", template="plotly_dark", height=290)
            fig_de.update_layout(margin=dict(l=10, r=10, t=38, b=10), paper_bgcolor="#121a29")
            st.plotly_chart(fig_de, use_container_width=True)

        with ch4:
            leaders = df_f[df_f["roce"].notna() & df_f["roe"].notna() & (df_f["roce"] < 150) & ((df_f["marketCapCr"].isna()) | (df_f["marketCapCr"] >= 500))].sort_values("roce", ascending=False).head(10)
            if not leaders.empty:
                fig_lead = px.bar(
                    leaders.sort_values("roce"), x="roce", y="primarySymbol", orientation="h",
                    hover_data=["name", "roe", "marketCapCr"],
                    title="Top Screened ROCE Leaders (%)", labels={"roce": "ROCE %", "primarySymbol": "Symbol"},
                    template="plotly_dark", height=290,
                )
                fig_lead.update_layout(margin=dict(l=10, r=10, t=38, b=10), paper_bgcolor="#121a29", plot_bgcolor="#121a29")
                st.plotly_chart(fig_lead, use_container_width=True)

        tc1, tc2 = st.columns([5, 1.5])
        tc1.subheader(f"Listed Companies Screener ({len(df_f):,} matching)")
        tc2.download_button(
            "⬇ Export Filtered CSV",
            data=df_f.to_csv(index=False).encode("utf-8"),
            file_name=f"india_stocks_screened_{len(df_f)}.csv",
            mime="text/csv",
            use_container_width=True,
        )

        show_cols = [
            "primarySymbol", "name", "exchange", "bseCode", "sector", "price", "changePct",
            "marketCapCr", "eps", "revenueGrowth1Y", "netProfitGrowth1Y", "roe", "roce",
            "debtToEquity", "opmEbitdaPct", "peRatio", "pbRatio", "freeCashFlowCr",
            "promoterHoldingPct", "promoterPledgedOfHoldingPct", "fiiHoldingPct", "diiHoldingPct",
        ]
        st.dataframe(
            df_f[show_cols],
            use_container_width=True,
            height=500,
            hide_index=True,
            column_config={
                "primarySymbol": "Symbol",
                "name": "Company",
                "exchange": "Exchange",
                "bseCode": "BSE Code",
                "sector": "Sector",
                "price": st.column_config.NumberColumn("Price (₹)", format="₹%.2f"),
                "changePct": st.column_config.NumberColumn("1D %", format="%.2f%%"),
                "marketCapCr": st.column_config.NumberColumn("MCap (Cr)", format="₹%.0f"),
                "eps": st.column_config.NumberColumn("EPS (₹)", format="%.2f"),
                "revenueGrowth1Y": st.column_config.NumberColumn("Rev Gr %", format="%.2f%%"),
                "netProfitGrowth1Y": st.column_config.NumberColumn("Profit Gr %", format="%.2f%%"),
                "roe": st.column_config.NumberColumn("ROE %", format="%.2f%%"),
                "roce": st.column_config.NumberColumn("ROCE %", format="%.2f%%"),
                "debtToEquity": st.column_config.NumberColumn("D/E", format="%.2f"),
                "opmEbitdaPct": st.column_config.NumberColumn("OPM %", format="%.2f%%"),
                "peRatio": st.column_config.NumberColumn("P/E", format="%.2f"),
                "pbRatio": st.column_config.NumberColumn("P/B", format="%.2f"),
                "freeCashFlowCr": st.column_config.NumberColumn("FCF (Cr)", format="₹%.0f"),
                "promoterHoldingPct": st.column_config.NumberColumn("Promoter %", format="%.2f%%"),
                "promoterPledgedOfHoldingPct": st.column_config.NumberColumn("Pledged %", format="%.2f%%"),
                "fiiHoldingPct": st.column_config.NumberColumn("FII %", format="%.2f%%"),
                "diiHoldingPct": st.column_config.NumberColumn("DII %", format="%.2f%%"),
            },
        )

    # =========================================================================
    # VIEW 2: BUY / SELL SIGNALS (FUNDAMENTALS)
    # =========================================================================
    elif view == "signals":
        st.caption(
            "Rules-based 5-pillar fundamental scoring engine (0–100) across Capital Efficiency, Growth, Margins & Cash Flow, Balance Sheet & Promoter Pledge Risk, and Valuation. For research only — not investment advice."
        )
        df_sig = df_scored_default if style_label == "balanced" else score_dataframe(df_raw, style=style_label)
        df_sig = df_sig[df_sig["signalScore"].notna()].copy()
        df_sig["signalScore"] = df_sig["signalScore"].astype(int)

        univ = filter_exchange(df_sig, sig_ex)
        univ = filter_mcap(univ, sig_mcap)
        if sig_price_min is not None:
            univ = univ[univ["price"] >= sig_price_min]
        if sig_price_max is not None:
            univ = univ[univ["price"] <= sig_price_max]
        if sig_fii_min is not None:
            univ = univ[univ["fiiHoldingPct"] >= sig_fii_min]
        if sig_dii_min is not None:
            univ = univ[univ["diiHoldingPct"] >= sig_dii_min]
        if sig_sec != "All Sectors":
            univ = univ[univ["sector"] == sig_sec]
        if sig_search.strip():
            q = sig_search.strip().lower()
            univ = univ[
                univ["primarySymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | univ["nseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | univ["bseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | univ["bseCode"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
                | univ["industry"].fillna("").str.lower().str.contains(q, regex=False)
                | univ["name"].fillna("").str.lower().str.contains(q, regex=False)
                | univ["isin"].fillna("").str.lower().str.contains(q, regex=False)
            ]

        sk1, sk2, sk3, sk4, sk5 = st.columns(5)
        sk1.metric("Strong Buy (≥75)", f"{int((univ['signalLabel'] == 'STRONG BUY').sum()):,}")
        sk2.metric("Buy / Accumulate (60–74)", f"{int((univ['signalLabel'] == 'BUY').sum()):,}")
        sk3.metric("Hold / Watch (42–59)", f"{int((univ['signalLabel'] == 'HOLD').sum()):,}")
        sk4.metric("Reduce / Caution (28–41)", f"{int((univ['signalLabel'] == 'REDUCE').sum()):,}")
        sk5.metric("Strong Sell / Avoid (<28)", f"{int((univ['signalLabel'] == 'STRONG SELL').sum()):,}")

        col_buy, col_sell = st.columns(2)
        with col_buy:
            st.subheader("🟢 Top Fundamental Buy Candidates")
            top_buys = univ[univ["signalLabel"].isin(["STRONG BUY", "BUY"])].sort_values(["signalScore", "marketCapCr"], ascending=[False, False]).head(5)
            for _, r in top_buys.iterrows():
                st.markdown(
                    f"""<div class="sig-card-box">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong>{_txt(r['primarySymbol'])} — {_txt(r['name'])}</strong>
                      <span class="pill-buy">{r['signalLabel']} · {int(r['signalScore'])}/100</span>
                    </div>
                    <div style="font-size:12px;color:#94a3b8;margin-top:4px;">
                      {_txt(r['exchange'])} · MCap {fmt_cr(r['marketCapCr'])} · Price {_fnum(r['price'], prefix='₹')} · P/E {_fnum(r['peRatio'], dec=1)} · ROCE {_fnum(r['roce'], '%', dec=1)} · ROE {_fnum(r['roe'], '%', dec=1)}
                    </div>
                    <div style="font-size:12px;color:#10b981;margin-top:4px;">{_txt(r['drivers'])}</div>
                    </div>""",
                    unsafe_allow_html=True,
                )

        with col_sell:
            st.subheader("🔴 Top Fundamental Sell / Avoid Flags")
            top_sells = univ[univ["signalLabel"].isin(["STRONG SELL", "REDUCE"])].sort_values(["signalScore", "marketCapCr"], ascending=[True, False]).head(5)
            for _, r in top_sells.iterrows():
                st.markdown(
                    f"""<div class="sig-card-box">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong>{_txt(r['primarySymbol'])} — {_txt(r['name'])}</strong>
                      <span class="pill-sell">{r['signalLabel']} · {int(r['signalScore'])}/100</span>
                    </div>
                    <div style="font-size:12px;color:#94a3b8;margin-top:4px;">
                      {_txt(r['exchange'])} · MCap {fmt_cr(r['marketCapCr'])} · Price {_fnum(r['price'], prefix='₹')} · P/E {_fnum(r['peRatio'], dec=1)} · ROCE {_fnum(r['roce'], '%', dec=1)} · ROE {_fnum(r['roe'], '%', dec=1)}
                    </div>
                    <div style="font-size:12px;color:#ef4444;margin-top:4px;">{_txt(r['drivers'])}</div>
                    </div>""",
                    unsafe_allow_html=True,
                )

        if sig_action == "All Buys (Strong Buy + Buy)":
            sig_df_show = univ[univ["signalLabel"].isin(["STRONG BUY", "BUY"])]
        elif sig_action == "All Sells (Strong Sell + Reduce)":
            sig_df_show = univ[univ["signalLabel"].isin(["STRONG SELL", "REDUCE"])]
        elif sig_action == "All Rated Signals":
            sig_df_show = univ
        else:
            sig_df_show = univ[univ["signalLabel"] == sig_action]

        sig_df_show = sig_df_show.sort_values(["signalScore", "marketCapCr"], ascending=[False, False])

        st1, st2 = st.columns([5, 1.5])
        st1.subheader(f"Fundamental Buy / Sell Recommendations ({len(sig_df_show):,} rated)")
        st2.download_button(
            "⬇ Export Signals CSV",
            data=sig_df_show.to_csv(index=False).encode("utf-8"),
            file_name=f"india_fundamental_signals_{style_label}.csv",
            mime="text/csv",
            use_container_width=True,
        )

        sig_cols = [
            "primarySymbol", "name", "signalLabel", "signalScore", "exchange",
            "marketCapCr", "price", "peRatio", "pbRatio", "roce", "roe",
            "revenueGrowth1Y", "netProfitGrowth1Y", "opmEbitdaPct", "debtToEquity",
            "freeCashFlowCr", "promoterPledgedOfHoldingPct", "fiiHoldingPct", "diiHoldingPct", "drivers",
        ]
        st.dataframe(
            sig_df_show[sig_cols],
            use_container_width=True,
            height=500,
            hide_index=True,
            column_config={
                "primarySymbol": "Symbol",
                "name": "Company",
                "signalLabel": "Signal",
                "signalScore": st.column_config.ProgressColumn("Score / 100", min_value=0, max_value=100, format="%d"),
                "exchange": "Exchange",
                "marketCapCr": st.column_config.NumberColumn("MCap (Cr)", format="₹%.0f"),
                "price": st.column_config.NumberColumn("Price (₹)", format="₹%.2f"),
                "peRatio": st.column_config.NumberColumn("P/E", format="%.2f"),
                "pbRatio": st.column_config.NumberColumn("P/B", format="%.2f"),
                "roce": st.column_config.NumberColumn("ROCE %", format="%.2f%%"),
                "roe": st.column_config.NumberColumn("ROE %", format="%.2f%%"),
                "revenueGrowth1Y": st.column_config.NumberColumn("Rev Gr %", format="%.2f%%"),
                "netProfitGrowth1Y": st.column_config.NumberColumn("Profit Gr %", format="%.2f%%"),
                "opmEbitdaPct": st.column_config.NumberColumn("OPM %", format="%.2f%%"),
                "debtToEquity": st.column_config.NumberColumn("D/E", format="%.2f"),
                "freeCashFlowCr": st.column_config.NumberColumn("FCF (Cr)", format="₹%.0f"),
                "promoterPledgedOfHoldingPct": st.column_config.NumberColumn("Pledged %", format="%.2f%%"),
                "fiiHoldingPct": st.column_config.NumberColumn("FII %", format="%.2f%%"),
                "diiHoldingPct": st.column_config.NumberColumn("DII %", format="%.2f%%"),
                "drivers": "Key Drivers & Risk Flags",
            },
        )

    # =========================================================================
    # VIEW: FII / DII SHAREHOLDING CHANGES
    # =========================================================================
    elif view == "fii":
        st.caption(
            "Tracks latest Quarter-over-Quarter (3M Δ) and Half-Year (6M Δ) ownership shifts (% points) across FII, DII, Mutual Funds, Insurance Firms, and Promoters for all listed NSE & BSE companies."
        )
        df_fii = filter_exchange(df_raw, fii_ex)
        df_fii = filter_mcap(df_fii, fii_mcap)
        if fii_sec != "All Sectors":
            df_fii = df_fii[df_fii["sector"] == fii_sec]
        if fii_search.strip():
            q = fii_search.strip().lower()
            df_fii = df_fii[
                df_fii["primarySymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_fii["nseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_fii["bseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_fii["bseCode"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
                | df_fii["name"].fillna("").str.lower().str.contains(q, regex=False)
                | df_fii["isin"].fillna("").str.lower().str.contains(q, regex=False)
                | df_fii["industry"].fillna("").str.lower().str.contains(q, regex=False)
            ]

        f3 = df_fii["fiiChange3MPct"]
        d3 = df_fii["diiChange3MPct"]
        if fii_flow == "Both FII & DII Buying (3M Δ > 0)":
            df_fii = df_fii[(f3 > 0) & (d3 > 0)]
        elif fii_flow == "Both FII & DII Selling (3M Δ < 0)":
            df_fii = df_fii[(f3 < 0) & (d3 < 0)]
        elif fii_flow == "Strong FII Buying (3M Δ ≥ +1%)":
            df_fii = df_fii[f3 >= 1.0]
        elif fii_flow == "Sharp FII Selling (3M Δ ≤ -1%)":
            df_fii = df_fii[f3 <= -1.0]
        elif fii_flow == "Strong DII Buying (3M Δ ≥ +1%)":
            df_fii = df_fii[d3 >= 1.0]
        elif fii_flow == "Sharp DII Selling (3M Δ ≤ -1%)":
            df_fii = df_fii[d3 <= -1.0]
        elif fii_flow == "Rotation: FII Selling · DII Buying":
            df_fii = df_fii[(f3 < 0) & (d3 > 0)]
        elif fii_flow == "Rotation: FII Buying · DII Selling":
            df_fii = df_fii[(f3 > 0) & (d3 < 0)]

        if fii_chg3m_min is not None:
            df_fii = df_fii[df_fii["fiiChange3MPct"] >= fii_chg3m_min]
        if fii_chg3m_max is not None:
            df_fii = df_fii[df_fii["fiiChange3MPct"] <= fii_chg3m_max]
        if dii_chg3m_min is not None:
            df_fii = df_fii[df_fii["diiChange3MPct"] >= dii_chg3m_min]
        if dii_chg3m_max is not None:
            df_fii = df_fii[df_fii["diiChange3MPct"] <= dii_chg3m_max]
        if fii_hold_min is not None:
            df_fii = df_fii[df_fii["fiiHoldingPct"] >= fii_hold_min]
        if dii_hold_min is not None:
            df_fii = df_fii[df_fii["diiHoldingPct"] >= dii_hold_min]
        if fii_p_min is not None:
            df_fii = df_fii[df_fii["price"] >= fii_p_min]
        if fii_p_max is not None:
            df_fii = df_fii[df_fii["price"] <= fii_p_max]

        with_data_cnt = int((df_fii["fiiChange3MPct"].notna() | df_fii["diiChange3MPct"].notna()).sum())
        fii_up = int((df_fii["fiiChange3MPct"] > 0).sum())
        fii_dn = int((df_fii["fiiChange3MPct"] < 0).sum())
        dii_up = int((df_fii["diiChange3MPct"] > 0).sum())
        dii_dn = int((df_fii["diiChange3MPct"] < 0).sum())
        both_buy = int(((df_fii["fiiChange3MPct"] > 0) & (df_fii["diiChange3MPct"] > 0)).sum())
        both_sell = int(((df_fii["fiiChange3MPct"] < 0) & (df_fii["diiChange3MPct"] < 0)).sum())

        fk1, fk2, fk3, fk4, fk5 = st.columns(5)
        fk1.metric("Matching Companies", f"{len(df_fii):,}", f"{with_data_cnt:,} with 3M change")
        fk2.metric("FII Increased (3M)", f"{fii_up:,}", f"{fii_dn:,} decreased")
        fk3.metric("DII Increased (3M)", f"{dii_up:,}", f"{dii_dn:,} decreased")
        fk4.metric("Both FII & DII Buying", f"{both_buy:,}")
        fk5.metric("Both FII & DII Selling", f"{both_sell:,}")

        liq_pool = df_fii[df_fii["instChange3MPct"].notna() & ((df_fii["marketCapCr"].isna()) | (df_fii["marketCapCr"] >= 500))]
        if liq_pool.empty:
            liq_pool = df_fii[df_fii["instChange3MPct"].notna()]

        c_fbuy, c_fsell = st.columns(2)
        with c_fbuy:
            st.subheader("🟢 Top FII + DII Accumulation (3M Combined Δ)")
            top_fbuy = liq_pool[liq_pool["instChange3MPct"] > 0].sort_values("instChange3MPct", ascending=False).head(5)
            for _, r in top_fbuy.iterrows():
                f3_s = f"{float(r['fiiChange3MPct']):+.2f}%" if pd.notna(r["fiiChange3MPct"]) else "—"
                d3_s = f"{float(r['diiChange3MPct']):+.2f}%" if pd.notna(r["diiChange3MPct"]) else "—"
                st.markdown(
                    f"""<div class="sig-card-box">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong>{_txt(r['primarySymbol'])} — {_txt(r['name'])}</strong>
                      <span class="pill-buy">Net {float(r['instChange3MPct']):+.2f}%</span>
                    </div>
                    <div style="font-size:12px;color:#94a3b8;margin-top:4px;">
                      {_txt(r['exchange'])} · MCap {fmt_cr(r['marketCapCr'])} · Price {_fnum(r['price'], prefix='₹')} · FII {_fnum(r['fiiHoldingPct'], '%')} ({f3_s}) · DII {_fnum(r['diiHoldingPct'], '%')} ({d3_s})
                    </div></div>""",
                    unsafe_allow_html=True,
                )

        with c_fsell:
            st.subheader("🔴 Top FII + DII Outflows (3M Combined Δ)")
            top_fsell = liq_pool[liq_pool["instChange3MPct"] < 0].sort_values("instChange3MPct", ascending=True).head(5)
            for _, r in top_fsell.iterrows():
                f3_s = f"{float(r['fiiChange3MPct']):+.2f}%" if pd.notna(r["fiiChange3MPct"]) else "—"
                d3_s = f"{float(r['diiChange3MPct']):+.2f}%" if pd.notna(r["diiChange3MPct"]) else "—"
                st.markdown(
                    f"""<div class="sig-card-box">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong>{_txt(r['primarySymbol'])} — {_txt(r['name'])}</strong>
                      <span class="pill-sell">Net {float(r['instChange3MPct']):+.2f}%</span>
                    </div>
                    <div style="font-size:12px;color:#94a3b8;margin-top:4px;">
                      {_txt(r['exchange'])} · MCap {fmt_cr(r['marketCapCr'])} · Price {_fnum(r['price'], prefix='₹')} · FII {_fnum(r['fiiHoldingPct'], '%')} ({f3_s}) · DII {_fnum(r['diiHoldingPct'], '%')} ({d3_s})
                    </div></div>""",
                    unsafe_allow_html=True,
                )

        df_fii_sorted = df_fii.sort_values(["instChange3MPct", "marketCapCr"], ascending=[False, False], na_position="last")
        ft1, ft2 = st.columns([5, 1.5])
        ft1.subheader(f"All Companies FII & DII Shareholding Changes ({len(df_fii_sorted):,})")
        ft2.download_button(
            "⬇ Export FII/DII CSV",
            data=df_fii_sorted.to_csv(index=False).encode("utf-8"),
            file_name=f"india_fii_dii_changes_{len(df_fii_sorted)}.csv",
            mime="text/csv",
            use_container_width=True,
        )

        fii_cols = [
            "primarySymbol", "name", "exchange", "marketCapCr", "price",
            "fiiHoldingPct", "fiiChange3MPct", "fiiChange6MPct",
            "diiHoldingPct", "diiChange3MPct", "diiChange6MPct",
            "instChange3MPct", "mfHoldingPct", "mfChange3MPct",
            "promoterHoldingPct", "promoterChange3MPct", "insuranceHoldingPct", "roce",
        ]
        st.dataframe(
            df_fii_sorted[fii_cols],
            use_container_width=True,
            height=500,
            hide_index=True,
            column_config={
                "primarySymbol": "Symbol",
                "name": "Company",
                "exchange": "Exchange",
                "marketCapCr": st.column_config.NumberColumn("MCap (Cr)", format="₹%.0f"),
                "price": st.column_config.NumberColumn("Price (₹)", format="₹%.2f"),
                "fiiHoldingPct": st.column_config.NumberColumn("FII %", format="%.2f%%"),
                "fiiChange3MPct": st.column_config.NumberColumn("FII 3M Δ", format="%.2f%%"),
                "fiiChange6MPct": st.column_config.NumberColumn("FII 6M Δ", format="%.2f%%"),
                "diiHoldingPct": st.column_config.NumberColumn("DII %", format="%.2f%%"),
                "diiChange3MPct": st.column_config.NumberColumn("DII 3M Δ", format="%.2f%%"),
                "diiChange6MPct": st.column_config.NumberColumn("DII 6M Δ", format="%.2f%%"),
                "instChange3MPct": st.column_config.NumberColumn("FII+DII 3M Δ", format="%.2f%%"),
                "mfHoldingPct": st.column_config.NumberColumn("MF %", format="%.2f%%"),
                "mfChange3MPct": st.column_config.NumberColumn("MF 3M Δ", format="%.2f%%"),
                "promoterHoldingPct": st.column_config.NumberColumn("Prom %", format="%.2f%%"),
                "promoterChange3MPct": st.column_config.NumberColumn("Prom 3M Δ", format="%.2f%%"),
                "insuranceHoldingPct": st.column_config.NumberColumn("Ins %", format="%.2f%%"),
                "roce": st.column_config.NumberColumn("ROCE %", format="%.2f%%"),
            },
        )

    # =========================================================================
    # VIEW: PROMOTER PLEDGE & ENCUMBRANCE MONITOR
    # =========================================================================
    elif view == "pledge":
        st.caption(
            "Tracks Pledged % of Promoter Stake, Pledged % of Total Equity, Unpledged Promoter Stake %, estimated Pledged Value (₹ Cr), Debt/Equity stress, and 3M/6M Promoter changes across every NSE & BSE equity."
        )
        df_pl = filter_exchange(df_raw, pl_ex)
        df_pl = filter_mcap(df_pl, pl_mcap)
        if pl_sec != "All Sectors":
            df_pl = df_pl[df_pl["sector"] == pl_sec]
        if pl_search.strip():
            q = pl_search.strip().lower()
            df_pl = df_pl[
                df_pl["primarySymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_pl["nseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_pl["bseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_pl["bseCode"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
                | df_pl["name"].fillna("").str.lower().str.contains(q, regex=False)
                | df_pl["isin"].fillna("").str.lower().str.contains(q, regex=False)
                | df_pl["industry"].fillna("").str.lower().str.contains(q, regex=False)
            ]

        p_col = df_pl["promoterPledgedOfHoldingPct"]
        if pl_tier == "Any Promoter Pledge (> 0%)":
            df_pl = df_pl[p_col > 0]
        elif pl_tier == "Critical Pledge (≥ 50%)":
            df_pl = df_pl[p_col >= 50]
        elif pl_tier == "High Risk (25% – 50%)":
            df_pl = df_pl[(p_col >= 25) & (p_col < 50)]
        elif pl_tier == "Moderate (10% – 25%)":
            df_pl = df_pl[(p_col >= 10) & (p_col < 25)]
        elif pl_tier == "Low Pledge (0.1% – 10%)":
            df_pl = df_pl[(p_col > 0) & (p_col < 10)]
        elif pl_tier == "Zero Pledge (0% Clean)":
            df_pl = df_pl[(p_col == 0) & (df_pl["promoterHoldingPct"] > 0)]
        elif pl_tier == "High Pledge (≥25%) + Debt (D/E ≥ 1)":
            df_pl = df_pl[(p_col >= 25) & (df_pl["debtToEquity"] >= 1.0)]

        if pl_pct_min is not None:
            df_pl = df_pl[df_pl["promoterPledgedOfHoldingPct"] >= pl_pct_min]
        if pl_pct_max is not None:
            df_pl = df_pl[df_pl["promoterPledgedOfHoldingPct"] <= pl_pct_max]
        if pl_prom_min is not None:
            df_pl = df_pl[df_pl["promoterHoldingPct"] >= pl_prom_min]
        if pl_val_min is not None:
            df_pl = df_pl[df_pl["pledgedValueCr"] >= pl_val_min]
        if pl_p_min is not None:
            df_pl = df_pl[df_pl["price"] >= pl_p_min]
        if pl_p_max is not None:
            df_pl = df_pl[df_pl["price"] <= pl_p_max]

        with_prom_cnt = int(df_pl["promoterHoldingPct"].notna().sum())
        clean_cnt = int(((df_pl["promoterHoldingPct"] > 0) & (df_pl["promoterPledgedOfHoldingPct"] == 0)).sum())
        any_cnt = int((df_pl["promoterPledgedOfHoldingPct"] > 0).sum())
        crit_cnt = int((df_pl["promoterPledgedOfHoldingPct"] >= 50).sum())
        tot_pled_cr = float(df_pl["pledgedValueCr"].fillna(0.0).sum())

        pk1, pk2, pk3, pk4, pk5 = st.columns(5)
        pk1.metric("Matching Companies", f"{len(df_pl):,}", f"{with_prom_cnt:,} with promoter data")
        pk2.metric("Clean 0% Pledged", f"{clean_cnt:,}")
        pk3.metric("Any Pledge (>0%)", f"{any_cnt:,}")
        pk4.metric("Critical Risk (≥50%)", f"{crit_cnt:,}")
        pk5.metric("Est. Pledged Value", fmt_cr(tot_pled_cr))

        pl_pos = df_pl[df_pl["promoterPledgedOfHoldingPct"] > 0]
        pl_liq = pl_pos[(pl_pos["marketCapCr"].isna()) | (pl_pos["marketCapCr"] >= 500)]
        if len(pl_liq) < 5:
            pl_liq = pl_pos

        cp1, cp2 = st.columns(2)
        with cp1:
            st.subheader("🚨 Highest Pledged % of Promoter Stake")
            top_pct = pl_liq.sort_values(["promoterPledgedOfHoldingPct", "marketCapCr"], ascending=[False, False]).head(5)
            for _, r in top_pct.iterrows():
                pv_txt = fmt_cr(r["pledgedValueCr"])
                de_txt = _fnum(r["debtToEquity"])
                st.markdown(
                    f"""<div class="sig-card-box">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong>{_txt(r['primarySymbol'])} — {_txt(r['name'])}</strong>
                      <span class="pill-sell">{float(r['promoterPledgedOfHoldingPct']):.1f}% Pledged</span>
                    </div>
                    <div style="font-size:12px;color:#94a3b8;margin-top:4px;">
                      {_txt(r['exchange'])} · MCap {fmt_cr(r['marketCapCr'])} · Prom {_fnum(r['promoterHoldingPct'], '%')} · Pledged Val {pv_txt} · D/E {de_txt}
                    </div></div>""",
                    unsafe_allow_html=True,
                )

        with cp2:
            st.subheader("💰 Largest Pledged Market Value (₹ Cr)")
            top_val = pl_pos[pl_pos["pledgedValueCr"] > 0].sort_values("pledgedValueCr", ascending=False).head(5)
            for _, r in top_val.iterrows():
                pv_txt = fmt_cr(r["pledgedValueCr"])
                de_txt = _fnum(r["debtToEquity"])
                st.markdown(
                    f"""<div class="sig-card-box">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong>{_txt(r['primarySymbol'])} — {_txt(r['name'])}</strong>
                      <span class="pill-sell">{pv_txt}</span>
                    </div>
                    <div style="font-size:12px;color:#94a3b8;margin-top:4px;">
                      {_txt(r['exchange'])} · MCap {fmt_cr(r['marketCapCr'])} · Prom {_fnum(r['promoterHoldingPct'], '%')} · Pledged {_fnum(r['promoterPledgedOfHoldingPct'], '%')} · D/E {de_txt}
                    </div></div>""",
                    unsafe_allow_html=True,
                )

        df_pl_sorted = df_pl.sort_values(["promoterPledgedOfHoldingPct", "marketCapCr"], ascending=[False, False], na_position="last")
        pt1, pt2 = st.columns([5, 1.5])
        pt1.subheader(f"All Companies Promoter Pledge Data ({len(df_pl_sorted):,})")
        pt2.download_button(
            "⬇ Export Pledge CSV",
            data=df_pl_sorted.to_csv(index=False).encode("utf-8"),
            file_name=f"india_promoter_pledge_data_{len(df_pl_sorted)}.csv",
            mime="text/csv",
            use_container_width=True,
        )

        pl_cols = [
            "primarySymbol", "name", "exchange", "marketCapCr", "price",
            "promoterHoldingPct", "promoterPledgedOfHoldingPct", "promoterPledgedTotalPct",
            "unpledgedPromoterPct", "pledgedValueCr", "promoterChange3MPct", "promoterChange6MPct",
            "debtToEquity", "roce", "pledgeRiskTier",
        ]
        st.dataframe(
            df_pl_sorted[pl_cols],
            use_container_width=True,
            height=500,
            hide_index=True,
            column_config={
                "primarySymbol": "Symbol",
                "name": "Company",
                "exchange": "Exchange",
                "marketCapCr": st.column_config.NumberColumn("MCap (Cr)", format="₹%.0f"),
                "price": st.column_config.NumberColumn("Price (₹)", format="₹%.2f"),
                "promoterHoldingPct": st.column_config.NumberColumn("Prom %", format="%.2f%%"),
                "promoterPledgedOfHoldingPct": st.column_config.NumberColumn("Pledged (% Prom)", format="%.2f%%"),
                "promoterPledgedTotalPct": st.column_config.NumberColumn("Pledged (% Tot Eq)", format="%.2f%%"),
                "unpledgedPromoterPct": st.column_config.NumberColumn("Unpledged %", format="%.2f%%"),
                "pledgedValueCr": st.column_config.NumberColumn("Pledged Val (Cr)", format="₹%.0f"),
                "promoterChange3MPct": st.column_config.NumberColumn("Prom 3M Δ", format="%.2f%%"),
                "promoterChange6MPct": st.column_config.NumberColumn("Prom 6M Δ", format="%.2f%%"),
                "debtToEquity": st.column_config.NumberColumn("D/E", format="%.2f"),
                "roce": st.column_config.NumberColumn("ROCE %", format="%.2f%%"),
                "pledgeRiskTier": "Risk Tier",
            },
        )

    # =========================================================================
    # VIEW: UNPLEDGED PROMOTER SHAREHOLDING DATA
    # =========================================================================
    elif view == "unpledge":
        st.caption(
            "Tracks Unpledged Promoter Stake (% of Total Equity), Unpledged % of Promoter Holding, estimated Unpledged Promoter Market Value (₹ Cr), 3M/6M Promoter stake changes, Debt/Equity, and ROCE across all NSE & BSE shares."
        )
        df_unpl = filter_exchange(df_raw, unpl_ex)
        df_unpl = filter_mcap(df_unpl, unpl_mcap)
        if unpl_sec != "All Sectors":
            df_unpl = df_unpl[df_unpl["sector"] == unpl_sec]
        if unpl_search.strip():
            q = unpl_search.strip().lower()
            df_unpl = df_unpl[
                df_unpl["primarySymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_unpl["nseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_unpl["bseSymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_unpl["bseCode"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
                | df_unpl["name"].fillna("").str.lower().str.contains(q, regex=False)
                | df_unpl["isin"].fillna("").str.lower().str.contains(q, regex=False)
                | df_unpl["industry"].fillna("").str.lower().str.contains(q, regex=False)
            ]

        pl_c = df_unpl["promoterPledgedOfHoldingPct"]
        pr_c = df_unpl["promoterHoldingPct"]
        unp_c = df_unpl["unpledgedPromoterPct"]
        if unpl_tier == "100% Unpledged (0% Pledge)":
            df_unpl = df_unpl[(pr_c > 0) & (pl_c == 0)]
        elif unpl_tier == "High Unpledged Skin (≥ 50% Clean)":
            df_unpl = df_unpl[(unp_c >= 50) & (pl_c == 0)]
        elif unpl_tier == "Partially Unpledged (1–99% Free)":
            df_unpl = df_unpl[(pl_c > 0) & (pl_c < 100)]
        elif unpl_tier == "100% Unpledged + Low Debt (D/E ≤ 0.5)":
            df_unpl = df_unpl[(pr_c > 0) & (pl_c == 0) & (df_unpl["debtToEquity"] <= 0.5)]
        elif unpl_tier == "100% Unpledged + ROCE ≥ 15% + P/E ≤ 25":
            df_unpl = df_unpl[(pr_c > 0) & (pl_c == 0) & (df_unpl["roce"] >= 15.0) & (df_unpl["peRatio"] > 0) & (df_unpl["peRatio"] <= 25.0)]

        if unpl_eq_min is not None:
            df_unpl = df_unpl[df_unpl["unpledgedPromoterPct"] >= unpl_eq_min]
        if unpl_prom_min is not None:
            df_unpl = df_unpl[df_unpl["unpledgedOfPromoterPct"] >= unpl_prom_min]
        if unpl_val_min is not None:
            df_unpl = df_unpl[df_unpl["unpledgedValueCr"] >= unpl_val_min]
        if unpl_de_max is not None:
            df_unpl = df_unpl[df_unpl["debtToEquity"] <= unpl_de_max]
        if unpl_p_min is not None:
            df_unpl = df_unpl[df_unpl["price"] >= unpl_p_min]
        if unpl_p_max is not None:
            df_unpl = df_unpl[df_unpl["price"] <= unpl_p_max]

        with_unpl_cnt = int(df_unpl["unpledgedPromoterPct"].notna().sum())
        full_unpl_cnt = int(((df_unpl["promoterHoldingPct"] > 0) & (df_unpl["promoterPledgedOfHoldingPct"] == 0)).sum())
        high_skin_cnt = int(((df_unpl["unpledgedPromoterPct"] >= 50) & (df_unpl["promoterPledgedOfHoldingPct"] == 0)).sum())
        partial_cnt = int(((df_unpl["promoterPledgedOfHoldingPct"] > 0) & (df_unpl["promoterPledgedOfHoldingPct"] < 100)).sum())
        tot_unpl_cr = float(df_unpl["unpledgedValueCr"].fillna(0.0).sum())

        uk1, uk2, uk3, uk4, uk5 = st.columns(5)
        uk1.metric("Matching Companies", f"{len(df_unpl):,}", f"{with_unpl_cnt:,} with unpledged data")
        uk2.metric("100% Unpledged", f"{full_unpl_cnt:,}")
        uk3.metric("High Skin (≥50% Free)", f"{high_skin_cnt:,}")
        uk4.metric("Partially Unpledged", f"{partial_cnt:,}")
        uk5.metric("Est. Unpledged Value", fmt_cr(tot_unpl_cr))

        unpl_clean = df_unpl[(df_unpl["promoterHoldingPct"] > 0) & (df_unpl["promoterPledgedOfHoldingPct"] == 0) & df_unpl["unpledgedPromoterPct"].notna()]
        unpl_liq = unpl_clean[(unpl_clean["marketCapCr"].isna()) | (unpl_clean["marketCapCr"] >= 500)]
        if len(unpl_liq) < 5:
            unpl_liq = unpl_clean

        cu1, cu2 = st.columns(2)
        with cu1:
            st.subheader("🛡️ Highest Unpledged Promoter Equity % (Clean)")
            top_upct = unpl_liq.sort_values(["unpledgedPromoterPct", "marketCapCr"], ascending=[False, False]).head(5)
            for _, r in top_upct.iterrows():
                uv_txt = fmt_cr(r["unpledgedValueCr"])
                de_txt = _fnum(r["debtToEquity"])
                st.markdown(
                    f"""<div class="sig-card-box">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong>{_txt(r['primarySymbol'])} — {_txt(r['name'])}</strong>
                      <span class="pill-buy">{float(r['unpledgedPromoterPct']):.1f}% Clean</span>
                    </div>
                    <div style="font-size:12px;color:#94a3b8;margin-top:4px;">
                      {_txt(r['exchange'])} · MCap {fmt_cr(r['marketCapCr'])} · Price {_fnum(r['price'], prefix='₹')} · Unpledged {uv_txt} · D/E {de_txt}
                    </div></div>""",
                    unsafe_allow_html=True,
                )

        with cu2:
            st.subheader("💎 Largest Unpledged Promoter Market Value (₹ Cr)")
            top_uval = unpl_clean[unpl_clean["unpledgedValueCr"] > 0].sort_values("unpledgedValueCr", ascending=False).head(5)
            for _, r in top_uval.iterrows():
                uv_txt = fmt_cr(r["unpledgedValueCr"])
                de_txt = _fnum(r["debtToEquity"])
                st.markdown(
                    f"""<div class="sig-card-box">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong>{_txt(r['primarySymbol'])} — {_txt(r['name'])}</strong>
                      <span class="pill-buy">{uv_txt}</span>
                    </div>
                    <div style="font-size:12px;color:#94a3b8;margin-top:4px;">
                      {_txt(r['exchange'])} · MCap {fmt_cr(r['marketCapCr'])} · Price {_fnum(r['price'], prefix='₹')} · Unpledged {_fnum(r['unpledgedPromoterPct'], '%')} · D/E {de_txt}
                    </div></div>""",
                    unsafe_allow_html=True,
                )

        df_unpl_sorted = df_unpl.sort_values(["unpledgedPromoterPct", "marketCapCr"], ascending=[False, False], na_position="last")
        ut1, ut2 = st.columns([5, 1.5])
        ut1.subheader(f"All Companies Unpledged Shareholding Data ({len(df_unpl_sorted):,})")
        ut2.download_button(
            "⬇ Export Unpledge CSV",
            data=df_unpl_sorted.to_csv(index=False).encode("utf-8"),
            file_name=f"india_unpledged_equity_data_{len(df_unpl_sorted)}.csv",
            mime="text/csv",
            use_container_width=True,
        )

        unpl_cols = [
            "primarySymbol", "name", "exchange", "marketCapCr", "price",
            "unpledgedPromoterPct", "unpledgedOfPromoterPct", "unpledgedValueCr",
            "promoterHoldingPct", "promoterPledgedOfHoldingPct", "promoterChange3MPct",
            "promoterChange6MPct", "debtToEquity", "roce", "unpledgeTier",
        ]
        st.dataframe(
            df_unpl_sorted[unpl_cols],
            use_container_width=True,
            height=500,
            hide_index=True,
            column_config={
                "primarySymbol": "Symbol",
                "name": "Company",
                "exchange": "Exchange",
                "marketCapCr": st.column_config.NumberColumn("MCap (Cr)", format="₹%.0f"),
                "price": st.column_config.NumberColumn("Price (₹)", format="₹%.2f"),
                "unpledgedPromoterPct": st.column_config.NumberColumn("Unpledged (% Tot Eq)", format="%.2f%%"),
                "unpledgedOfPromoterPct": st.column_config.NumberColumn("Free (% Prom)", format="%.2f%%"),
                "unpledgedValueCr": st.column_config.NumberColumn("Unpledged Val (Cr)", format="₹%.0f"),
                "promoterHoldingPct": st.column_config.NumberColumn("Prom %", format="%.2f%%"),
                "promoterPledgedOfHoldingPct": st.column_config.NumberColumn("Pledged %", format="%.2f%%"),
                "promoterChange3MPct": st.column_config.NumberColumn("Prom 3M Δ", format="%.2f%%"),
                "promoterChange6MPct": st.column_config.NumberColumn("Prom 6M Δ", format="%.2f%%"),
                "debtToEquity": st.column_config.NumberColumn("D/E", format="%.2f"),
                "roce": st.column_config.NumberColumn("ROCE %", format="%.2f%%"),
                "unpledgeTier": "Cleanliness Tier",
            },
        )

    # =========================================================================
    # VIEW: STOCK MARKET NEWS (SUMMARY BASIS: DOMESTIC & INTERNATIONAL)
    # =========================================================================
    elif view == "news":
        nh_l, nh_r = st.columns([4.5, 1.3])
        with st.spinner("Fetching live Domestic & International market news summaries..."):
            news_bundle = fetch_market_news()
        dom_all = news_bundle.get("domestic", [])
        intl_all = news_bundle.get("international", [])
        nh_l.caption(
            f"Summary-basis market intelligence with separate **Domestic (India NSE/BSE)** & **International (Global)** feeds · Updated: **{news_bundle.get('updatedAt', '—')}**"
        )
        if nh_r.button("↻ Refresh News", use_container_width=True, key="btn_refresh_news_top"):
            fetch_market_news.clear()
            st.rerun()

        # Precompute large-cap Indian symbol index for fast headline stock tagging
        large_caps = df_raw[df_raw["marketCapCr"].fillna(0) >= 10000].sort_values("marketCapCr", ascending=False).head(250)
        sym_lookup: List[tuple[str, str, Optional[float]]] = []
        for _, lr in large_caps.iterrows():
            sym = str(lr.get("primarySymbol") or "").strip().upper()
            if len(sym) >= 3 and sym not in _AMBIGUOUS_SYMS:
                pr = float(lr["price"]) if pd.notna(lr.get("price")) else None
                sym_lookup.append((sym, str(lr.get("name") or sym), pr))

        def _find_tickers(text: str) -> List[tuple[str, Optional[float]]]:
            up = text.upper()
            hits: List[tuple[str, Optional[float]]] = []
            seen_s = set()
            for sym, cname, pr in sym_lookup:
                if re.search(rf"\b{re.escape(sym)}\b", up):
                    if sym not in seen_s:
                        seen_s.add(sym)
                        hits.append((sym, pr))
                else:
                    short_name = re.sub(r"\s+(limited|ltd\.?|india)$", "", cname.strip(), flags=re.I).strip()
                    if len(short_name) >= 7 and short_name.upper() in up and sym not in seen_s:
                        seen_s.add(sym)
                        hits.append((sym, pr))
                if len(hits) >= 3:
                    break
            return hits

        def _render_news_region(raw_items: List[Dict[str, Any]], heading: str, region_key: str) -> None:
            q_news = str(news_search or "").strip().lower()
            now_unix = int(datetime.now(timezone.utc).timestamp())
            has_date_filter = (
                news_date_preset != "All Available Dates"
                or news_date_from is not None
                or news_date_to is not None
            )
            from_iso = news_date_from.isoformat() if news_date_from is not None else ""
            to_iso = news_date_to.isoformat() if news_date_to is not None else ""
            filtered = []
            for it in raw_items:
                if news_topic != "All Market Topics" and it["topic"] != news_topic:
                    continue
                if news_sent != "All Sentiment" and it["sentiment"] != news_sent:
                    continue
                if news_src != "All Sources" and it["source"] != news_src:
                    continue
                if has_date_filter:
                    item_ts = int(it.get("ts") or 0)
                    item_day = str(it.get("dateIst") or "")
                    if not item_ts:
                        continue
                    if news_date_preset == "Last 24 Hours":
                        if item_ts < now_unix - 86400:
                            continue
                    else:
                        if not item_day:
                            continue
                        if from_iso and item_day < from_iso:
                            continue
                        if to_iso and item_day > to_iso:
                            continue
                if q_news and q_news not in f"{it['title']} {it['summary']} {it['source']} {it['topic']}".lower():
                    continue
                filtered.append(it)

            bull_n = sum(1 for x in filtered if x["sentiment"] == "Bullish")
            bear_n = sum(1 for x in filtered if x["sentiment"] == "Cautious")
            neut_n = len(filtered) - bull_n - bear_n

            date_note = ""
            if news_date_preset == "Last 24 Hours":
                date_note = " · Last 24h"
            elif from_iso and to_iso:
                date_note = f" · {from_iso}" if from_iso == to_iso else f" · {from_iso} to {to_iso}"
            elif from_iso:
                date_note = f" · From {from_iso}"
            elif to_iso:
                date_note = f" · Up to {to_iso}"

            nk1, nk2, nk3, nk4 = st.columns(4)
            nk1.metric("Summary Stories", f"{len(filtered):,}", f"Out of {len(raw_items):,} {region_key} briefs{date_note}")
            nk2.metric("Bullish / Positive Tone", f"{bull_n:,}", "Upgrades, gains, profits")
            nk3.metric("Cautious / Bearish Tone", f"{bear_n:,}", "Drops, risks, headwinds")
            nk4.metric("Neutral / Policy / Macro", f"{neut_n:,}", "Regulatory & macro briefs")

            # Executive Summary Brief (distinct top-theme takeaways)
            topic_counts: Dict[str, int] = {}
            for x in filtered:
                topic_counts[x["topic"]] = topic_counts.get(x["topic"], 0) + 1
            topic_summary = " · ".join(f"{k} ({v})" for k, v in sorted(topic_counts.items(), key=lambda kv: -kv[1]))

            seen_topics = set()
            bullets = []
            for x in filtered:
                if x["topic"] not in seen_topics:
                    seen_topics.add(x["topic"])
                    bullets.append(x)
                if len(bullets) >= 4:
                    break
            for x in filtered:
                if len(bullets) >= 4:
                    break
                if x not in bullets:
                    bullets.append(x)

            st.markdown(f"#### {heading} — Executive Summary Brief")
            if topic_summary:
                st.caption(f"Active Themes: {topic_summary}")
            if not bullets:
                st.info("No news summaries match your current sidebar filters. Click Reset in the left sidebar.")
                return

            brief_html = "".join(
                f"<li style='margin-bottom:4px;'><strong>[{html.escape(b['topic'])}]</strong> {html.escape(b['summary'])} "
                f"<span style='color:#8ea3c2;'>({html.escape(b['source'])})</span></li>"
                for b in bullets
            )
            st.markdown(
                f"<div class='sig-card-box'><ul style='margin:0;padding-left:18px;font-size:13px;line-height:1.5;'>{brief_html}</ul></div>",
                unsafe_allow_html=True,
            )

            col_l, col_r = st.columns(2)
            for idx, it in enumerate(filtered):
                pill_cls = "pill-buy" if it["sentiment"] == "Bullish" else ("pill-sell" if it["sentiment"] == "Cautious" else "pill-hold")
                tickers = _find_tickers(f"{it['title']} {it['summary']}") if region_key == "India" else []
                chips_parts = []
                for sym, pr in tickers:
                    pr_txt = f" ₹{pr:,.0f}" if pr is not None else ""
                    chips_parts.append(
                        "<span style='display:inline-block;margin-right:6px;margin-top:6px;padding:2px 7px;border-radius:6px;background:#1e293b;border:1px solid #334155;font-size:11px;font-weight:700;color:#e2e8f0;'>"
                        + html.escape(sym + pr_txt)
                        + "</span>"
                    )
                chips_block = ("<div>" + "".join(chips_parts) + "</div>") if chips_parts else ""
                src_esc = html.escape(it["source"])
                top_esc = html.escape(it["topic"])
                sen_esc = html.escape(it["sentiment"])
                pub_esc = html.escape(it["pubIst"])
                lnk_esc = html.escape(it["link"])
                tit_esc = html.escape(it["title"])
                sum_esc = html.escape(it["summary"])
                card_html = (
                    f"<div class='sig-card-box'>"
                    f"<div style='display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:6px;'>"
                    f"<div><span class='pill-hold'>{src_esc}</span> "
                    f"<span class='pill-hold' style='background:rgba(59,130,246,0.16);color:#60a5fa;'>{top_esc}</span> "
                    f"<span class='{pill_cls}'>{sen_esc}</span></div>"
                    f"<span style='font-size:11.5px;color:#8ea3c2;'>{pub_esc}</span>"
                    f"</div>"
                    f"<div style='font-size:14px;font-weight:700;margin-bottom:5px;'>"
                    f"<a href='{lnk_esc}' target='_blank' rel='noopener noreferrer' style='color:#f8fafc;text-decoration:none;'>"
                    f"{tit_esc} ↗</a></div>"
                    f"<div style='font-size:12.5px;color:#cbd5e1;line-height:1.45;'>{sum_esc}</div>"
                    f"{chips_block}"
                    f"</div>"
                )
                target_col = col_l if idx % 2 == 0 else col_r
                target_col.markdown(card_html, unsafe_allow_html=True)

        tab_dom, tab_intl = st.tabs([
            f"🇮🇳 Domestic News (India) · {len(dom_all)}",
            f"🌍 International News (Global) · {len(intl_all)}",
        ])
        with tab_dom:
            _render_news_region(dom_all, "🇮🇳 Domestic (India NSE/BSE) Markets", "India")
        with tab_intl:
            _render_news_region(intl_all, "🌍 International & Global Markets", "Global")

    # =========================================================================
    # VIEW: CORPORATE EVENTS (RESULTS, SPLITS, BUYBACKS, DIVIDENDS & ACTIONS)
    # =========================================================================
    elif view == "events":
        ev_l, ev_r = st.columns([4.5, 1.3])
        with st.spinner("Fetching live NSE & BSE corporate filings (results, splits, buybacks, dividends & board meetings)..."):
            ev_bundle = fetch_corporate_events()
        raw_events = ev_bundle.get("events", [])
        ev_l.caption(
            f"Live corporate events across all NSE & BSE companies · Updated: **{ev_bundle.get('updatedAt', '—')}**"
        )
        if ev_r.button("↻ Refresh Events", use_container_width=True, key="btn_refresh_ev_top"):
            fetch_corporate_events.clear()
            st.rerun()

        # Enrich events against companies_master.csv by BSE code or normalized company name
        by_bse_ev: Dict[str, Any] = {}
        by_name_ev: Dict[str, Any] = {}
        for _, cr in df_raw.iterrows():
            bc = str(cr.get("bseCode") or "").strip()
            if bc:
                by_bse_ev.setdefault(bc, cr)
            nk = _norm_ev_co_name(str(cr.get("name") or ""))
            if len(nk) >= 4:
                by_name_ev.setdefault(nk, cr)

        ist_today_iso = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
        ev_q = str(ev_search or "").strip().lower()
        ev_from_iso = ev_date_from.isoformat() if ev_date_from is not None else ""
        ev_to_iso = ev_date_to.isoformat() if ev_date_to is not None else ""
        has_ev_date = (ev_date_preset != "All Available Dates") or bool(ev_from_iso) or bool(ev_to_iso)

        matched_rows: List[Dict[str, Any]] = []
        for ev in raw_events:
            co_row = None
            if ev.get("bseCode") and ev["bseCode"] in by_bse_ev:
                co_row = by_bse_ev[ev["bseCode"]]
            if co_row is None:
                nk = _norm_ev_co_name(ev.get("company", ""))
                if nk in by_name_ev:
                    co_row = by_name_ev[nk]

            sym = str(co_row["primarySymbol"]).strip() if co_row is not None and pd.notna(co_row.get("primarySymbol")) else ""
            sec = str(co_row["sector"]).strip() if co_row is not None and pd.notna(co_row.get("sector")) else "—"
            mcap_v = float(co_row["marketCapCr"]) if co_row is not None and pd.notna(co_row.get("marketCapCr")) else None
            price_v = float(co_row["price"]) if co_row is not None and pd.notna(co_row.get("price")) else None

            if ev_cat != "All Event Categories" and ev["eventType"] != ev_cat:
                continue
            if ev_ex == "NSE India Filings" and ev["exchange"] != "NSE":
                continue
            if ev_ex == "BSE India Filings" and ev["exchange"] != "BSE":
                continue
            if ev_mcap == "Matched Listed Equity Only" and not sym:
                continue
            elif ev_mcap == "Large Cap (> ₹20,000 Cr)" and not (mcap_v is not None and mcap_v > 20000):
                continue
            elif ev_mcap == "Mid Cap (₹5,000 – ₹20,000 Cr)" and not (mcap_v is not None and 5000 <= mcap_v <= 20000):
                continue
            elif ev_mcap == "Small Cap (< ₹5,000 Cr)" and not (mcap_v is not None and mcap_v < 5000):
                continue
            if ev_sec != "All Sectors" and sec != ev_sec:
                continue
            if has_ev_date:
                d_key = ev.get("eventDate") or ev.get("filedDateIst") or ""
                if not d_key:
                    continue
                if ev_date_preset == "Upcoming Ex / Meeting Dates":
                    if not (ev.get("isScheduled") and d_key >= ist_today_iso):
                        continue
                else:
                    if ev_from_iso and d_key < ev_from_iso:
                        continue
                    if ev_to_iso and d_key > ev_to_iso:
                        continue
            if ev_q:
                hay = f"{ev['company']} {sym} {ev['bseCode']} {ev['eventType']} {ev['summary']} {sec}".lower()
                if ev_q not in hay:
                    continue

            matched_rows.append({
                "Symbol": sym or "—",
                "Company": ev["company"],
                "Event Category": ev["eventType"],
                "Exch": ev["exchange"],
                "Feed": ev["source"],
                "Ex / Event Date": ev.get("eventDate") or "—",
                "Filed (IST)": ev.get("filedAt") or "—",
                "Purpose / Details": ev.get("summary") or "",
                "Sector": sec,
                "MCap (Cr)": mcap_v,
                "Price (₹)": price_v,
                "Filing": ev.get("link") or "#",
                "_scheduled": bool(ev.get("isScheduled")),
                "_eventDate": ev.get("eventDate") or "",
            })

        fin_cnt = sum(1 for r in matched_rows if r["Event Category"] == "Financial Release")
        split_cnt = sum(1 for r in matched_rows if r["Event Category"] in ("Stock Split", "Bonus / Rights"))
        buy_div_cnt = sum(1 for r in matched_rows if r["Event Category"] in ("Buyback", "Dividend"))
        upc_cnt = sum(1 for r in matched_rows if r["_scheduled"] and r["_eventDate"] >= ist_today_iso)

        ek1, ek2, ek3, ek4, ek5 = st.columns(5)
        ek1.metric("Matching Events", f"{len(matched_rows):,}", f"Out of {len(raw_events):,} NSE & BSE filings")
        ek2.metric("Financial Releases", f"{fin_cnt:,}", "Results & earnings board meets")
        ek3.metric("Splits / Bonus & Rights", f"{split_cnt:,}", "Sub-divisions, bonus & rights")
        ek4.metric("Buybacks & Dividends", f"{buy_div_cnt:,}", "Buybacks & dividend payouts")
        ek5.metric("Upcoming Ex / Meetings", f"{upc_cnt:,}", "Scheduled from today onwards")

        if matched_rows:
            ev_df = pd.DataFrame(matched_rows).drop(columns=["_scheduled", "_eventDate"])
            et1, et2 = st.columns([4.5, 1.3])
            et1.subheader(f"All Companies Corporate Events ({len(ev_df):,})")
            et2.download_button(
                "⬇ Export Events CSV",
                data=ev_df.to_csv(index=False).encode("utf-8"),
                file_name=f"nse_bse_corporate_events_{len(ev_df)}.csv",
                mime="text/csv",
                use_container_width=True,
            )
            st.dataframe(
                ev_df,
                use_container_width=True,
                height=560,
                hide_index=True,
                column_config={
                    "MCap (Cr)": st.column_config.NumberColumn("MCap (Cr)", format="₹%.1f"),
                    "Price (₹)": st.column_config.NumberColumn("Price (₹)", format="₹%.2f"),
                    "Filing": st.column_config.LinkColumn("Filing", display_text="PDF ↗"),
                },
            )
        else:
            st.info("No NSE/BSE corporate events match your current sidebar filters. Click Reset in the left sidebar.")

    # =========================================================================
    # VIEW 3: COMPANY DEEP DIVE
    # =========================================================================
    elif view == "deepdive":
        co = det_df.iloc[sel_idx]
        dd_h1, dd_h2 = st.columns([5, 1.5])
        dd_h1.subheader(f"{_txt(co['name'])} ({_txt(co['primarySymbol'])})")
        dd_h2.button(
            "🔔 + Set Alert",
            use_container_width=True,
            on_click=_jump_to_alert_cb,
            args=(co["primarySymbol"], co["price"]),
        )
        st.caption(f"ISIN: {_txt(co['isin'])} · NSE: {_txt(co['nseSymbol'])} · BSE Code: {_txt(co['bseCode'])} · {_txt(co['sector'])} / {_txt(co['industry'])}")

        if pd.notna(co.get("signalScore")):
            w = STYLE_WEIGHTS["balanced"]
            p1, p2, p3, p4, p5, p6 = st.columns(6)
            p1.metric("Signal", f"{co['signalLabel']}", f"Score {int(co['signalScore'])}/100")
            p2.metric("Efficiency", f"{int(co['pillarEff'])}/{w['eff']}")
            p3.metric("Growth", f"{int(co['pillarGrowth'])}/{w['growth']}")
            p4.metric("Margins & Cash", f"{int(co['pillarMargin'])}/{w['margin']}")
            p5.metric("Balance & Pledge", f"{int(co['pillarBalance'])}/{w['balance']}")
            p6.metric("Valuation", f"{int(co['pillarVal'])}/{w['val']}")
            if co["drivers"]:
                st.caption(f"Drivers: {co['drivers']}")

        m1, m2, m3, m4, m5, m6 = st.columns(6)
        m1.metric("Price", _fnum(co["price"], prefix="₹"), f"{co['changePct']:+.2f}%" if pd.notna(co["changePct"]) else None)
        m2.metric("Market Cap", fmt_cr(co["marketCapCr"]))
        m3.metric("EPS (TTM)", _fnum(co["eps"], prefix="₹"))
        m4.metric("Rev Growth 1Y", _fnum(co["revenueGrowth1Y"], "%"))
        m5.metric("Profit Growth 1Y", _fnum(co["netProfitGrowth1Y"], "%"))
        m6.metric("ROE / ROCE", f"{_fnum(co['roe'], '%', dec=1)} / {_fnum(co['roce'], '%', dec=1)}")

        m7, m8, m9, m10, m11, m12 = st.columns(6)
        m7.metric("Debt / Equity", _fnum(co["debtToEquity"]))
        m8.metric("OPM (EBITDA %)", _fnum(co["opmEbitdaPct"], "%"))
        m9.metric("P/E / P/B", f"{_fnum(co['peRatio'], dec=1)} / {_fnum(co['pbRatio'], dec=1)}")
        m10.metric("Free Cash Flow", fmt_cr(co["freeCashFlowCr"]))
        m11.metric("Promoter Holding", _fnum(co["promoterHoldingPct"], "%"))
        m12.metric("Promoter Pledged", _fnum(co["promoterPledgedOfHoldingPct"], "%"))
        m13, m14, m15, m16 = st.columns(4)
        m13.metric("FII Holding", _fnum(co["fiiHoldingPct"], "%"), f"{float(co['fiiChange3MPct']):+.2f}% (3M)" if pd.notna(co.get("fiiChange3MPct")) else None)
        m14.metric("DII Holding", _fnum(co["diiHoldingPct"], "%"), f"{float(co['diiChange3MPct']):+.2f}% (3M)" if pd.notna(co.get("diiChange3MPct")) else None)
        m15.metric("Mutual Fund %", _fnum(co.get("mfHoldingPct"), "%"), f"{float(co['mfChange3MPct']):+.2f}% (3M)" if pd.notna(co.get("mfChange3MPct")) else None)
        m16.metric("FII + DII 3M Δ", f"{float(co['instChange3MPct']):+.2f}%" if pd.notna(co.get("instChange3MPct")) else "—")

        sym_for_fetch = str(co["nseSymbol"] if pd.notna(co["nseSymbol"]) and str(co["nseSymbol"]).strip() else (co["bseSymbol"] if pd.notna(co["bseSymbol"]) else co["primarySymbol"]))
        bse_for_fetch = str(co["bseCode"]) if pd.notna(co["bseCode"]) else ""

        with st.spinner("Fetching live Screener.in financials, Tickertape holdings & Yahoo Finance 1Y chart..."):
            detail = cached_company_detail(sym_for_fetch, bse_for_fetch)

        dc1, dc2 = st.columns(2)
        with dc1:
            st.markdown(f"**1-Year Price Trajectory** ({detail.get('priceSymbol') or 'Yahoo Finance'})")
            ph = detail.get("priceHistory")
            if isinstance(ph, pd.DataFrame) and not ph.empty:
                fig_p = px.area(ph, x="Date", y="Close", template="plotly_dark", height=280)
                fig_p.update_layout(margin=dict(l=10, r=10, t=10, b=10), paper_bgcolor="#121a29", plot_bgcolor="#121a29")
                st.plotly_chart(fig_p, use_container_width=True)
            else:
                st.info("1-year price history unavailable for this ticker.")

        with dc2:
            st.markdown("**Shareholding & Promoter Pledging History (Tickertape)**")
            hd = detail.get("holdings")
            if isinstance(hd, pd.DataFrame) and not hd.empty:
                st.dataframe(hd, use_container_width=True, height=280, hide_index=True)
            else:
                st.info("Multi-quarter shareholding trend unavailable.")

        if detail.get("growthBoxes"):
            st.markdown(f"**Multi-Year Compounded Growth** (Source: {detail.get('screenerUrl')})")
            gcols = st.columns(len(detail["growthBoxes"]))
            for idx, (title, items) in enumerate(detail["growthBoxes"].items()):
                with gcols[idx]:
                    st.markdown(f"**{title}**")
                    for it in items:
                        st.write(f"{it['period']}: **{it['value']}**")

        st_pl, st_q, st_cf = st.tabs(["Annual P&L", "Quarterly Results", "Cash Flows"])
        with st_pl:
            if isinstance(detail.get("profitLoss"), pd.DataFrame):
                st.dataframe(detail["profitLoss"], use_container_width=True, hide_index=True)
            else:
                st.info("Annual P&L unavailable.")
        with st_q:
            if isinstance(detail.get("quarters"), pd.DataFrame):
                st.dataframe(detail["quarters"], use_container_width=True, hide_index=True)
            else:
                st.info("Quarterly Results unavailable.")
        with st_cf:
            if isinstance(detail.get("cashFlows"), pd.DataFrame):
                st.dataframe(detail["cashFlows"], use_container_width=True, hide_index=True)
            else:
                st.info("Cash Flows unavailable.")

        if detail.get("description"):
            st.markdown("**Business Summary**")
            st.write(detail["description"])

    # =========================================================================
    # VIEW 4: PRICE & FUNDAMENTAL WATCHLIST ALERTS
    # =========================================================================
    else:
        st.caption(
            "Monitor target buy/exit prices, 1D moves, ROCE/ROE quality floors, P/E valuation limits, FII accumulation, promoter pledge spikes, and 5-pillar signal flips across NSE & BSE stocks."
        )
        price_cnt = sum(1 for _, ev in alert_evals if ev["meta"]["kind"] == "price")
        fund_cnt = len(alert_evals) - price_cnt
        watching_cnt = sum(1 for a, ev in alert_evals if a.get("enabled", True) is not False and not ev["triggered"])

        ak1, ak2, ak3, ak4 = st.columns(4)
        ak1.metric("Total Watchlist Rules", f"{len(alerts):,}")
        ak2.metric("Triggered Now", f"{trig_cnt:,}")
        ak3.metric("Watching / Pending", f"{watching_cnt:,}")
        ak4.metric("Price vs Fundamental", f"{price_cnt} / {fund_cnt}")

        hits = [(a, ev) for a, ev in alert_evals if a.get("enabled", True) is not False and ev["triggered"]]
        st.subheader("🔔 Currently Triggered Alerts")
        if not hits:
            st.info("No alert rules currently triggered. Use the left sidebar to add rules or click '★ Add 3 Quick Examples'.")
        else:
            for a, ev in hits:
                r = ev["row"]
                name_txt = _txt(r["name"]) if r is not None else ""
                extra = f"Price {_fnum(r['price'], prefix='₹')} · ROCE {_fnum(r['roce'], '%', dec=1)} · FII {_fnum(r['fiiHoldingPct'], '%', dec=1)}" if r is not None else ""
                st.markdown(
                    f"""<div class="sig-card-box" style="border-left:3px solid #f59e0b;">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong>{_txt(a.get('symbol'))} — {name_txt}</strong>
                      <span class="pill-sell" style="background:rgba(245,158,11,0.2);color:#fbbf24;">TRIGGERED</span>
                    </div>
                    <div style="font-size:13px;margin-top:4px;"><strong>{ev['target_text']}</strong> · Live: <strong>{ev['cur_text']}</strong></div>
                    <div style="font-size:12px;color:#94a3b8;margin-top:2px;">{extra}{' · ' + _txt(a.get('note')) if a.get('note') else ''}</div>
                    </div>""",
                    unsafe_allow_html=True,
                )

        filtered_evals = [
            (a, ev) for a, ev in alert_evals
            if (
                a_filter == "All Rules"
                or (a_filter == "Triggered Only" and a.get("enabled", True) is not False and ev["triggered"])
                or (a_filter == "Watching Only" and a.get("enabled", True) is not False and not ev["triggered"])
            )
        ]

        st.subheader(f"Watchlist Alert Rules ({len(filtered_evals)})")
        if filtered_evals:
            table_rows = []
            for a, ev in filtered_evals:
                r = ev["row"]
                status = "PAUSED" if a.get("enabled", True) is False else ("TRIGGERED" if ev["triggered"] else "WATCHING")
                table_rows.append({
                    "Symbol": a.get("symbol"),
                    "Company": _txt(r["name"]) if r is not None else "Missing",
                    "Rule & Target": ev["target_text"],
                    "Current Value": ev["cur_text"],
                    "Distance": ev["dist_text"],
                    "Live Price (₹)": float(r["price"]) if r is not None and pd.notna(r["price"]) else None,
                    "1D %": float(r["changePct"]) if r is not None and pd.notna(r["changePct"]) else None,
                    "FII %": float(r["fiiHoldingPct"]) if r is not None and pd.notna(r["fiiHoldingPct"]) else None,
                    "ROCE %": float(r["roce"]) if r is not None and pd.notna(r["roce"]) else None,
                    "Signal": _txt(r["signalLabel"]) if r is not None else "—",
                    "Status": status,
                    "Note": a.get("note") or "—",
                })
            st.dataframe(
                pd.DataFrame(table_rows),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Live Price (₹)": st.column_config.NumberColumn("Live Price (₹)", format="₹%.2f"),
                    "1D %": st.column_config.NumberColumn("1D %", format="%.2f%%"),
                    "FII %": st.column_config.NumberColumn("FII %", format="%.2f%%"),
                    "ROCE %": st.column_config.NumberColumn("ROCE %", format="%.2f%%"),
                },
            )
            rm_opts = [f"{a.get('symbol')} — {ev['target_text']} ({a.get('id')})" for a, ev in filtered_evals]
            c_del1, c_del2, c_del3 = st.columns([3.5, 1.3, 1.2])
            sel_rm = c_del1.selectbox("Manage Alert Rule", rm_opts, label_visibility="collapsed")
            sel_id = sel_rm.rsplit("(", 1)[-1].rstrip(")")
            if c_del2.button("⏯ Pause / Resume", use_container_width=True):
                updated_list = []
                for a in alerts:
                    if a.get("id") == sel_id:
                        a = dict(a)
                        a["enabled"] = (a.get("enabled", True) is False)
                    updated_list.append(a)
                _save_alerts_state(updated_list)
                st.rerun()
            if c_del3.button("✕ Delete Selected", use_container_width=True):
                _save_alerts_state([a for a in alerts if a.get("id") != sel_id])
                st.rerun()


if __name__ == "__main__":
    main()
