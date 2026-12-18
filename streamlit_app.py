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


LEARN_FOCUS_LABELS = {
    "ALL": "All Modules (Concepts + Formulas)",
    "FORMULA": "Formulas & Ratio Benchmarks",
    "INDIA": "NSE / BSE Market Structure",
    "REDFLAG": "Red Flags & Forensics",
    "CHECKLIST": "Valuation & Buy/Sell Playbooks",
}

LEARN_TRACK_META = {
    "history": {
        "label": "History & Indices",
        "short": "Origin of stock markets (1602/1875) & Index calculation",
        "bannerTitle": "Track 0A: History of Share Markets & How Benchmark Indices Work",
        "bannerDesc": "Trace equity markets from 1602 Amsterdam & 1875 Bombay (banyan tree Dalal Street) through SEBI/NSE electronic trading & T+1 settlement, plus Sensex/Nifty 50 free-float calculation.",
    },
    "glossary": {
        "label": "Basic Terminology",
        "short": "20 essential stock market terms with definitions & examples",
        "bannerTitle": "Track 0B: Essential Stock Market Terminology (Definitions & Examples)",
        "bannerDesc": "Clear plain-English definitions and real ₹ NSE/BSE examples covering Shares, IPOs, Demat, Bull/Bear, Order types, Face Value, Dividends, Ex-Date, Splits, Buybacks, P/E, ROE, and SEBI.",
    },
    "beginner": {
        "label": "1. Beginner",
        "short": "Financial statements, compounding & Indian taxes",
        "bannerTitle": "Track 1: Beginner — Indian Stock Market Structure, Financial Statements & Everyday Examples",
        "bannerDesc": "Build rock-solid fundamentals: NSE/BSE mechanics, Market Cap classification, P&L vs Balance Sheet vs Cash Flow, EPS, Compounding, Annual Reports & Real-Life Analogies.",
    },
    "intermediate": {
        "label": "2. Intermediate",
        "short": "Profitability, solvency, working capital & valuation multiples",
        "bannerTitle": "Track 2: Intermediate — Core Fundamental Ratios & Valuation Multiples",
        "bannerDesc": "Separate elite businesses from debt traps using ROE vs ROCE, OPM, Cash Conversion Cycle, P/E, P/B, PEG, Dividend Retention & Sector Cycles.",
    },
    "advanced": {
        "label": "3. Advanced",
        "short": "Cash forensics, moats, FII/DII, RPTs & turnarounds",
        "bannerTitle": "Track 3: Advanced — Forensics, Free Cash Flow, Economic Moats & Governance",
        "bannerDesc": "Go deeper into CFO/EBITDA quality, Related Party Transactions, Promoter Pledge/Unpledge, FII/DII accumulation, Splits, Demergers & Capex Turnarounds.",
    },
    "pro": {
        "label": "4. Pro",
        "short": "DCF intrinsic value, sector models & entry/exit gates",
        "bannerTitle": "Track 4: Pro — Intrinsic DCF Modeling, Sector Frameworks & Pre-Buy Checklists",
        "bannerDesc": "Master multi-stage DCF valuation, sector-specific valuation playbooks (Banks vs IT vs Capex), 5-pillar scoring weights, and disciplined sell rules.",
    },
}

LEARN_CURRICULUM: List[Dict[str, Any]] = [
    # SECTION 0A: SHARE MARKET HISTORY & INDICES
    {
        "id": "hist-1", "level": "history", "focus": "INDIA", "tag": "Global & India History (1602–1875)",
        "title": "0.1 Birth of Share Markets: Amsterdam 1602 to Bombay Banyan Tree (1875)",
        "concept": "Modern equity markets began in 1602 when the Dutch East India Company (VOC) issued public shares on the Amsterdam Stock Exchange to fund ocean voyages. In India, cotton & company brokers began trading shares under a banyan tree at Horniman Circle (Dalal Street, Mumbai) in the 1850s.",
        "formula": "Timeline: 1602 (Amsterdam VOC) → 1792 (NYSE Buttonwood) → 1855 (Bombay Banyan Tree) → 9 July 1875 (BSE founded as Native Share & Stock Brokers' Association).",
        "example": "BSE (Bombay Stock Exchange) is Asia's oldest stock exchange. Its flagship BSE Sensex (30 bluechip companies, base year 1978–79 = 100) was introduced in 1986 and crossed 80,000+ within 45 years—over 800x wealth compounding before dividends.",
        "watchout": "Before 1992, Indian trading ran via loud physical 'open-outcry' rings with paper share certificates prone to delays, theft, and fake signatures.",
        "practiceLabel": "Explore 5,200+ BSE Stocks", "practiceView": "screener", "practicePreset": "All Companies",
    },
    {
        "id": "hist-2", "level": "history", "focus": "INDIA", "tag": "Modern Reforms (1992–1996)",
        "title": "0.2 1991 Liberalization, SEBI Powers (1992), NSE & Demat Revolution",
        "concept": "India's 1991 economic opening triggered rapid capital market growth alongside the 1992 Harshad Mehta securities scam. To protect retail investors and eliminate floor manipulation, Parliament empowered SEBI (1992) and established NSE (1994).",
        "formula": "Key Reforms: SEBI Act (1992 Regulator) → NSE Electronic Screen Trading (1994) → NSDL Dematerialization (1996) → NIFTY 50 Index (Base Nov 1995 = 1,000).",
        "example": "Electronic matching made price discovery instant and anonymous across every Indian city, while Demat converted risky paper share certificates into safe digital balances held with NSDL/CDSL.",
        "watchout": "Even with strict SEBI rules today, always inspect Promoter Pledging and corporate disclosures rather than relying on unverified social tips.",
        "practiceLabel": "Check NSE Quality Leaders", "practiceView": "screener", "practicePreset": "Quality Compounders",
    },
    {
        "id": "hist-3", "level": "history", "focus": "INDIA", "tag": "Modern Digital Era (2000–2026)",
        "title": "0.3 Market Cycles (2000, 2008, 2020), Mutual Fund SIPs & T+1 Settlement",
        "concept": "Every decade tests equity discipline: the 2000 Dot-Com bubble, 2008 Global Financial Crisis (~60% crash), and March 2020 COVID shock (~38% drop). Yet long-term Indian GDP and corporate profits lifted Sensex & Nifty to new highs after every downturn.",
        "formula": "Modern Milestones: T+2 → T+1 Settlement (2023, fastest major market globally) · UPI ASBA IPOs · 15+ Cr Demat Accounts · Record Domestic SIP flows.",
        "example": "During 2020–2025, steady monthly domestic SIPs (DIIs) frequently absorbed heavy foreign (FII) selling, stabilizing market breadth.",
        "watchout": "Panicking and selling quality shares at market bottoms turns temporary unrealized volatility into permanent capital loss.",
        "practiceLabel": "Track Live FII vs DII Flows", "practiceView": "fii", "practicePreset": None,
    },
    {
        "id": "hist-4", "level": "history", "focus": "FORMULA", "tag": "Index Mechanics",
        "title": "0.4 What Is a Stock Market Index & How Is It Calculated?",
        "concept": "A stock market index is a statistical thermometer measuring the combined price movement of a curated basket of leading companies so investors can gauge overall market direction at a glance.",
        "formula": "Index Level = (Current Sum of Free-Float MCap of Constituents / Base Period Free-Float MCap) × Base Value (e.g., Nifty Base = 1,000; Sensex Base = 100).",
        "example": "India uses Free-Float Market Cap Weighting: if TCS has ₹10L Cr total MCap with 72% locked by promoters, only its ~28% publicly tradable shares (₹2.8L Cr) count toward its Nifty 50 weight!",
        "watchout": "Heavyweight stocks (HDFC Bank, Reliance, ICICI Bank, Infosys, TCS) strongly move Nifty/Sensex points even when smaller stocks diverge.",
        "practiceLabel": "Sort Largest MCap Heavyweights", "practiceView": "screener", "practicePreset": "All Companies",
    },
    {
        "id": "hist-5", "level": "history", "focus": "INDIA", "tag": "Indian & Global Indices",
        "title": "0.5 Benchmark Indices Guide: Sensex, Nifty 50, Sectoral & Global Peers",
        "concept": "Different indices track distinct slices of the economy—large bluechips, mid-growth firms, banking, IT, volatility, or international US/European economies.",
        "formula": "Core India: Sensex (30) · Nifty 50 (50) · Nifty Next 50 · Midcap 150 · Smallcap 250 · Bank Nifty · India VIX | Global: S&P 500 · Nasdaq 100 · Dow Jones · FTSE 100.",
        "example": "India VIX measures expected 30-day market volatility (Fear Gauge): VIX < 13 indicates calm complacency; VIX > 22 indicates heightened fear or event uncertainty.",
        "watchout": "Midcap & Smallcap indices typically fall 1.5x–2x deeper than Nifty 50 during corrections—align allocation to your holding horizon.",
        "practiceLabel": "Compare Domestic & Global News", "practiceView": "news", "practicePreset": None,
    },
    {
        "id": "hist-6", "level": "history", "focus": "CHECKLIST", "tag": "Index Rebalancing & ETFs",
        "title": "0.6 Semi-Annual Index Rebalancing, ETFs & Hurdle Benchmark",
        "concept": "Indices stay self-cleansing: every March and September, NSE/BSE remove declining firms and induct fast-growing high-MCap leaders. Index Funds & ETFs (e.g., NiftyBees) replicate this automatically.",
        "formula": "Active Alpha = Your Portfolio CAGR − Nifty 50 TRI CAGR (Total Return Index including reinvested dividends).",
        "example": "Over 20+ years, Nifty 50 TRI has delivered ~12%–14% CAGR. Active stock picking only adds value if your fundamentally researched companies outperform the index after taxes and effort.",
        "watchout": "When judging returns, always compare against Nifty 50 TRI (Total Return), not just price-only returns.",
        "practiceLabel": "Run 5-Pillar Buy/Sell Signals", "practiceView": "signals", "practicePreset": None,
    },
    # SECTION 0B: BASIC TERMINOLOGY (20 ESSENTIAL TERMS)
    {
        "id": "term-1", "level": "glossary", "focus": "INDIA", "tag": "Ownership Basics",
        "title": "Term 01: Share / Equity",
        "concept": "Definition: A unit representing fractional legal ownership in a corporation, granting rights to residual profits (dividends), capital appreciation, and AGM voting.",
        "formula": "Your Ownership % = (Shares You Hold / Total Diluted Company Shares) × 100.",
        "example": "Example: Buying 100 shares of ITC at ₹480 (₹48,000 invested) makes you a co-owner eligible for dividends and AGM votes proportional to your shares.",
        "watchout": "Shareholders rank last in liquidation behind bondholders and banks—always verify balance sheet safety.",
        "practiceLabel": "Inspect Top Equity Stocks", "practiceView": "screener", "practicePreset": "All Companies",
    },
    {
        "id": "term-2", "level": "glossary", "focus": "INDIA", "tag": "Primary Market",
        "title": "Term 02: IPO (Initial Public Offering) & FPO",
        "concept": "Definition: An IPO is the first sale of a private company's shares to public investors to list on NSE/BSE and raise capital. An FPO (Follow-on Public Offer) issues fresh shares after already being listed.",
        "formula": "Issue Size = Fresh Issue (cash goes into company growth/debt repayment) + Offer For Sale / OFS (cash goes to exiting promoters/PE funds).",
        "example": "Example: In a ₹1,000 Cr IPO with ₹700 Cr OFS and ₹300 Cr Fresh Issue, only ₹300 Cr funds future business expansion while ₹700 Cr pays early investors.",
        "watchout": "Never bid blindly for 'grey market listing gain'—check P/E valuation and profit quality against listed peers first.",
        "practiceLabel": "Track IPO Listings in News", "practiceView": "news", "practicePreset": None,
    },
    {
        "id": "term-3", "level": "glossary", "focus": "FORMULA", "tag": "Company Size",
        "title": "Term 03: Market Capitalization (MCap)",
        "concept": "Definition: Total market value of a listed company's equity at the current share price—used to classify Large, Mid, Small, and Micro caps regardless of stock price per share.",
        "formula": "Market Cap = Live Share Price × Total Shares Outstanding.",
        "example": "Example: A ₹200 stock with 500 Cr shares (₹1,00,000 Cr MCap) is a giant Large Cap, whereas a ₹4,000 stock with 50 Lakh shares (₹2,000 Cr MCap) is a Small Cap!",
        "watchout": "Never confuse a 'low share price' (₹25) with a 'cheap company'—always check MCap and P/E.",
        "practiceLabel": "Filter by MCap Tier", "practiceView": "screener", "practicePreset": "All Companies",
    },
    {
        "id": "term-4", "level": "glossary", "focus": "INDIA", "tag": "Infrastructure",
        "title": "Term 04: Demat Account, Trading Account & Depositories (NSDL/CDSL)",
        "concept": "Definition: A Demat (Dematerialized) account securely stores your shares in electronic form at NSDL or CDSL; a Trading account executes buy/sell orders through your broker.",
        "formula": "3-in-1 Equity Flow: Bank Account (Money) ⇄ Broker Trading Account (Orders) ⇄ NSDL/CDSL Demat (Shares).",
        "example": "Example: When you buy 10 shares of TCS today on NSE, shares arrive safely in your NSDL/CDSL Demat account on the next business day (T+1 settlement).",
        "watchout": "Verify holding statements directly via CDSL Easi / NSDL CAS and ensure shares are not wrongly pledged.",
        "practiceLabel": "Inspect Exchange Coverage", "practiceView": "screener", "practicePreset": "All Companies",
    },
    {
        "id": "term-5", "level": "glossary", "focus": "INDIA", "tag": "Market Cycles",
        "title": "Term 05: Bull Market vs Bear Market & Correction",
        "concept": "Definition: A Bull Market is a sustained ≥20% advance powered by rising earnings and confidence. A Correction is a 10%–19% pullback; a Bear Market is a ≥20% decline from recent peaks.",
        "formula": "Drawdown % = (Current Level − Peak Level) / Peak Level × 100.",
        "example": "Example: Nifty's fall from ~12,400 to ~7,511 (-39%) in March 2020 was a sharp Bear phase, followed by a multi-year Bull market surpassing 24,000+.",
        "watchout": "In euphoric Bull markets, poor-quality cyclical stocks surge too—stay anchored to ROCE and FCF.",
        "practiceLabel": "Screen Quality Compounders", "practiceView": "screener", "practicePreset": "Quality Compounders",
    },
    {
        "id": "term-6", "level": "glossary", "focus": "FORMULA", "tag": "Order Book & Liquidity",
        "title": "Term 06: Bid Price, Ask Price & Bid-Ask Spread",
        "concept": "Definition: Bid is the highest price buyers currently offer; Ask (Offer) is the lowest price sellers demand. The gap between them is the Spread, measuring trading liquidity.",
        "formula": "Spread % = (Best Ask − Best Bid) / Mid Price × 100 (Tight < 0.1% is liquid).",
        "example": "Example: On Reliance, Bid ₹1,350.00 / Ask ₹1,350.10 gives a tiny ₹0.10 spread. On a thinly traded micro-cap, Bid ₹98 / Ask ₹104 costs you 6% immediately if using a Market Order!",
        "watchout": "Always check Volume & Spread before buying Small/Micro-caps; use Limit Orders to prevent slippage.",
        "practiceLabel": "Explore Liquid Stocks (>₹500 Cr)", "practiceView": "signals", "practicePreset": None,
    },
    {
        "id": "term-7", "level": "glossary", "focus": "CHECKLIST", "tag": "Order Execution",
        "title": "Term 07: Market Order, Limit Order & Stop-Loss (SL)",
        "concept": "Definition: A Market Order buys/sells immediately at best available price. A Limit Order executes ONLY at your exact chosen price or better. A Stop-Loss triggers an exit if price falls to a downside threshold.",
        "formula": "Buy Limit ≤ Target Price | Sell Stop-Loss triggers if Live Price ≤ SL Trigger.",
        "example": "Example: Stock trades at ₹510, you set a Buy Limit at ₹495 to enter on a dip, and set an Alert or Stop-Loss review if thesis metrics break.",
        "watchout": "Never place Market Orders right at 09:15 AM opening minutes on illiquid stocks—wide opening spreads can fill at shocking prices.",
        "practiceLabel": "Set Price Watchlist Alerts", "practiceView": "alerts", "practicePreset": None,
    },
    {
        "id": "term-8", "level": "glossary", "focus": "INDIA", "tag": "Price Context",
        "title": "Term 08: 52-Week High, 52-Week Low & Volume",
        "concept": "Definition: The highest and lowest share prices traded over the past 1 year (52 weeks), paired with Volume (total shares traded in a day/period confirming conviction).",
        "formula": "Delivery % = (Shares Moved to Demat / Total Traded Shares) × 100.",
        "example": "Example: When a strong fundamental stock hits a 52W High on 3x average volume after great Q3 results, institutional accumulation is often underway.",
        "watchout": "Buying a stock just because it is 'near 52W Low' without checking falling profits or rising debt can trap you in a sinking ship.",
        "practiceLabel": "Browse Screener Watchlist", "practiceView": "screener", "practicePreset": "All Companies",
    },
    {
        "id": "term-9", "level": "glossary", "focus": "REDFLAG", "tag": "Risk Guardrails",
        "title": "Term 09: Upper Circuit, Lower Circuit & ASM / GSM Lists",
        "concept": "Definition: Exchanges enforce daily price bands (2%, 5%, 10%, or 20%) on non-F&O shares to curb panic or artificial spikes. SEBI/Exchanges place suspicious stocks under ASM/GSM surveillance.",
        "formula": "Circuit Hit: Buyers only / zero sellers (Upper Circuit) OR Sellers only / zero buyers (Lower Circuit).",
        "example": "Example: If a ₹100 stock has a 5% band, trading locks at ₹105 (Upper) or ₹95 (Lower)—during Lower Circuits, you cannot exit even if you place a sell order!",
        "watchout": "Avoid chasing penny stocks locked in consecutive 5% Upper Circuits—operators often trap retail buyers when circuits reverse to Lower Circuits.",
        "practiceLabel": "Check Pledge Risk Signals", "practiceView": "pledge", "practicePreset": None,
    },
    {
        "id": "term-10", "level": "glossary", "focus": "FORMULA", "tag": "Share Structure",
        "title": "Term 10: Face Value (Par Value) vs Market Price",
        "concept": "Definition: Face Value is the nominal accounting value per share printed in a company's Memorandum (typically ₹10, ₹5, ₹2, or ₹1 in India). Market Price is what buyers pay today.",
        "formula": "Paid-up Equity Capital = Total Shares × Face Value | Dividend % (e.g. 200%) is declared on Face Value!",
        "example": "Example: If a stock has Face Value ₹2 and Live Price ₹1,000, a '200% dividend' means 200% × ₹2 = ₹4 per share (0.4% yield)—NOT ₹2,000!",
        "watchout": "Beginners often mistake '500% dividend' for 5x return—always compute Dividend Yield = DPS / Live Market Price.",
        "practiceLabel": "Track Dividend Declarations", "practiceView": "events", "practicePreset": None,
    },
    {
        "id": "term-11", "level": "glossary", "focus": "FORMULA", "tag": "Shareholder Payouts",
        "title": "Term 11: Dividend & Dividend Yield (%)",
        "concept": "Definition: A Dividend is cash profit distributed directly to shareholders (Interim = mid-year; Final = post-AGM). Dividend Yield measures annual cash income per ₹100 invested.",
        "formula": "Dividend Yield (%) = (Annual Dividend Per Share / Current Share Price) × 100.",
        "example": "Example: Coal India paying ₹25/share annual dividend at a ₹400 share price gives a 6.25% Dividend Yield—competitive with bank FD post-tax returns plus growth potential.",
        "watchout": "Ultra-high yields (>10%) can drop next year if driven by a one-off special dividend or falling cyclical commodity prices.",
        "practiceLabel": "View Upcoming Dividend Actions", "practiceView": "events", "practicePreset": None,
    },
    {
        "id": "term-12", "level": "glossary", "focus": "INDIA", "tag": "Corporate Action Dates",
        "title": "Term 12: Ex-Date, Record Date & Book Closure",
        "concept": "Definition: Record Date is when the company checks shareholder lists for Dividends/Splits/Bonus. Under India's T+1 cycle, Ex-Date is typically the same day or 1 day prior—shares bought ON or AFTER Ex-Date do NOT receive the benefit.",
        "formula": "Eligibility Rule: Buy BEFORE the Ex-Date (on or before T−1) so shares settle into your Demat by Record Date.",
        "example": "Example: If GAIL sets Ex-Date = 22-Dec-2026 for a ₹5 Interim Dividend, buying on 21-Dec qualifies; buying on 22-Dec trades 'Ex-Dividend' (price adjusts down by ~₹5).",
        "watchout": "Use the 📅 Events tab to spot upcoming Ex-Dates well in advance.",
        "practiceLabel": "Check Upcoming Ex-Dates", "practiceView": "events", "practicePreset": None,
    },
    {
        "id": "term-13", "level": "glossary", "focus": "FORMULA", "tag": "Corporate Actions",
        "title": "Term 13: Stock Split vs Bonus Shares",
        "concept": "Definition: A Stock Split cuts Face Value to multiply shares (making price affordable). A Bonus Issue distributes free extra shares from accumulated Reserves without changing Face Value.",
        "formula": "1:5 Split (FV ₹10 → ₹2): 1 share @ ₹2,500 → 5 shares @ ₹500 | 1:1 Bonus: 1 share @ ₹1,000 → 2 shares @ ₹500 (Total value unchanged).",
        "example": "Example: Cutting a ₹20,000 share via a 1:5 Stock Split brings price near ₹4,000, improving retail participation and bid-ask liquidity.",
        "watchout": "Neither Split nor Bonus prints free cash—long-term gains still depend entirely on growing EPS & ROCE.",
        "practiceLabel": "See Live Splits & Bonus Filings", "practiceView": "events", "practicePreset": None,
    },
    {
        "id": "term-14", "level": "glossary", "focus": "FORMULA", "tag": "Capital Return",
        "title": "Term 14: Share Buyback & Rights Issue",
        "concept": "Definition: In a Buyback, the company spends surplus cash to repurchase and cancel its own shares (boosting EPS for remaining holders). In a Rights Issue, existing owners are offered fresh shares at a discount to raise capital.",
        "formula": "Buyback Impact: Lower Share Count → Higher EPS = PAT / Fewer Shares | Rights Ratio e.g. 1:5 @ Discounted Price.",
        "example": "Example: When TCS or Infosys launches a Tender Buyback at a premium, it efficiently returns excess cash and lifts ROE.",
        "watchout": "Repeated Rights Issues by a loss-making debt-heavy firm often signal cash starvation—be extra cautious.",
        "practiceLabel": "Track Buybacks & Rights Tab", "practiceView": "events", "practicePreset": None,
    },
    {
        "id": "term-15", "level": "glossary", "focus": "INDIA", "tag": "Shareholding Pattern",
        "title": "Term 15: Promoter, FII & DII Shareholding",
        "concept": "Definition: Promoters are founding families/parent entities running control; FIIs (Foreign Institutional Investors) are overseas global funds; DIIs (Domestic Institutional Investors) are Indian Mutual Funds, LIC, and Banks.",
        "formula": "Total Equity (100%) = Promoter % + FII % + DII % + Public/Retail %.",
        "example": "Example: If Promoter holds 52%, FII 22% (up +1.8% in 3M), DII 16% (up +1.2% in 3M), and Public 10%, strong institutional ownership is absorbing floating supply.",
        "watchout": "Monitor quarterly FII/DII shifts in the 🏦 FII / DII tab—sudden promoter selling + rising retail % is often a distribution warning.",
        "practiceLabel": "Inspect 3M/6M FII & DII Shifts", "practiceView": "fii", "practicePreset": None,
    },
    {
        "id": "term-16", "level": "glossary", "focus": "REDFLAG", "tag": "Governance Risk",
        "title": "Term 16: Promoter Pledging & Unpledging",
        "concept": "Definition: Promoters sometimes mortgage ('pledge') their personal company shares with banks/NBFCs to raise loans. Unpledging ('revocation') releases those mortgaged shares once loans are repaid.",
        "formula": "Pledged of Promoter % = (Pledged Shares / Total Promoter Shares) × 100.",
        "example": "Example: If a promoter holds 60% equity and pledges half of it (50% of Promoter stake = 30% of company), a 35% stock crash can force lenders to dump pledged shares automatically.",
        "watchout": "Check 🔒 Pledge & 🔓 Unpledge tabs: prefer 0%–5% pledge companies or monitor rapid unpledging turnarounds.",
        "practiceLabel": "Inspect High Pledge Risks", "practiceView": "pledge", "practicePreset": None,
    },
    {
        "id": "term-17", "level": "glossary", "focus": "FORMULA", "tag": "Valuation Metrics",
        "title": "Term 17: EPS & P/E Ratio (Price-to-Earnings)",
        "concept": "Definition: EPS (Earnings Per Share) is profit earned for each share over the trailing 12 months (TTM). P/E Ratio divides live Share Price by EPS to show how expensive the earnings stream is.",
        "formula": "P/E = Share Price / EPS (TTM) | Earnings Yield = 1 / P/E = EPS / Price × 100.",
        "example": "Example: Stock Price ₹1,200 with EPS ₹60 trades at 20x P/E (5.0% earnings yield). If EPS grows to ₹90 while P/E stays 20x, price compounds cleanly to ₹1,800.",
        "watchout": "Never rely on P/E alone—compare against industry median P/E and expected profit growth (PEG).",
        "practiceLabel": "Filter Deep Value P/E Stocks", "practiceView": "screener", "practicePreset": "Deep Value + FCF",
    },
    {
        "id": "term-18", "level": "glossary", "focus": "FORMULA", "tag": "Quality Metrics",
        "title": "Term 18: Book Value, P/B Ratio, ROE & ROCE",
        "concept": "Definition: Book Value is Net Worth (Assets − Liabilities) belonging to shareholders; P/B = Price / Book Value. ROE measures profit on Equity; ROCE measures profit on Equity + Debt combined.",
        "formula": "P/B = Price / Book Value | ROE = PAT / Equity | ROCE = EBIT / (Equity + Debt).",
        "example": "Example: An Indian Bank with Book Value ₹300, ROE 17%, and clean loans trading at ₹600 (2.0x P/B) compounds steadily as Book Value grows.",
        "watchout": "ROE ≥ 15% + ROCE ≥ 18% with Low Debt separates real compounders from leveraged illusions.",
        "practiceLabel": "Screen Quality Compounders", "practiceView": "screener", "practicePreset": "Quality Compounders",
    },
    {
        "id": "term-19", "level": "glossary", "focus": "INDIA", "tag": "Stock Types",
        "title": "Term 19: Bluechip, Cyclical vs Defensive & Penny Stocks",
        "concept": "Definition: Bluechips are resilient market leaders (TCS, HDFC Bank). Defensives (FMCG, Pharma) hold steady demand in recessions; Cyclicals (Metals, Auto, Cement) surge in booms and drop in slowdowns. Penny stocks are ultra-tiny low-price microcaps.",
        "formula": "Risk Spectrum: Bluechip Defensives (Lower Volatility) → Midcap Compounders → Cyclicals → Speculative Penny Microcaps (Highest Risk).",
        "example": "Example: Metals trade at deceptively low P/E (6x) right at cycle profit peaks and high P/E right at cycle bottoms—buy cyclicals cautiously during downturns, not peak margins!",
        "watchout": "Beginners frequently over-allocate to '₹10 penny tips' and lose 80%—start your core portfolio in liquid Bluechips/Midcaps.",
        "practiceLabel": "Browse Zero-Debt Leaders", "practiceView": "screener", "practicePreset": "Zero-Debt Cash Cows",
    },
    {
        "id": "term-20", "level": "glossary", "focus": "INDIA", "tag": "Regulation & Strategy",
        "title": "Term 20: SEBI, Mutual Funds / Index ETFs & Diversification",
        "concept": "Definition: SEBI (Securities & Exchange Board of India) regulates exchanges, brokers, mutual funds, and listed disclosures. ETFs let you buy an entire index like Nifty 50 in 1 unit. Diversification spreads capital across sectors.",
        "formula": "Ideal Retail Portfolio: Core Nifty 50 / Flexi-Cap + 12–20 Fundamentally Vetted Stocks across 5+ Sectors (Max 5%–8% per stock).",
        "example": "Example: Combining 15 high-ROCE stocks across IT, Banking, Healthcare, FMCG, and Capital Goods ensures one sector slowdown cannot derail your wealth.",
        "watchout": "Owning 50+ random stocks causes over-diversification; owning only 2–3 stocks creates dangerous concentration risk.",
        "practiceLabel": "Verify Signals Across Sectors", "practiceView": "signals", "practicePreset": None,
    },
    # LEVEL 1: BEGINNER (6 Detailed Modules with Practical Real-Life Analogies)
    {
        "id": "beg-1", "level": "beginner", "focus": "INDIA", "tag": "Market Foundations",
        "title": "1.1 Equity Ownership, NSE/BSE & Market Cap Tiers",
        "concept": "Buying even 1 share makes you a fractional owner entitled to future profits, dividends, and net worth—not just a ticker price moving on a screen. In India, SEBI classifies companies into Large, Mid, and Small caps by total business size.",
        "formula": "Market Cap = Share Price × Total Shares | Enterprise Value (EV) = Market Cap + Total Debt − Cash & Bank Balance.",
        "realLife": "Imagine you and 19 neighbors pool ₹50,000 each (Total ₹10 Lakh) to start a popular neighborhood dairy & tiffin center. You own 5% of the business! Large Cap is like a national 1,000-store supermarket chain (DMart/Reliance); Mid Cap is a fast-growing 25-outlet regional chain; Small Cap is a single high-potential local outlet.",
        "example": "SEBI Tiers: Large Cap (> ₹20,000 Cr · Top 100 stocks like TCS/HDFC Bank), Mid Cap (₹5,000–20,000 Cr · Ranks 101–250), Small Cap (< ₹5,000 Cr · Ranks 251+). Dual-listed firms trade on both NSE & BSE.",
        "watchout": "Micro-caps (< ₹500 Cr) carry thin liquidity, wide bid-ask spreads, and 5% circuit locks where you can get trapped unable to exit.",
        "practiceLabel": "Browse Screener by Cap Tier", "practiceView": "screener", "practicePreset": "All Companies",
    },
    {
        "id": "beg-2", "level": "beginner", "focus": "FORMULA", "tag": "Financial Statements",
        "title": "1.2 Income Statement (P&L): Revenue to Net Profit (PAT)",
        "concept": "The Profit & Loss (P&L) statement tracks sales, raw material & staff costs, depreciation, interest, and taxes over a quarter (3M) or fiscal year (Apr–Mar) to arrive at true bottom-line shareholder earnings.",
        "formula": "Revenue − Operating Costs = EBITDA | EBITDA − Depreciation = EBIT | EBIT − Interest − Tax = PAT (Net Profit)",
        "realLife": "Take a neighborhood Udupi Restaurant: Monthly customer bills = Revenue (₹5,00,000). Subtract groceries, chef salaries, rent & electricity (₹4,00,000) → Operating Profit / EBITDA = ₹1,00,000 (20% OPM). Subtract kitchen equipment wear (Depreciation ₹15k), bank loan interest (₹10k), and tax (₹20k) → Take-home PAT = ₹55,000.",
        "example": "Look for consistent YoY Revenue Growth ≥ 10–12% paired with PAT Growth ≥ Revenue Growth. Always inspect Consolidated statements (parent + subsidiaries) over Standalone.",
        "watchout": "If the restaurant sells its old delivery van once for ₹80,000 ('Other Income'), monthly profit spikes artificially once—never value a stock on one-time Other Income!",
        "practiceLabel": "Screen Profitable Growers", "practiceView": "screener", "practicePreset": "High Growth Leaders",
    },
    {
        "id": "beg-3", "level": "beginner", "focus": "FORMULA", "tag": "Financial Statements",
        "title": "1.3 Balance Sheet & Cash Flow Statement (Paper Profit vs Cash)",
        "concept": "The P&L measures profit on paper; the Balance Sheet records what a business owns (Assets) vs owes (Debt/Payables) on 31 March; the Cash Flow statement proves whether customers actually paid cash into the bank.",
        "formula": "Assets = Shareholders' Equity + Total Debt | Free Cash Flow (FCF) = Cash Flow from Operations (CFO) − Capex",
        "realLife": "Your household Net Worth: Flat worth ₹60L + Fixed Deposit ₹5L minus Home Loan ₹25L = Equity ₹40L. Now imagine a wholesale saree shop shows ₹2,00,000 P&L profit in March because it billed ₹5L of sarees on credit—yet zero cash arrived in the bank ('Receivables jumped') while supplier bills were paid. Paper profit exists, bank cash fell (Negative CFO)!",
        "example": "In Screener Deep Dive tables, prioritize Indian companies with rising Reserves, D/E ≤ 0.5, and cumulative CFO ≥ cumulative PAT over 5–10 years.",
        "watchout": "Companies reporting 20% PAT growth every year while CFO stays zero/negative and Debt keeps rising are often cooking sales on fake credit.",
        "practiceLabel": "Try Zero-Debt Cash Screener", "practiceView": "screener", "practicePreset": "Zero-Debt Cash Cows",
    },
    {
        "id": "beg-4", "level": "beginner", "focus": "INDIA", "tag": "Shareholder Basics",
        "title": "1.4 EPS, Book Value, Promoter Skin & Equity Dilution",
        "concept": "Per-share numbers translate massive ₹ Crore company figures to a single share so you can compare earnings and net worth directly against the live market price, while tracking promoter commitment.",
        "formula": "EPS (TTM) = Net Profit / Shares | Book Value/Share = Net Worth / Shares | Ownership Safety = Promoter % & Unpledged %",
        "realLife": "You & 3 partners form a Medical Diagnostics Lab divided into 10,000 shares. Promoters keep 7,000 shares (70% skin in the game); public gets 3,000 shares. Annual PAT = ₹2,00,000 → EPS = ₹20/share. If the lab issues 10,000 extra cheap shares to insiders ('dilution'), your profit per share halves from ₹20 to ₹10 overnight!",
        "example": "High Indian promoter skin (45%–75%) aligns owner wealth with minority investors. Watch quarterly Promoter Holding changes & verify pledging stays near 0%.",
        "watchout": "If Promoter Holding drops sharply quarter after quarter OR >25% of promoter shares are pledged, investigate why owners are cashing out or borrowing against shares.",
        "practiceLabel": "Check High Promoter Skin", "practiceView": "screener", "practicePreset": "High Promoter Skin",
    },
    {
        "id": "beg-5", "level": "beginner", "focus": "FORMULA", "tag": "Compounding & Inflation",
        "title": "1.5 Time Value of Money, Inflation & Power of Compounding",
        "concept": "Money loses purchasing power each year due to inflation (~6% in India). Fundamental investing aims to compound capital significantly faster than inflation & FD rates (~7%) over 5–20+ years.",
        "formula": "Future Value = Principal × (1 + CAGR)^Years | Rule of 72: Years to Double Money ≈ 72 / Annual Return %",
        "realLife": "In 1995, a cutting chai cost ₹2 and a monthly family grocery basket cost ₹2,500; today that same chai is ₹15–₹20 and groceries cost ₹15,000+. Keeping ₹1,00,000 idle in a 3.5% savings account actually shrinks real purchasing power every year! At 15% CAGR (doubling every 4.8 years), ₹1 Lakh compounds to ~₹4.0L in 10 yrs, ~₹16.4L in 20 yrs, and ~₹66.2L in 30 yrs.",
        "example": "In Indian equities, companies sustaining 18%+ ROCE and reinvesting profits naturally compound share prices in step with long-term EPS growth.",
        "watchout": "Checking stock prices 10 times a day causes premature selling at +20% gains, killing the biggest multi-year compounding leg (years 8 to 20).",
        "practiceLabel": "Explore Top Fundamental Signals", "practiceView": "signals", "practicePreset": None,
    },
    {
        "id": "beg-6", "level": "beginner", "focus": "INDIA", "tag": "Taxes & Annual Reports",
        "title": "1.6 How to Read an Annual Report + Indian Tax Rules (STCG/LTCG)",
        "concept": "Every listed Indian company publishes an Annual Report before its AGM. Alongside financial ratios, smart investors know holding-period tax impact and which Annual Report sections reveal honest management.",
        "formula": "India Equity Capital Gains: STCG (< 12 months) = 20% | LTCG (> 12 months) = 12.5% above ₹1.25 Lakh annual exemption.",
        "realLife": "Just as you inspect building structure, property papers, and society audit before buying an apartment rather than judging only the paint color, read 3 core sections before holding a stock for years: (1) Management Discussion & Analysis (MD&A), (2) Independent Auditor's Report, and (3) Balance Sheet footnotes!",
        "example": "Holding fundamentally sound compounders >12 months slashes tax drag vs frequent churn, while letting LTCG ₹1.25L yearly tax-free harvest compound.",
        "watchout": "Warning signs in Auditor Reports: 'Qualified Opinion', 'Emphasis of Matter', sudden resignation of statutory auditor mid-year, or delayed financial filings.",
        "practiceLabel": "Track Latest Corporate Filings", "practiceView": "events", "practicePreset": None,
    },
    # LEVEL 2: INTERMEDIATE (6 Detailed Modules with Practical Real-Life Analogies)
    {
        "id": "int-1", "level": "intermediate", "focus": "FORMULA", "tag": "Capital Efficiency",
        "title": "2.1 ROE vs ROCE — Exposing Debt-Driven Returns",
        "concept": "ROE measures return earned on Shareholders' Equity alone; ROCE measures return on Total Capital Employed (Equity + Debt). Comparing both exposes whether profits come from genuine business superiority or dangerous borrowing.",
        "formula": "ROE = PAT / Equity | ROCE = EBIT / (Equity + Total Debt). Target: Non-financial Compounders ROCE ≥ 18%, ROE ≥ 15%.",
        "realLife": "Two transport operators buy identical ₹10 Lakh trucks. Ramesh puts ₹10L own cash (Zero Debt) and earns ₹2.5L profit → ROE = 25%, ROCE = 25%. Suresh puts only ₹2L own cash + borrows ₹8L at 10% (₹80k EMI interest), earning ₹2.2L before interest → ₹1.4L PAT. Suresh boasts '70% ROE!' (₹1.4L/₹2L), yet his real business efficiency (ROCE = 22%) is LOWER and a 3-month freight slowdown lets bank EMIs crush him!",
        "example": "FMCG, IT, and Specialty Leaders (TCS, Nestle, Pidilite) sustain >25% ROCE with minimal debt; high ROE (>20%) paired with low ROCE (<11%) warns of heavy debt leverage.",
        "watchout": "Be wary of companies expanding Sales while ROCE keeps dropping every year—growth at below-cost-of-capital destroys shareholder value.",
        "practiceLabel": "Filter ROCE ≥ 20% Compounders", "practiceView": "screener", "practicePreset": "Quality Compounders",
    },
    {
        "id": "int-2", "level": "intermediate", "focus": "FORMULA", "tag": "Margins & Pricing Power",
        "title": "2.2 OPM (EBITDA %), Net Margin & Operating Leverage",
        "concept": "Operating Profit Margin (OPM) shows operating efficiency before financing & taxes. Operating Leverage occurs when fixed costs stay steady while sales climb, causing profits to grow exponentially faster than revenue.",
        "formula": "OPM (%) = Operating Profit / Revenue × 100 | Operating Leverage = % Change in EBIT / % Change in Revenue",
        "realLife": "Think of a Cinema Multiplex or Software Product: Screening a movie for 40 people or 200 people costs the exact same hall rent, AC, and projector electricity (Fixed Cost). Up to 80 seats, the hall barely breaks even; once fixed costs are covered, almost every extra ₹300 ticket drops straight to Operating Profit—tripling profit on a 40% jump in attendance!",
        "example": "Compare OPM only within peers: Software/Pharma APIs typically run 20%–30% OPM; Supermarkets/Auto dealers run 5%–9% OPM (high volume compensates).",
        "watchout": "Operating Leverage cuts BOTH ways! When fixed-cost factories suffer a 20% drop in orders, OPM collapses swiftly into losses.",
        "practiceLabel": "Analyze High-Margin Leaders", "practiceView": "signals", "practicePreset": None,
    },
    {
        "id": "int-3", "level": "intermediate", "focus": "REDFLAG", "tag": "Balance Sheet & Working Capital",
        "title": "2.3 Debt-to-Equity, Interest Coverage & Cash Conversion Cycle",
        "concept": "Debt safety requires checking Debt-to-Equity (stock of debt), Interest Coverage (ability to pay yearly interest), and Working Capital Days (how long cash sits locked in inventory and unpaid customer credit).",
        "formula": "D/E = Debt / Equity (Target ≤ 0.5) | Interest Coverage = EBIT / Interest (Safe ≥ 3.0x) | CCC Days = Inventory + Receivable − Payable Days",
        "realLife": "Suppose you manufacture cotton garments: Suppliers force you to pay for fabric in 15 days (Payables), cloth sits in factory & warehouse for 60 days (Inventory), and retail chains pay your invoice after 90 days (Receivables). Cash stays trapped for 135 days! The faster your factory grows, the MORE bank overdraft you need just to survive. Conversely, a dairy/FMCG brand collects cash daily (0 Receivable Days) while paying suppliers in 45 days—negative working capital funds growth FREE!",
        "example": "Non-financial target: D/E ≤ 0.5, Interest Coverage ≥ 4x. Note: Banks & NBFCs borrow money as raw material so D/E does not apply to Financials.",
        "watchout": "Rising Inventory Days + rising Receivable Days faster than Sales growth is the #1 early symptom of demand slowdown or dealer channel stuffing.",
        "practiceLabel": "Filter Deep Value & Low Debt", "practiceView": "screener", "practicePreset": "Deep Value + FCF",
    },
    {
        "id": "int-4", "level": "intermediate", "focus": "FORMULA", "tag": "Valuation Multiples",
        "title": "2.4 P/E, P/B, EV/EBITDA, Earnings Yield & PEG Ratio",
        "concept": "Valuation tells you whether a wonderful business is priced sensibly or already baking in 10 years of perfection. Combine Earnings Multiples (P/E), Growth-adjusted Multiples (PEG), and Debt-inclusive Multiples (EV/EBITDA).",
        "formula": "P/E = Price / EPS | PEG = P/E ÷ Annual Profit Growth % (Target ≤ 1.0–1.2) | EV/EBITDA = (MCap + Debt − Cash) / EBITDA",
        "realLife": "Suppose your friend offers to sell his thriving Medical Pharmacy earning ₹10 Lakh/year net profit. At ₹1.5 Crore (15x P/E), you recover your money in 15 years—or just ~7 years if profits grow 20% yearly (PEG = 15 ÷ 20 = 0.75, attractive!). If he demands ₹8 Crore (80x P/E), even an amazing pharmacy needs 80 years of flat earnings to repay your cost—any growth hiccup slashes valuation sharply!",
        "example": "Compare live P/E vs 5Y Historical Median P/E. Use P/B primarily for Banks/NBFCs/Insurance; use EV/EBITDA for capital-heavy Cement, Steel, Telecom, and Hotels.",
        "watchout": "Cheap P/E (< 8x) on peak cyclical earnings (steel/sugar/chemicals at top margin) quickly becomes 30x when commodity prices normalize downward!",
        "practiceLabel": "Run Deep Value + FCF Screen", "practiceView": "screener", "practicePreset": "Deep Value + FCF",
    },
    {
        "id": "int-5", "level": "intermediate", "focus": "FORMULA", "tag": "Capital Allocation",
        "title": "2.5 Dividend Policy, Retained Earnings & Equity Dilution Check",
        "concept": "Every ₹100 of annual PAT has 4 uses: reinvest into growth Capex, pay down Debt, distribute Dividends, or Buyback shares. Great managers reinvest only when incremental ROCE exceeds ~15–18%.",
        "formula": "Retention Ratio = 1 − Dividend Payout % | Sustainable Growth Rate = ROE × Retention Ratio",
        "realLife": "If your profitable bakery opens new outlets earning 30% annual return on invested capital, keeping 80% of profits inside the business compounds wealth wildly faster than paying it out as taxable dividends. Once all neighborhoods are saturated and new expansion earns only 7% (FD rate), the smart owner pays surplus profits back to you via Dividends or Buybacks!",
        "example": "Check Equity Capital history in Screener Deep Dive: stable share count over 5–10 years + steady dividends/buybacks beats companies constantly issuing fresh QIP/preferential shares.",
        "watchout": "Suspicious red flag: paying large dividends while simultaneously borrowing fresh high-interest debt to fund routine operations.",
        "practiceLabel": "Check Long-Term Financials", "practiceView": "screener", "practicePreset": "Quality Compounders",
    },
    {
        "id": "int-6", "level": "intermediate", "focus": "INDIA", "tag": "Peer & Cycle Analysis",
        "title": "2.6 Apples-to-Apples Peer Comparison & Sector Cyclicality",
        "concept": "No company exists in a vacuum—its margins, growth, and P/E are shaped by sector structure, commodity input prices, and economic tailwinds. Always compare companies directly against 3–5 same-sector peers.",
        "formula": "Relative Strength Test: Compare Company's (Rev Growth, OPM %, ROCE %, D/E, P/E) vs Top 3 Same-Sector Competitors.",
        "realLife": "Imagine an umbrella shop's sales jump 300% during July monsoon while a soft-drink stall slows down—neither owner suddenly became a genius or a failure overnight, the season shifted! Similarly, Cement, Steel, Shipping, and Hotels expand margins during housing/infra upcycles and contract during gluts. Comparing an airline's OPM directly to an IT firm makes zero sense; compare IndiGo vs SpiceJet!",
        "example": "In our Screener, pick one Sector dropdown (e.g., Capital Goods or Healthcare) and sort by ROCE % or Signal Score to spot the genuine category champion.",
        "watchout": "Extrapolating a 2-year boom in cyclical commodities (sugar, paper, shipping, metals) as permanent '25% growth forever' causes massive cyclical losses.",
        "practiceLabel": "Filter Single-Sector Leaders", "practiceView": "screener", "practicePreset": "All Companies",
    },
    # LEVEL 3: ADVANCED (6 Detailed Modules with Practical Real-Life Forensics)
    {
        "id": "adv-1", "level": "advanced", "focus": "REDFLAG", "tag": "Cash Forensics",
        "title": "3.1 Cash Conversion Forensics: CFO/EBITDA & Capex Reality",
        "concept": "Profits can be smoothed via accounting estimates, depreciation periods, or aggressive billing; Operating Cash Flow is hard bank truth. Check cumulative 5Y CFO/EBITDA and whether Maintenance Capex eats away reported profits.",
        "formula": "Cash Conversion = Cumulative 5Y CFO / Cumulative 5Y EBITDA (Target ≥ 70–75%) | FCF Yield = Free Cash Flow / Market Cap",
        "realLife": "Suppose a highway contractor wins huge projects and reports ₹100 Cr P&L profit this year, yet clients withhold payment over disputes so Receivables swell by ₹160 Cr and bank CFO is -₹40 Cr! Worse, the contractor spends ₹70 Cr yearly just replacing worn excavators ('Maintenance Capex')—real cash left for owners is zero. Compare that to an FMCG or Exchange (CDSL/DMart) collecting cash upfront every day with CFO > 90% of EBITDA!",
        "example": "Verify Cash Flow from Operations (CFO) vs Net Profit annually inside the Deep Dive drawer: persistent CFO << PAT for 3+ years demands extra skepticism.",
        "watchout": "Capitalizing routine repair/salary costs as 'Intangible Assets / CWIP' hides real expenses off the P&L to fake higher profits—watch unexplained surges in Intangible Assets!",
        "practiceLabel": "Explore Zero-Debt Cash Cows", "practiceView": "screener", "practicePreset": "Zero-Debt Cash Cows",
    },
    {
        "id": "adv-2", "level": "advanced", "focus": "INDIA", "tag": "Competitive Advantage",
        "title": "3.2 Economic Moats, Pricing Power & Reinvestment Runway",
        "concept": "High profits attract fierce competition until returns drop to average—UNLESS an Economic Moat protects market share & pricing power, paired with a massive runway to reinvest profits at high ROCE.",
        "formula": "Intrinsic Compounding Power ≈ Reinvestment Rate × Incremental ROCE (ROIC on new capital deployed)",
        "realLife": "Contrast two businesses: (A) A generic roadside tea stall earns great 40% margins, so 5 new stalls open on the exact same corner next month, slashing prices and profits ('Zero Moat'). (B) A regulated Express Highway Toll Bridge or iconic household brand like Fevicol / Asian Paints dealer-tinting network acts like a Toll Booth—competitors cannot easily replicate 70,000+ dealer relationships, allowing steady price hikes during inflation!",
        "example": "5 Indian Moats: Scale Cost Leadership (DMart), Network Effects (CDSL/NSE/Naukri), Switching Costs (TCS/Tally), Brand Distribution (ITC/Asian Paints), Patents/Licences (Defense/Railways/Ports).",
        "watchout": "When market share falls for 4 consecutive quarters despite heavy ad discounts, the moat is eroding—don't mistake historical brand glory for present strength.",
        "practiceLabel": "Inspect Top Ranked Buy Signals", "practiceView": "signals", "practicePreset": None,
    },
    {
        "id": "adv-3", "level": "advanced", "focus": "REDFLAG", "tag": "Institutional & Pledge Flows",
        "title": "3.3 FII / DII Accumulation & Promoter Pledge / Unpledge Dynamics",
        "concept": "Quarterly institutional shareholding trends (3M/6M Δ) highlight where Mutual Funds & Foreign Funds allocate multi-year research, while Promoter Pledging vs Unpledging exposes hidden promoter liquidity stress.",
        "formula": "Unpledged Promoter Stake = Promoter % × (1 − Pledged % / 100) | Total Institutional Flow = FII 3M Δ + DII 3M Δ",
        "realLife": "Suppose a builder puts his personal gold & home deeds as bank collateral to fund outside land speculation ('Pledge'). If property dips temporarily, the lender panics and auctions his mortgaged shares on NSE/BSE at any price—crashing the share price even if the core company runs fine! Conversely, when promoters repay debt and release shares back ('Unpledge', tracked in 🔓 Unpledge) while Mutual Funds steadily buy (+2% DII Δ), institutional re-rating often follows.",
        "example": "Combine 🏦 FII / DII (positive FII+DII 3M change) with 🔓 Unpledge (0% pledged, High Promoter Skin) for high-conviction governance filters.",
        "watchout": "Avoid high pledging (> 25% of promoter holding) during volatile mid/small-cap corrections—forced lender invocation hits lower circuits rapidly.",
        "practiceLabel": "Open FII / DII Accumulation Tab", "practiceView": "fii", "practicePreset": None,
    },
    {
        "id": "adv-4", "level": "advanced", "focus": "INDIA", "tag": "Corporate Actions",
        "title": "3.4 Splits, Bonus, Buybacks & Value-Unlocking Demergers",
        "concept": "Major corporate events reshape equity value in different ways: Splits/Bonus increase liquidity neutrally; Tender Buybacks concentrate ownership accretively; Spin-off Demergers eliminate conglomerate discounts.",
        "formula": "Demerger Value Unlock = Separate Valuation of Division A + Division B > Bundled Conglomerate Price",
        "realLife": "Imagine owning a Hotel whose ground floor houses a fast-growing Specialty Bakery earning 35% margins, yet buyers value the whole building like a slow 8% hotel ('Conglomerate Discount'). Splitting the Bakery into its own independent listed company ('Demerger', like ITC Hotels / Jio Financial) gives you shares in BOTH companies so investors re-price the high-growth wing fairly!",
        "example": "Check 📅 Events daily for Face Value Splits, 1:1 Bonus announcements, Tender Buybacks by cash-rich IT/PSU firms, and Q1–Q4 Result dates.",
        "watchout": "Dilutive Preferential Warrants to unknown entities at cheap prices OR endless Debt-funded Acquisitions rarely benefit minority shareholders.",
        "practiceLabel": "Track Live Corporate Events Tab", "practiceView": "events", "practicePreset": None,
    },
    {
        "id": "adv-5", "level": "advanced", "focus": "REDFLAG", "tag": "Forensic Governance",
        "title": "3.5 Forensic Red Flags: Related Party Transactions & Contingent Risk",
        "concept": "Before trusting multi-year ratios, read the Footnotes on Related Party Transactions (RPTs), Contingent Liabilities (unrecognized legal/tax claims), Loans Given to Promoter Entities, and Key Managerial Personnel (KMP) churn.",
        "formula": "Red Flag Ratio: (Related Party Loans + Unrelated Advances) / Net Worth — Keep near 0%!",
        "realLife": "Suppose your profitable manufacturing company pays ₹25 Cr every year as 'brand royalty / office rent' to a private LLP owned 100% by the promoter's family, OR gives an interest-free ₹100 Cr loan to a struggling promoter real-estate venture while the listed company itself pays 11% bank interest! That is textbook minority shareholder tunneling.",
        "example": "Check SEBI LODR filings in 📅 Events for sudden Independent Director/CFO resignations citing 'personal reasons' right before quarterly results.",
        "watchout": "Contingent Liabilities (disputed tax/guarantees) exceeding 30%–40% of Net Worth can wipe out years of book equity if legal rulings go adverse.",
        "practiceLabel": "Review Live Disclosure Filings", "practiceView": "events", "practicePreset": None,
    },
    {
        "id": "adv-6", "level": "advanced", "focus": "CHECKLIST", "tag": "Turnarounds & Capex Cycles",
        "title": "3.6 Spotting Authentic Fundamental Turnarounds (CWIP + De-Leveraging)",
        "concept": "Turnarounds pay massive returns ONLY when operational cash improves structurally—never bet on hope alone. Look for Capital Work-in-Progress (CWIP) commissioning into new revenue alongside rapid Debt paydown.",
        "formula": "De-Leveraging Signal: CWIP ↓ + Gross Block ↑ + Interest Expense ↓ + OPM Expansion (2–3 Consecutive Quarters).",
        "realLife": "A hotel chain borrows ₹400 Cr to build 3 new resorts for 3 years. During construction, profits look terrible because Debt Interest hurts P&L while new rooms earn ₹0! The moment construction finishes (CWIP becomes operating rooms), occupancy ramps up, Depreciation slows growth, Operating Cash Flow pays down ₹100 Cr debt yearly, and PAT explodes—catching this shift on Q2/Q3 inflection unlocks major re-rating!",
        "example": "Monitor quarterly Gross Block / CWIP disclosures and 3-quarter rising OPM + falling D/E before jumping into a 'recovery story'.",
        "watchout": "9 out of 10 'cheap turnaround tips' never turn around—wait for hard proof of 2 consecutive quarters of margin expansion & falling debt!",
        "practiceLabel": "Screen Momentum & Quality Signals", "practiceView": "signals", "practicePreset": None,
    },
    # LEVEL 4: PRO (4 Detailed Modules)
    {
        "id": "pro-1", "level": "pro", "focus": "CHECKLIST", "tag": "Intrinsic Valuation",
        "title": "4.1 Discounted Cash Flow (DCF) & Reverse DCF Walkthrough",
        "concept": "Intrinsic value equals the present value of all future Free Cash Flows a business can generate over its lifetime, discounted for risk and time.",
        "formula": "EV = Σ [FCFF_t / (1 + WACC)^t] + Terminal Value / (1 + WACC)^n | Terminal Value = FCFF_n×(1+g) / (WACC − g)",
        "example": "In India: WACC typically ranges 11%–13.5%, Terminal Growth 'g' capped at 4%–5% (below nominal GDP). Always demand a 25%–30% Margin of Safety below fair value.",
        "watchout": "Instead of forcing exact 10Y forecasts, try 'Reverse DCF': solve what growth rate the current market price already bakes in—if >25% CAGR for 10 years, margin of safety is razor-thin!",
        "practiceLabel": "Open Signals Valuation Pillars", "practiceView": "signals", "practicePreset": None,
    },
    {
        "id": "pro-2", "level": "pro", "focus": "CHECKLIST", "tag": "Sector Playbooks",
        "title": "4.2 Sector Frameworks: Banks/NBFCs vs Manufacturing vs IT/Pharma",
        "concept": "No single ratio fits every sector. Professional analysts switch metric toolkits immediately depending on whether the business sells money, hours, software, or factory capacity.",
        "formula": "Banks/NBFC: Price/Book + RoA (≥1.5%) + ROE (≥15%) + GNPA/NNPA + NIM | Manufacturing: EV/EBITDA + ROCE + Asset Turnover + Working Capital Days",
        "example": "IT/Healthcare: Check FCF/PAT ≥ 80%, Dollar revenue growth, R&D spend, and USFDA/client concentration. Infra/Defence/Capex: Track Order Book-to-TTM Revenue (≥2.5x) & Execution pace.",
        "watchout": "Never screen Banks using Debt-to-Equity or Free Cash Flow—deposits are a bank's funding engine, so P/B + RoA + Asset Quality dominate.",
        "practiceLabel": "Compare Sector Valuations", "practiceView": "screener", "practicePreset": "All Companies",
    },
    {
        "id": "pro-3", "level": "pro", "focus": "FORMULA", "tag": "Systematic Scoring",
        "title": "4.3 Mastering This Dashboard's 5-Pillar Fundamental Engine",
        "concept": "Our Buy/Sell Signal Engine systematically combines 5 orthogonal fundamental dimensions out of 100 points so no single flashy metric distorts investment conviction.",
        "formula": "Total Score (100) = Efficiency (25%) + Growth (20%) + Margins & FCF (20%) + Balance & Pledge Safety (20%) + Valuation (15%)",
        "example": "Switch Signal Styles in 🎯 Signals: Balanced (all-rounder), Quality (heavy Efficiency + Safety), Growth (Rev & PAT focus), and Value (heavy Valuation + FCF focus).",
        "watchout": "A 'STRONG BUY' score (>=75) is a shortlist starting point—always open the Deep Dive drawer to read quarterly P&L trends and latest Corporate Events before acting.",
        "practiceLabel": "Inspect Top 5-Pillar Signals", "practiceView": "signals", "practicePreset": None,
    },
    {
        "id": "pro-4", "level": "pro", "focus": "CHECKLIST", "tag": "Portfolio Discipline",
        "title": "4.4 Pre-Buy Green Flag Gate & Thesis-Break Sell Checklist",
        "concept": "Consistent compounding comes equally from avoiding permanent capital loss before buying and knowing objectively when an investment thesis has broken after buying.",
        "formula": "Position Sizing: Core High-Conviction 5%–8% max/stock | Diversify across 12–20 uncorrelated quality businesses",
        "example": "Pre-Buy 7-Point Gate: (1) ROCE≥18%, (2) D/E≤0.5, (3) Positive 5Y CFO/FCF, (4) Zero/Low Pledge (<10%), (5) Rev/PAT growth ≥12%, (6) Clean governance, (7) Reasonable PEG/P/E.",
        "watchout": "Trigger SELL Review if: ROCE structural collapse (<10%), Promoter pledge spike, persistent CFO-to-PAT divergence, regulatory fraud, or extreme bubble valuation (P/E > 2.5x historical median with slowing growth).",
        "practiceLabel": "Set Price & Fundamental Alerts", "practiceView": "alerts", "practicePreset": None,
    },
]


def _reset_learn_cb() -> None:
    st.session_state["learn_search"] = ""
    st.session_state["learn_focus"] = "ALL"
    st.session_state["learn_hide_done"] = False


def _clear_learn_progress_cb() -> None:
    st.session_state["learn_done"] = []


def _toggle_learn_done_cb(mod_id: str) -> None:
    done = list(st.session_state.get("learn_done") or [])
    if mod_id in done:
        done = [x for x in done if x != mod_id]
    else:
        done.append(mod_id)
    st.session_state["learn_done"] = done


def _jump_to_practice_cb(target_view: str, preset_name: Optional[str] = None) -> None:
    if target_view == "screener" and preset_name in PRESET_DEFAULTS:
        _reset_screener_cb()
        st.session_state["k_preset"] = preset_name
        _apply_preset_cb()
    st.session_state["nav_view_key"] = target_view


def _reset_predict_cb() -> None:
    st.session_state["pred_search"] = ""
    st.session_state["pred_act"] = "All Ranked Predictions"
    st.session_state["pred_ex"] = "All (NSE & BSE)"
    st.session_state["pred_sec"] = "All Sectors"
    st.session_state["pred_mcap"] = "MCap >= ₹500 Cr (Liquid)"
    st.session_state["pred_peer_b"] = "Auto: #1 Sector Top Peer"
    for k in ("pred_min_beats", "pred_max_pledge", "pred_min_inst", "pred_min_roce", "pred_p_min", "pred_p_max"):
        st.session_state[k] = None


PRED_METRIC_KEYS = [
    "roce", "roe", "revenueGrowth1Y", "netProfitGrowth1Y", "opmEbitdaPct",
    "freeCashFlowCr", "peRatio", "pbRatio", "debtToEquity",
    "promoterHoldingPct", "promoterPledgedOfHoldingPct", "unpledgedPromoterPct",
    "fiiHoldingPct", "diiHoldingPct", "instChange3MPct", "eps", "signalScore",
]


@st.cache_data(show_spinner=False)
def build_comparative_predictions(_df_scored: pd.DataFrame, _sig_key: str) -> tuple[pd.DataFrame, Dict[str, Dict[str, Optional[float]]], Dict[str, Dict[str, Any]]]:
    df_s = _df_scored.copy()
    sec_medians: Dict[str, Dict[str, Optional[float]]] = {}
    mkt_medians: Dict[str, Optional[float]] = {}
    for k in PRED_METRIC_KEYS:
        col = pd.to_numeric(df_s[k], errors="coerce") if k in df_s.columns else pd.Series(dtype=float)
        if k in ("peRatio", "pbRatio"):
            col = col[col > 0]
        col = col.dropna()
        mkt_medians[k] = float(col.median()) if not col.empty else None

    for sec_name, grp in df_s.groupby(df_s["sector"].fillna("Other")):
        s_map: Dict[str, Optional[float]] = {}
        for k in PRED_METRIC_KEYS:
            col = pd.to_numeric(grp[k], errors="coerce") if k in grp.columns else pd.Series(dtype=float)
            if k in ("peRatio", "pbRatio"):
                col = col[col > 0]
            col = col.dropna()
            s_map[k] = float(col.median()) if len(col) >= 3 else mkt_medians.get(k)
        sec_medians[str(sec_name)] = s_map

    def _fn(v: Any) -> Optional[float]:
        if v is None or pd.isna(v):
            return None
        try:
            fv = float(v)
            return fv if pd.notna(fv) else None
        except Exception:
            return None

    details_by_id: Dict[str, Dict[str, Any]] = {}
    rows_out: List[Dict[str, Any]] = []

    for _, row in df_s.iterrows():
        rid = str(row.get("primarySymbol") or row.get("isin") or row.name)
        sec = str(row.get("sector") or "Other")
        s_med = sec_medians.get(sec, mkt_medians)
        is_fin = bool(re.search(r"financ|bank|insurance|nbfc", sec, re.I))
        checks: List[Dict[str, Any]] = []

        def _add_chk(
            key: str,
            label: str,
            val: Optional[float],
            med: Optional[float],
            fmt_fn: Any,
            bench_txt: str,
            higher_better: bool,
            t_ok: float,
            t_bad: Optional[float],
            buy_fn: Any,
            sell_fn: Any,
            sec_cmp: bool = True,
        ) -> None:
            med_txt = fmt_fn(med) if med is not None else "—"
            if val is None:
                checks.append({
                    "key": key, "label": label, "val": None, "med": med,
                    "valTxt": "—", "medTxt": med_txt, "benchText": bench_txt,
                    "status": "NA", "beatsSector": False, "note": "Metric not reported for this company.",
                })
                return
            beats = False
            if sec_cmp and med is not None:
                beats = (val > med) if higher_better else (val < med)
            status = "WARN"
            if higher_better:
                if val >= t_ok or (sec_cmp and med is not None and val >= med and val > 0):
                    status = "PASS"
                if t_bad is not None and val <= t_bad:
                    status = "FAIL"
                elif status != "PASS" and sec_cmp and med is not None and val < med * 0.75:
                    status = "FAIL"
            else:
                if val <= t_ok and (med is None or not sec_cmp or val <= med * 1.15):
                    status = "PASS"
                if t_bad is not None and val >= t_bad:
                    status = "FAIL"
                elif status != "PASS" and sec_cmp and med is not None and val > med * 1.55:
                    status = "FAIL"
            note = buy_fn(val, med) if status == "PASS" else (sell_fn(val, med) if status == "FAIL" else f"Near sector median ({med_txt}) — monitor trend.")
            checks.append({
                "key": key, "label": label, "val": val, "med": med,
                "valTxt": fmt_fn(val), "medTxt": med_txt, "benchText": bench_txt,
                "status": status, "beatsSector": beats, "note": note,
            })

        f_pct1 = lambda x: f"{x:+.1f}%"
        f_pctp = lambda x: f"{x:.1f}%"
        f_x1 = lambda x: f"{x:.1f}x"
        f_num2 = lambda x: f"{x:.2f}"
        f_inr2 = lambda x: f"₹{x:,.2f}"

        _add_chk("roce", "ROCE % (Capital Efficiency)", _fn(row.get("roce")), s_med.get("roce"), f_pctp, "≥ 18% & > Sec Med", True, 18.0, 8.0,
                 lambda v, m: f"High capital efficiency ({v:.1f}%) outperforms sector median ({f_pctp(m) if m is not None else '—'}).",
                 lambda v, m: f"Weak return on capital ({v:.1f}%) trails sector median ({f_pctp(m) if m is not None else '—'}) — value destruction risk.")
        _add_chk("roe", "ROE % (Shareholder Return)", _fn(row.get("roe")), s_med.get("roe"), f_pctp, "≥ 15% & > Sec Med", True, 15.0, 6.0,
                 lambda v, m: f"Strong equity compounding at {v:.1f}% vs sector median {f_pctp(m) if m is not None else '—'}.",
                 lambda v, m: f"Sub-par ROE ({v:.1f}%) lags sector benchmark ({f_pctp(m) if m is not None else '—'}) and FD yields.")
        _add_chk("revenueGrowth1Y", "Revenue Growth 1Y", _fn(row.get("revenueGrowth1Y")), s_med.get("revenueGrowth1Y"), f_pct1, "≥ 12% & > Sec Med", True, 12.0, -2.0,
                 lambda v, m: f"Healthy top-line expansion ({v:+.1f}%) beating peers ({f_pct1(m) if m is not None else '—'}).",
                 lambda v, m: f"Shrinking/stagnant sales ({v:+.1f}%) vs sector ({f_pct1(m) if m is not None else '—'}) signals demand pressure.")
        _add_chk("netProfitGrowth1Y", "Net Profit (PAT) Growth 1Y", _fn(row.get("netProfitGrowth1Y")), s_med.get("netProfitGrowth1Y"), f_pct1, "≥ 15% & > Sec Med", True, 15.0, -5.0,
                 lambda v, m: f"Strong bottom-line momentum ({v:+.1f}%) ahead of peers ({f_pct1(m) if m is not None else '—'}).",
                 lambda v, m: f"Profit contraction ({v:+.1f}%) weakens earnings visibility vs sector ({f_pct1(m) if m is not None else '—'}).")
        _add_chk("opmEbitdaPct", "OPM / EBITDA Margin %", _fn(row.get("opmEbitdaPct")), s_med.get("opmEbitdaPct"), f_pctp, "≥ 15% & > Sec Med", True, 15.0, 4.0,
                 lambda v, m: f"Superior pricing power ({v:.1f}%) beats sector margin ({f_pctp(m) if m is not None else '—'}).",
                 lambda v, m: f"Thin/negative operating margin ({v:.1f}%) leaves little buffer against cost inflation.")
        _add_chk("freeCashFlowCr", "Free Cash Flow (FCF Cr)", _fn(row.get("freeCashFlowCr")), s_med.get("freeCashFlowCr"), fmt_cr, "> ₹0 & > Sec Med", True, 50.0, -50.0,
                 lambda v, m: f"Generates real cash surplus ({fmt_cr(v)}) vs sector median {fmt_cr(m)}.",
                 lambda v, m: f"Negative FCF ({fmt_cr(v)}) means business burns cash beyond operating inflows.")

        eps_v = _fn(row.get("eps"))
        pe_v = _fn(row.get("peRatio"))
        if eps_v is not None and eps_v <= 0:
            checks.append({
                "key": "peRatio", "label": "P/E Valuation Ratio", "val": pe_v, "med": s_med.get("peRatio"),
                "valTxt": f_x1(pe_v) if pe_v is not None else "Loss", "medTxt": f_x1(s_med["peRatio"]) if s_med.get("peRatio") is not None else "—",
                "benchText": "Positive & ≤ Sec Med", "status": "FAIL", "beatsSector": False,
                "note": f"Loss-making TTM EPS (₹{eps_v:,.2f}) prevents valuation support — speculative risk.",
            })
        else:
            _add_chk("peRatio", "P/E Valuation Ratio", pe_v, s_med.get("peRatio"), f_x1, "≤ 28x & ≤ Sec Med", False, 28.0, 60.0,
                     lambda v, m: f"Reasonable valuation ({v:.1f}x) vs sector median ({f_x1(m) if m is not None else '—'}) offers margin of safety.",
                     lambda v, m: f"Expensive P/E ({v:.1f}x) trades steeply above sector median ({f_x1(m) if m is not None else '—'}) — de-rating risk.")

        _add_chk("pbRatio", "P/B Valuation Ratio", _fn(row.get("pbRatio")), s_med.get("pbRatio"), f_x1, "≤ 4.5x & ≤ Sec Med", False, 4.5, 11.0,
                 lambda v, m: f"Reasonable Price-to-Book ({v:.1f}x) relative to peers ({f_x1(m) if m is not None else '—'}).",
                 lambda v, m: f"Stretched Book multiple ({v:.1f}x) compared with sector ({f_x1(m) if m is not None else '—'}).")

        de_v = _fn(row.get("debtToEquity"))
        if is_fin:
            checks.append({
                "key": "debtToEquity", "label": "Debt-to-Equity (D/E)", "val": de_v, "med": s_med.get("debtToEquity"),
                "valTxt": f_num2(de_v) if de_v is not None else "—", "medTxt": f_num2(s_med["debtToEquity"]) if s_med.get("debtToEquity") is not None else "—",
                "benchText": "Bank/NBFC (Leverage Exempt)", "status": "PASS", "beatsSector": False,
                "note": "Financials use deposits/borrowings as raw material; evaluate ROE & P/B instead.",
            })
        else:
            _add_chk("debtToEquity", "Debt-to-Equity (D/E)", de_v, s_med.get("debtToEquity"), f_num2, "≤ 0.50 (Low Debt)", False, 0.50, 1.35,
                     lambda v, m: f"Conservative balance sheet (D/E {v:.2f}) protects downside in high-rate cycles.",
                     lambda v, m: f"Elevated debt burden (D/E {v:.2f}) strains interest coverage and equity upside.")

        _add_chk("eps", "EPS (TTM ₹)", eps_v, s_med.get("eps"), f_inr2, "> ₹0 & > Sec Med", True, 5.0, 0.0,
                 lambda v, m: f"Positive earning power per share (₹{v:,.2f}) backs intrinsic value.",
                 lambda v, m: f"Negative/zero EPS (₹{v:,.2f}) undermines equity value.")
        _add_chk("promoterHoldingPct", "Promoter Skin (%)", _fn(row.get("promoterHoldingPct")), s_med.get("promoterHoldingPct"), f_pctp, "≥ 45% Aligned", True, 45.0, 20.0,
                 lambda v, m: f"High promoter ownership ({v:.1f}%) aligns insiders with minority investors.",
                 lambda v, m: f"Low promoter holding ({v:.1f}%) limits insider alignment.")
        pl_v = _fn(row.get("promoterPledgedOfHoldingPct"))
        _add_chk("promoterPledgedOfHoldingPct", "Promoter Pledged %", pl_v, s_med.get("promoterPledgedOfHoldingPct"), f_pctp, "≤ 5% Clean (0% Ideal)", False, 5.0, 25.0,
                 lambda v, m: f"Minimal/zero promoter pledge ({v:.1f}%) eliminates forced margin-call risk.",
                 lambda v, m: f"Heavy promoter pledging ({v:.1f}%) exposes shareholders to forced lender liquidation.",
                 False)
        unpl_v = _fn(row.get("unpledgedPromoterPct"))
        _add_chk("unpledgedPromoterPct", "Unpledged Equity (%)", unpl_v, s_med.get("unpledgedPromoterPct"), f_pctp, "≥ 40% Clean Skin", True, 40.0, 15.0,
                 lambda v, m: f"Strong unencumbered promoter stake ({v:.1f}% of company equity).",
                 lambda v, m: f"Low clean unpledged promoter equity ({v:.1f}%).")
        fii_v = _fn(row.get("fiiHoldingPct")) or 0.0
        dii_v = _fn(row.get("diiHoldingPct")) or 0.0
        inst_d3 = _fn(row.get("instChange3MPct"))
        _add_chk("instChange3MPct", "FII + DII 3M Flow Δ", inst_d3, s_med.get("instChange3MPct"), f_pct1, "> 0% Accumulation", True, 0.15, -1.5,
                 lambda v, m: f"Institutional smart money accumulating ({v:+.1f}% in 3M; FII {fii_v:.1f}% + DII {dii_v:.1f}%).",
                 lambda v, m: f"Institutional distribution ({v:+.1f}% 3M reduction by FII+DII) signals waning conviction.")
        sig_v = _fn(row.get("signalScore"))
        _add_chk("signalScore", "5-Pillar Fundamental Score", sig_v, s_med.get("signalScore"), lambda x: f"{int(round(x))}/100", "≥ 65 Strong | < 42 Weak", True, 65.0, 40.0,
                 lambda v, m: f"High multi-pillar score ({int(round(v))}/100) outperforms sector median ({int(round(m)) if m is not None else '—'}).",
                 lambda v, m: f"Weak composite pillar score ({int(round(v))}/100) reflects multi-factor fundamental lag.")

        valid = [c for c in checks if c["status"] != "NA"]
        pass_cnt = sum(1 for c in valid if c["status"] == "PASS")
        warn_cnt = sum(1 for c in valid if c["status"] == "WARN")
        fail_cnt = sum(1 for c in valid if c["status"] == "FAIL")
        sec_eval = [c for c in valid if c["med"] is not None and c["key"] != "promoterPledgedOfHoldingPct"]
        sec_beats = sum(1 for c in sec_eval if c["beatsSector"])
        sec_beat_pct = int(round((sec_beats / len(sec_eval)) * 100)) if sec_eval else 0

        sig_norm = sig_v if sig_v is not None else 50.0
        pass_norm = (pass_cnt / len(valid)) * 100.0 if valid else 50.0
        fail_pen = fail_cnt * 3.5
        flow_bonus = 0.0
        if inst_d3 is not None:
            flow_bonus += max(-6.0, min(6.0, inst_d3 * 2.5))
        if pl_v is not None and pl_v >= 25.0:
            flow_bonus -= 7.0
        if pl_v is not None and pl_v == 0.0 and (unpl_v or 0.0) >= 40.0:
            flow_bonus += 3.0
        raw_sc = 0.50 * sig_norm + 0.30 * pass_norm + 0.20 * sec_beat_pct + flow_bonus - fail_pen
        pred_score = int(round(max(0.0, min(100.0, raw_sc))))

        pred_action = "INSUFFICIENT DATA"
        if len(valid) >= 6:
            if pred_score >= 73 and fail_cnt <= 2:
                pred_action = "STRONG BUY"
            elif pred_score >= 59 and fail_cnt <= 4:
                pred_action = "BUY"
            elif pred_score >= 44:
                pred_action = "HOLD"
            elif pred_score >= 31:
                pred_action = "SELL"
            else:
                pred_action = "STRONG SELL"

        buy_reasons = [c["note"] for c in valid if c["status"] == "PASS"]
        sell_reasons = [c["note"] for c in valid if c["status"] == "FAIL"]
        if not sell_reasons and warn_cnt > 0:
            sell_reasons = [f"{c['label']}: {c['note']}" for c in valid if c["status"] == "WARN"][:2]
        if not buy_reasons:
            buy_reasons = ["Limited fundamental strengths detected relative to sector median and target benchmarks."]
        if not sell_reasons:
            sell_reasons = ["No major fundamental or governance red flags flagged across tracked indicators."]

        if pred_action in ("STRONG BUY", "BUY"):
            summary_txt = f"BUY Edge ({sec_beats}/{len(sec_eval)} beat sec): " + " ".join(buy_reasons[:2])
        elif pred_action in ("SELL", "STRONG SELL"):
            summary_txt = f"SELL Risk ({fail_cnt} fails): " + " ".join(sell_reasons[:2])
        else:
            summary_txt = f"Balanced ({pass_cnt} pass / {fail_cnt} fail): Watch triggers vs sector."

        details_by_id[rid] = {
            "id": rid,
            "symbol": str(row.get("primarySymbol") or ""),
            "name": str(row.get("name") or ""),
            "sector": sec,
            "exchange": str(row.get("exchange") or ""),
            "price": _fn(row.get("price")),
            "changePct": _fn(row.get("changePct")),
            "marketCapCr": _fn(row.get("marketCapCr")),
            "predScore": pred_score,
            "predAction": pred_action,
            "passCount": pass_cnt,
            "warnCount": warn_cnt,
            "failCount": fail_cnt,
            "secBeats": sec_beats,
            "secTotal": len(sec_eval),
            "sectorBeatPct": sec_beat_pct,
            "checks": checks,
            "buyReasons": buy_reasons,
            "sellReasons": sell_reasons,
            "summaryText": summary_txt,
        }
        rows_out.append({
            "id": rid,
            "primarySymbol": str(row.get("primarySymbol") or ""),
            "nseSymbol": row.get("nseSymbol"),
            "bseSymbol": row.get("bseSymbol"),
            "bseCode": row.get("bseCode"),
            "isin": row.get("isin"),
            "name": str(row.get("name") or ""),
            "exchange": str(row.get("exchange") or ""),
            "sector": sec,
            "industry": row.get("industry"),
            "marketCapCr": _fn(row.get("marketCapCr")),
            "price": _fn(row.get("price")),
            "roce": _fn(row.get("roce")),
            "peRatio": pe_v,
            "debtToEquity": de_v,
            "instChange3MPct": inst_d3,
            "promoterPledgedOfHoldingPct": pl_v,
            "predAction": pred_action,
            "predScore": pred_score,
            "secBeats": sec_beats,
            "secTotal": len(sec_eval),
            "sectorBeatPct": sec_beat_pct,
            "passCount": pass_cnt,
            "failCount": fail_cnt,
            "summaryText": summary_txt,
        })

    pred_df = pd.DataFrame(rows_out)
    # Assign intra-sector rank
    pred_df["sectorRank"] = pred_df.groupby("sector")["predScore"].rank(method="first", ascending=False).astype(int)
    pred_df["sectorCount"] = pred_df.groupby("sector")["predScore"].transform("count").astype(int)
    for _, pr in pred_df.iterrows():
        d = details_by_id.get(pr["id"])
        if d:
            d["sectorRank"] = int(pr["sectorRank"])
            d["sectorCount"] = int(pr["sectorCount"])
    return pred_df, sec_medians, details_by_id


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
        "learn_search": "",
        "learn_focus": "ALL",
        "learn_hide_done": False,
        "pred_search": "",
        "pred_act": "All Ranked Predictions",
        "pred_ex": "All (NSE & BSE)",
        "pred_sec": "All Sectors",
        "pred_mcap": "MCap >= ₹500 Cr (Liquid)",
        "pred_peer_b": "Auto: #1 Sector Top Peer",
        "a_thr_in": 0.0,
    }
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)
    st.session_state.setdefault("learn_done", [])
    for k in NUMERIC_KEYS + [
        "k_price_min", "k_price_max", "s_price_min", "s_price_max", "s_fii", "s_dii",
        "fii_chg3m_min", "fii_chg3m_max", "dii_chg3m_min", "dii_chg3m_max",
        "fii_hold_min", "dii_hold_min", "fii_p_min", "fii_p_max",
        "pl_pct_min", "pl_pct_max", "pl_prom_min", "pl_val_min", "pl_p_min", "pl_p_max",
        "unpl_eq_min", "unpl_prom_min", "unpl_val_min", "unpl_de_max", "unpl_p_min", "unpl_p_max",
        "pred_min_beats", "pred_max_pledge", "pred_min_inst", "pred_min_roce", "pred_p_min", "pred_p_max",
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
    nav_keys = ["screener", "signals", "predict", "fii", "pledge", "unpledge", "events", "news", "learn", "deepdive", "alerts"]
    nav_labels = {
        "screener": "📊 Screener",
        "signals": f"🎯 Signals ({buy_cnt:,} B · {sell_cnt:,} S)",
        "predict": "🔮 Predict",
        "fii": "🏦 FII / DII",
        "pledge": "🔒 Pledge",
        "unpledge": "🔓 Unpledge",
        "events": "📅 Events",
        "news": "📰 News",
        "learn": "📚 Study",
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

        elif view == "predict":
            prh1, prh2 = st.columns([2, 1])
            prh1.markdown("**Prediction Filters**")
            prh2.button("↺ Reset", key="btn_reset_pred", on_click=_reset_predict_cb, use_container_width=True)
            st.caption("All-indicator comparative Buy/Sell justification")

            pred_search = st.text_input("Search Stock / Symbol / Sector", key="pred_search", placeholder="TCS, SHARDACROP, BEL...")
            pred_act = st.selectbox(
                "Prediction Verdict",
                [
                    "All Ranked Predictions",
                    "Buy + Strong Buy (Predicted Winners)",
                    "Strong Buy Candidates Only",
                    "Hold / Neutral Monitor",
                    "Sell + Strong Sell (Exit Candidates)",
                    "Strong Sell Alerts Only",
                ],
                key="pred_act",
            )
            pred_ex = st.selectbox("Exchange", ["All (NSE & BSE)", "All NSE Listed", "All BSE Listed", "NSE & BSE", "NSE", "BSE"], key="pred_ex")
            pred_sec = st.selectbox("Sector", sectors, key="pred_sec")
            pred_mcap = st.selectbox(
                "Market Cap Tier",
                ["MCap >= ₹500 Cr (Liquid)", "All Caps", "Large Cap (> ₹20,000 Cr)", "Mid Cap (₹5,000 – ₹20,000 Cr)", "Small Cap (₹500 – ₹5,000 Cr)"],
                key="pred_mcap",
            )
            st.markdown("**Conviction Thresholds**")
            pc_1, pc_2 = st.columns(2)
            pred_min_beats = pc_1.number_input("Min Sec Beats", step=1.0, key="pred_min_beats", placeholder="6")
            pred_max_pledge = pc_2.number_input("Max Pledge %", step=1.0, key="pred_max_pledge", placeholder="5")
            pred_min_inst = pc_1.number_input("Min Inst 3M Δ", step=0.1, key="pred_min_inst", placeholder="0")
            pred_min_roce = pc_2.number_input("Min ROCE %", step=1.0, key="pred_min_roce", placeholder="15")
            pred_p_min = pc_1.number_input("Min Price ₹", step=10.0, key="pred_p_min", placeholder="50")
            pred_p_max = pc_2.number_input("Max Price ₹", step=10.0, key="pred_p_max", placeholder="3000")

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

        elif view == "learn":
            lh1, lh2 = st.columns([2, 1])
            lh1.markdown("**Fundamental Study Hub**")
            lh2.button("↺ Reset", key="btn_reset_learn", on_click=_reset_learn_cb, use_container_width=True)
            st.caption("History, Terminology & Beginner → Pro playbook")
            learn_search = st.text_input("Search Topics / Ratios / Examples", key="learn_search", placeholder="ROCE, Ramesh, Sensex, Ex-Date, DCF...")
            learn_focus = st.selectbox(
                "Content Focus",
                list(LEARN_FOCUS_LABELS.keys()),
                key="learn_focus",
                format_func=lambda k: LEARN_FOCUS_LABELS[k],
            )
            learn_hide_done = st.checkbox("Hide already studied modules", key="learn_hide_done")
            st.markdown("**Practice Live in Dashboard**")
            st.button("★ Quality Compounders (ROCE≥20)", use_container_width=True, on_click=_jump_to_practice_cb, args=("screener", "Quality Compounders"))
            st.button("💎 Deep Value + FCF Screen", use_container_width=True, on_click=_jump_to_practice_cb, args=("screener", "Deep Value + FCF"))
            st.button("🔓 Inspect 100% Unpledged Shares", use_container_width=True, on_click=_jump_to_practice_cb, args=("unpledge", None))
            st.button("↺ Clear Studied Checkmarks", use_container_width=True, on_click=_clear_learn_progress_cb)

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
    # VIEW: COMPARATIVE STOCK PREDICTION (ALL-INDICATOR WHY BUY / WHY SELL)
    # =========================================================================
    elif view == "predict":
        st.caption(
            "Comparative forward Buy / Sell predictions combining all 15+ fundamental, valuation, leverage, FII/DII flow, and Promoter Pledge/Unpledge indicators against Same-Sector Medians & Ideal Targets."
        )
        sig_key = f"{len(df_scored_default)}_{meta.get('livePricesAt', '')}_{meta.get('generatedAt', '')}"
        pred_all_df, pred_sec_medians, pred_details = build_comparative_predictions(df_scored_default, sig_key)

        df_p = filter_exchange(pred_all_df, pred_ex)
        df_p = filter_mcap(df_p, pred_mcap)
        if pred_sec != "All Sectors":
            df_p = df_p[df_p["sector"] == pred_sec]
        if pred_search.strip():
            pq = pred_search.strip().lower()
            df_p = df_p[
                df_p["primarySymbol"].fillna("").str.lower().str.contains(pq, regex=False)
                | df_p["nseSymbol"].fillna("").str.lower().str.contains(pq, regex=False)
                | df_p["bseSymbol"].fillna("").str.lower().str.contains(pq, regex=False)
                | df_p["name"].fillna("").str.lower().str.contains(pq, regex=False)
                | df_p["sector"].fillna("").str.lower().str.contains(pq, regex=False)
            ]

        if pred_act == "Buy + Strong Buy (Predicted Winners)":
            df_p = df_p[df_p["predAction"].isin(["STRONG BUY", "BUY"])]
        elif pred_act == "Strong Buy Candidates Only":
            df_p = df_p[df_p["predAction"] == "STRONG BUY"]
        elif pred_act == "Hold / Neutral Monitor":
            df_p = df_p[df_p["predAction"] == "HOLD"]
        elif pred_act == "Sell + Strong Sell (Exit Candidates)":
            df_p = df_p[df_p["predAction"].isin(["SELL", "STRONG SELL"])]
        elif pred_act == "Strong Sell Alerts Only":
            df_p = df_p[df_p["predAction"] == "STRONG SELL"]

        if pred_min_beats is not None:
            df_p = df_p[df_p["secBeats"] >= pred_min_beats]
        if pred_max_pledge is not None:
            df_p = df_p[df_p["promoterPledgedOfHoldingPct"].notna() & (df_p["promoterPledgedOfHoldingPct"] <= pred_max_pledge)]
        if pred_min_inst is not None:
            df_p = df_p[df_p["instChange3MPct"].notna() & (df_p["instChange3MPct"] >= pred_min_inst)]
        if pred_min_roce is not None:
            df_p = df_p[df_p["roce"].notna() & (df_p["roce"] >= pred_min_roce)]
        if pred_p_min is not None:
            df_p = df_p[df_p["price"].notna() & (df_p["price"] >= pred_p_min)]
        if pred_p_max is not None:
            df_p = df_p[df_p["price"].notna() & (df_p["price"] <= pred_p_max)]

        df_p_sorted = df_p.sort_values(["predScore", "sectorBeatPct", "marketCapCr"], ascending=[False, False, False], na_position="last")
        p_buy_cnt = int(df_p_sorted["predAction"].isin(["STRONG BUY", "BUY"]).sum())
        p_hold_cnt = int((df_p_sorted["predAction"] == "HOLD").sum())
        p_sell_cnt = int(df_p_sorted["predAction"].isin(["SELL", "STRONG SELL"]).sum())
        p_valid_beat = df_p_sorted[df_p_sorted["secTotal"] > 0]["sectorBeatPct"]
        p_avg_beat = int(round(float(p_valid_beat.mean()))) if not p_valid_beat.empty else 0

        pk1, pk2, pk3, pk4, pk5 = st.columns(5)
        pk1.metric("Evaluated Stocks", f"{len(df_p_sorted):,}", "Using 15+ fundamental & flow metrics")
        pk2.metric("Predicted BUY Candidates", f"{p_buy_cnt:,}", "Strong Buy + Buy · Beats peers")
        pk3.metric("Hold / Watch Stance", f"{p_hold_cnt:,}", "Mixed indicators")
        pk4.metric("Predicted SELL / Exit", f"{p_sell_cnt:,}", "Weak ROCE, pricey val, debt or pledge")
        pk5.metric("Avg Sector-Beat Rate", f"{p_avg_beat}%", "Metrics outperforming sector median")

        if df_p_sorted.empty:
            st.info("No predictions match your current filters. Click Reset in the left sidebar.")
        else:
            pick_opts = df_p_sorted.apply(
                lambda r: f"{r['primarySymbol']} — {r['name']} ({r['predAction']} · {int(r['predScore'])}/100)", axis=1
            ).tolist()
            pick_ids = df_p_sorted["id"].tolist()

            buys_sub = df_p_sorted[df_p_sorted["predAction"].isin(["STRONG BUY", "BUY"])]
            sells_sub = df_p_sorted[df_p_sorted["predAction"].isin(["SELL", "STRONG SELL"])].sort_values(["predScore", "failCount"], ascending=[True, False])
            top_buy_id = buys_sub.iloc[0]["id"] if not buys_sub.empty else pick_ids[0]
            top_sell_id = sells_sub.iloc[0]["id"] if not sells_sub.empty else pick_ids[-1]

            if st.session_state.get("pred_focus_id") not in pick_ids:
                st.session_state["pred_focus_id"] = top_buy_id

            def _set_focus_id(fid: str) -> None:
                st.session_state["pred_focus_id"] = fid
                for idx_i, pid in enumerate(pick_ids):
                    if pid == fid:
                        st.session_state["pred_pick_idx"] = idx_i
                        break

            def _on_pick_change() -> None:
                i = st.session_state.get("pred_pick_idx", 0)
                if 0 <= i < len(pick_ids):
                    st.session_state["pred_focus_id"] = pick_ids[i]

            cur_focus_idx = pick_ids.index(st.session_state["pred_focus_id"]) if st.session_state.get("pred_focus_id") in pick_ids else 0
            st.session_state.setdefault("pred_pick_idx", cur_focus_idx)
            if st.session_state["pred_pick_idx"] != cur_focus_idx:
                st.session_state["pred_pick_idx"] = cur_focus_idx

            sel_c1, sel_c2, sel_c3, sel_c4 = st.columns([2.8, 1.8, 0.9, 0.9])
            sel_c1.selectbox(
                "Inspect Stock A (Comparative Rationale)",
                range(len(pick_opts)),
                key="pred_pick_idx",
                format_func=lambda i: pick_opts[i],
                on_change=_on_pick_change,
            )
            peer_choices = ["Auto: #1 Sector Top Peer"] + sorted([str(s) for s in pred_all_df["primarySymbol"].dropna().unique()])
            peer_pick = sel_c2.selectbox("Compare vs Peer Stock B", peer_choices, key="pred_peer_b")
            sel_c3.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
            sel_c3.button("🏆 Top Buy", use_container_width=True, on_click=_set_focus_id, args=(top_buy_id,))
            sel_c4.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
            sel_c4.button("⚠️ Top Sell", use_container_width=True, on_click=_set_focus_id, args=(top_sell_id,))

            stock_a = pred_details[pick_ids[st.session_state["pred_pick_idx"]]]
            stock_b = None
            if peer_pick != "Auto: #1 Sector Top Peer":
                m_b = pred_all_df[pred_all_df["primarySymbol"] == peer_pick]
                if not m_b.empty:
                    stock_b = pred_details.get(m_b.iloc[0]["id"])
            if stock_b is None or stock_b["id"] == stock_a["id"]:
                peers_same = pred_all_df[
                    (pred_all_df["sector"] == stock_a["sector"])
                    & (pred_all_df["id"] != stock_a["id"])
                    & (pred_all_df["marketCapCr"].fillna(0) >= 500)
                ].sort_values("predScore", ascending=False)
                if not peers_same.empty:
                    stock_b = pred_details.get(peers_same.iloc[0]["id"])

            st.subheader(
                f"{stock_a['symbol']} — {stock_a['name']} · {stock_a['predAction']} ({stock_a['predScore']}/100)"
            )
            chg_txt = f"{stock_a['changePct']:+.2f}%" if stock_a["changePct"] is not None else "—"
            st.caption(
                f"Sector Rank: **#{stock_a['sectorRank']} of {stock_a['sectorCount']} in {stock_a['sector']}** · "
                f"Beats **{stock_a['secBeats']}/{stock_a['secTotal']}** Sector Medians · "
                f"Live Price: **{_fnum(stock_a['price'], prefix='₹')}** ({chg_txt}) · "
                f"MCap: **{fmt_cr(stock_a['marketCapCr'])}** · Pass **{stock_a['passCount']}** / Warn **{stock_a['warnCount']}** / Fail **{stock_a['failCount']}**"
            )

            rb1, rb2 = st.columns(2)
            with rb1:
                buy_li = "".join(f"<li>{html.escape(x)}</li>" for x in stock_a["buyReasons"][:5])
                st.markdown(
                    f"<div class='sig-card-box' style='border-left:3px solid #10b981;'>"
                    f"<strong>✅ Why Buy / Comparative Bullish Strengths</strong>"
                    f"<ul style='margin:6px 0 0;padding-left:18px;font-size:12.5px;color:#cbd5e1;'>{buy_li}</ul></div>",
                    unsafe_allow_html=True,
                )
            with rb2:
                sell_li = "".join(f"<li>{html.escape(x)}</li>" for x in stock_a["sellReasons"][:5])
                st.markdown(
                    f"<div class='sig-card-box' style='border-left:3px solid #ef4444;'>"
                    f"<strong>⚠️ Why Sell / Comparative Risks &amp; Weaknesses</strong>"
                    f"<ul style='margin:6px 0 0;padding-left:18px;font-size:12.5px;color:#cbd5e1;'>{sell_li}</ul></div>",
                    unsafe_allow_html=True,
                )

            b_map = {c["key"]: c for c in stock_b["checks"]} if stock_b else {}
            b_col_lbl = f"{stock_b['symbol']} ({'Compare B' if peer_pick != 'Auto: #1 Sector Top Peer' else 'Sector Top Peer'})" if stock_b else "Peer Stock B"
            matrix_rows = [
                {
                    "Dashboard Indicator": "Live Price & 1D Move",
                    f"{stock_a['symbol']} (Stock A)": f"₹{stock_a['price']:,.2f} ({stock_a['changePct']:+.2f}%)" if stock_a["price"] is not None and stock_a["changePct"] is not None else (_fnum(stock_a["price"], prefix="₹")),
                    b_col_lbl: _fnum(stock_b["price"], prefix="₹") if stock_b else "—",
                    "Same-Sector Median": "—",
                    "Ideal Benchmark": "Liquidity & Trend",
                    "Status vs Benchmark": "MARKET",
                    "Comparative Interpretation": "Current traded NSE/BSE price anchor for valuation multiples.",
                },
                {
                    "Dashboard Indicator": "Market Cap Tier",
                    f"{stock_a['symbol']} (Stock A)": fmt_cr(stock_a["marketCapCr"]),
                    b_col_lbl: fmt_cr(stock_b["marketCapCr"]) if stock_b else "—",
                    "Same-Sector Median": "≥ ₹500 Cr",
                    "Ideal Benchmark": "≥ ₹500 Cr Liquid",
                    "Status vs Benchmark": "✅ INVESTABLE" if (stock_a["marketCapCr"] or 0) >= 500 else "⚠️ SMALL/MICRO",
                    "Comparative Interpretation": "Institutional liquidity tier supports clean entry/exit." if (stock_a["marketCapCr"] or 0) >= 500 else "Small/Micro-cap size requires strict liquidity caution.",
                },
            ]
            for chk in stock_a["checks"]:
                b_chk = b_map.get(chk["key"])
                st_lbl = (
                    "✅ PASS · BEATS SEC" if (chk["status"] == "PASS" and chk["beatsSector"])
                    else ("✅ PASS" if chk["status"] == "PASS" else ("🔴 FAIL / SELL RISK" if chk["status"] == "FAIL" else ("⚪ N/A" if chk["status"] == "NA" else "🟡 NEUTRAL / WATCH")))
                )
                matrix_rows.append({
                    "Dashboard Indicator": chk["label"],
                    f"{stock_a['symbol']} (Stock A)": chk["valTxt"],
                    b_col_lbl: b_chk["valTxt"] if b_chk else "—",
                    "Same-Sector Median": chk["medTxt"],
                    "Ideal Benchmark": chk["benchText"],
                    "Status vs Benchmark": st_lbl,
                    "Comparative Interpretation": chk["note"],
                })
            st.dataframe(pd.DataFrame(matrix_rows), use_container_width=True, height=440, hide_index=True)

            sp_l, sp_r = st.columns(2)
            with sp_l:
                st.subheader("🟢 Top Predicted BUY Stocks")
                for _, rr in buys_sub.head(5).iterrows():
                    st.markdown(
                        f"<div class='sig-card-box' style='border-left:3px solid #10b981;'>"
                        f"<div style='display:flex;justify-content:space-between;'><strong>{html.escape(rr['primarySymbol'])} — {html.escape(rr['name'])}</strong>"
                        f"<span class='pill-buy'>{html.escape(rr['predAction'])} ({int(rr['predScore'])}/100)</span></div>"
                        f"<div style='font-size:12px;color:#94a3b8;margin-top:4px;'>#{int(rr['sectorRank'])} {html.escape(rr['sector'])} · "
                        f"Price {_fnum(rr['price'], prefix='₹')} · Beat {int(rr['secBeats'])}/{int(rr['secTotal'])} Sec · Pass {int(rr['passCount'])} / Fail {int(rr['failCount'])}</div>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
            with sp_r:
                st.subheader("🔴 Top Predicted SELL / Exit Alerts")
                for _, rr in sells_sub.head(5).iterrows():
                    st.markdown(
                        f"<div class='sig-card-box' style='border-left:3px solid #ef4444;'>"
                        f"<div style='display:flex;justify-content:space-between;'><strong>{html.escape(rr['primarySymbol'])} — {html.escape(rr['name'])}</strong>"
                        f"<span class='pill-sell'>{html.escape(rr['predAction'])} ({int(rr['predScore'])}/100)</span></div>"
                        f"<div style='font-size:12px;color:#94a3b8;margin-top:4px;'>#{int(rr['sectorRank'])} {html.escape(rr['sector'])} · "
                        f"Price {_fnum(rr['price'], prefix='₹')} · Beat {int(rr['secBeats'])}/{int(rr['secTotal'])} Sec · Pass {int(rr['passCount'])} / Fail {int(rr['failCount'])}</div>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )

            pt1, pt2 = st.columns([4.5, 1.4])
            pt1.subheader(f"All Companies Buy / Sell Prediction Ranking ({len(df_p_sorted):,})")
            export_pred_cols = ["primarySymbol", "name", "sector", "predAction", "predScore", "sectorRank", "secBeats", "secTotal", "sectorBeatPct", "passCount", "failCount", "price", "roce", "peRatio", "debtToEquity", "instChange3MPct", "promoterPledgedOfHoldingPct", "summaryText"]
            pt2.download_button(
                "⬇ Export Predictions CSV",
                data=df_p_sorted[export_pred_cols].to_csv(index=False).encode("utf-8"),
                file_name=f"india_comparative_predictions_{len(df_p_sorted)}.csv",
                mime="text/csv",
                use_container_width=True,
            )
            st.dataframe(
                df_p_sorted[export_pred_cols],
                use_container_width=True,
                height=520,
                hide_index=True,
                column_config={
                    "primarySymbol": "Symbol",
                    "name": "Company",
                    "sector": "Sector",
                    "predAction": "Prediction",
                    "predScore": st.column_config.ProgressColumn("Pred Score", min_value=0, max_value=100, format="%d"),
                    "sectorRank": "Sec Rank",
                    "secBeats": "Sec Beats",
                    "secTotal": "Sec Total",
                    "sectorBeatPct": st.column_config.NumberColumn("Beat %", format="%d%%"),
                    "passCount": "Pass",
                    "failCount": "Fail",
                    "price": st.column_config.NumberColumn("Price (₹)", format="₹%.2f"),
                    "roce": st.column_config.NumberColumn("ROCE %", format="%.1f%%"),
                    "peRatio": st.column_config.NumberColumn("P/E", format="%.1f"),
                    "debtToEquity": st.column_config.NumberColumn("D/E", format="%.2f"),
                    "instChange3MPct": st.column_config.NumberColumn("FII+DII 3M Δ", format="%.2f%%"),
                    "promoterPledgedOfHoldingPct": st.column_config.NumberColumn("Pledge %", format="%.1f%%"),
                    "summaryText": "Comparative Buy / Sell Summary",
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
    # VIEW: FUNDAMENTAL STUDY MATERIAL (HISTORY, GLOSSARY, BEGINNER -> PRO)
    # =========================================================================
    elif view == "learn":
        done_set = set(st.session_state.get("learn_done") or [])
        q_learn = str(learn_search or "").strip().lower()
        total_mods = len(LEARN_CURRICULUM)
        done_cnt = len(done_set)
        pct_done = int(round((done_cnt / total_mods) * 100)) if total_mods else 0

        def _filter_track(lvl_key: str) -> List[Dict[str, Any]]:
            out = []
            for m in LEARN_CURRICULUM:
                if m["level"] != lvl_key:
                    continue
                if learn_focus != "ALL" and m["focus"] != learn_focus:
                    continue
                if learn_hide_done and m["id"] in done_set:
                    continue
                if q_learn:
                    hay = f"{m['title']} {m['tag']} {m['concept']} {m['formula']} {m.get('realLife', '')} {m['example']} {m['watchout']}".lower()
                    if q_learn not in hay:
                        continue
                out.append(m)
            return out

        lvl_order = ["history", "glossary", "beginner", "intermediate", "advanced", "pro"]
        lvl_tabs_text = {
            "history": "🏛️ History & Indices",
            "glossary": "📖 Basic Terminology",
            "beginner": "🌱 1. Beginner",
            "intermediate": "📈 2. Intermediate",
            "advanced": "🏦 3. Advanced",
            "pro": "🎯 4. Pro",
        }
        track_lists = {lv: _filter_track(lv) for lv in lvl_order}
        total_matching = sum(len(v) for v in track_lists.values())

        lk1, lk2, lk3, lk4 = st.columns(4)
        lk1.metric("Total Curriculum", f"{total_mods}", "6 sections (History → Pro)")
        lk2.metric("Matching Modules & Terms", f"{total_matching}", f"Across {sum(1 for v in track_lists.values() if v)} active sections")
        lk3.metric("Study Progress", f"{done_cnt} / {total_mods}", f"{pct_done}% curriculum completed")
        lk4.metric("Live Practice Universe", f"{len(df_raw):,}", "NSE & BSE companies ready to screen")

        sub_tabs = st.tabs([f"{lvl_tabs_text[lv]} ({len(track_lists[lv])})" for lv in lvl_order])
        for tab_obj, lv in zip(sub_tabs, lvl_order):
            with tab_obj:
                tmeta = LEARN_TRACK_META[lv]
                st.markdown(f"#### {tmeta['bannerTitle']}")
                st.caption(tmeta["bannerDesc"])
                items = track_lists[lv]
                if not items:
                    st.info("No modules match your current search or filter in this section. Click Reset in the left sidebar.")
                    continue
                col_l, col_r = st.columns(2)
                for idx, m in enumerate(items):
                    target_col = col_l if idx % 2 == 0 else col_r
                    is_done = m["id"] in done_set
                    with target_col:
                        life_block = ""
                        if m.get("realLife"):
                            life_esc = html.escape(m["realLife"])
                            life_block = (
                                "<div style='background:rgba(59,130,246,0.08);border:1px solid #25344d;border-left:3px solid #3b82f6;border-radius:8px;padding:8px 10px;font-size:12px;line-height:1.45;margin-bottom:7px;'>"
                                "<strong>🏡 Real-Life Practical Example:</strong> " + life_esc + "</div>"
                            )
                        lvl_lbl = html.escape(tmeta["label"])
                        tag_esc = html.escape(m["tag"])
                        tit_esc = html.escape(m["title"])
                        con_esc = html.escape(m["concept"])
                        frm_esc = html.escape(m["formula"])
                        ex_esc = html.escape(m["example"])
                        wch_esc = html.escape(m["watchout"])
                        status_pill = "<span class='pill-buy'>✓ Studied</span>" if is_done else "<span style='font-size:11px;color:#8ea3c2;'>Module</span>"
                        border_style = "border-left:3px solid #10b981;" if is_done else ""
                        card_html = (
                            f"<div class='sig-card-box' style='{border_style}'>"
                            f"<div style='display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:6px;'>"
                            f"<div><span class='pill-hold'>{lvl_lbl}</span> "
                            f"<span class='pill-hold' style='background:rgba(16,185,129,0.16);color:#34d399;'>{tag_esc}</span></div>"
                            f"{status_pill}"
                            f"</div>"
                            f"<div style='font-size:14.5px;font-weight:800;color:#f8fafc;margin-bottom:6px;'>{tit_esc}</div>"
                            f"<div style='font-size:12.5px;color:#cbd5e1;line-height:1.48;margin-bottom:8px;'>{con_esc}</div>"
                            f"<div style='background:#182336;border:1px solid #25344d;border-left:3px solid #10b981;border-radius:8px;padding:8px 10px;font-size:12px;line-height:1.45;margin-bottom:7px;'><strong>📐 Formula / Rule:</strong> {frm_esc}</div>"
                            f"{life_block}"
                            f"<div style='background:#182336;border:1px solid #25344d;border-radius:8px;padding:8px 10px;font-size:12px;line-height:1.45;margin-bottom:7px;'><strong>🇮🇳 India Benchmark &amp; Example:</strong> {ex_esc}</div>"
                            f"<div style='background:#182336;border:1px solid #25344d;border-left:3px solid #f59e0b;border-radius:8px;padding:8px 10px;font-size:12px;line-height:1.45;'><strong>⚠️ Red Flag / Watchout:</strong> {wch_esc}</div>"
                            f"</div>"
                        )
                        st.markdown(card_html, unsafe_allow_html=True)
                        b1, b2 = st.columns(2)
                        b1.button(
                            "✓ Completed (Undo)" if is_done else "✓ Mark as Studied",
                            key=f"learn_tgl_{m['id']}",
                            type="secondary" if is_done else "primary",
                            use_container_width=True,
                            on_click=_toggle_learn_done_cb,
                            args=(m["id"],),
                        )
                        b2.button(
                            f"🔍 {m['practiceLabel']} →",
                            key=f"learn_prc_{m['id']}",
                            use_container_width=True,
                            on_click=_jump_to_practice_cb,
                            args=(m["practiceView"], m.get("practicePreset")),
                        )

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
