"""Multi-source NSE, BSE, TradingView, Tickertape, Screener & Yahoo Finance extractor."""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import pandas as pd
import requests
from bs4 import BeautifulSoup

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
IST = timezone(timedelta(hours=5, minutes=30))

CSV_COLS = [
    "primarySymbol", "name", "isin", "exchange", "nseSymbol", "bseCode", "bseSymbol",
    "bseGroup", "sector", "industry", "price", "changePct", "marketCapCr", "eps",
    "revenueGrowth1Y", "revenueGrowth5Y", "netProfitGrowth1Y", "epsGrowth1Y",
    "roe", "roce", "roic", "debtToEquity", "opmEbitdaPct", "opmEbitPct",
    "netProfitMarginPct", "peRatio", "pbRatio", "bookValuePerShare",
    "freeCashFlowCr", "operatingCashFlowCr", "capexCr", "promoterHoldingPct",
    "promoterChange3MPct", "promoterChange6MPct", "promoterPledgedOfHoldingPct", "promoterPledgedTotalPct",
    "fiiHoldingPct", "fiiChange3MPct", "fiiChange6MPct", "diiHoldingPct", "diiChange3MPct", "diiChange6MPct",
    "instChange3MPct", "instChange6MPct", "mfHoldingPct", "mfChange3MPct", "mfChange6MPct",
    "insuranceHoldingPct", "retailHoldingPct", "dividendYieldPct", "volume", "turnoverCr",
]


def _num(val: Any, decimals: Optional[int] = None) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        if pd.isna(f):
            return None
        return round(f, decimals) if decimals is not None else f
    except (TypeError, ValueError):
        return None


def _norm_name(name: str) -> str:
    if not name:
        return ""
    s = name.upper().replace("&", " AND ")
    s = re.sub(r"\b(LIMITED|LTD|PVT|PRIVATE|INDIA|THE|CORP|CORPORATION|CO|INC|PLC)\b", " ", s)
    return re.sub(r"[^A-Z0-9]", "", s)


def _is_non_equity(name: str, series: str = "") -> bool:
    if series:
        s = series.strip().upper()
        if s in {"GB", "GS", "SG", "DR"}:
            return True
        if len(s) == 2 and s.startswith("N"):
            return True
    if name:
        u = name.upper()
        if re.search(r"(\bETF\b|GOLD BOND|GOLDBONDS|MUTUAL FUND|NIFTY 50|NIFTY50|SENSEX|BEES\b|SOVEREIGN GOLD|\bREIT\b|\bINVIT\b)", u):
            if "BEESTON" not in u:
                return True
    return False


def _ensure_rec(by_key: Dict[str, Dict[str, Any]], key: str) -> Dict[str, Any]:
    if key not in by_key:
        by_key[key] = {col: None for col in CSV_COLS}
        by_key[key]["id"] = key
        by_key[key]["sources"] = []
    return by_key[key]


def _set_if_null(rec: Dict[str, Any], field: str, val: Any) -> None:
    if val is None:
        return
    if isinstance(val, str) and not val.strip():
        return
    cur = rec.get(field)
    if cur is None or (isinstance(cur, str) and not cur.strip()):
        rec[field] = val


def extract_all(out_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Extract NSE, BSE, TradingView & Tickertape datasets into companies_master.csv & metadata.json."""
    if out_dir is None:
        out_dir = Path(__file__).resolve().parent / "data"
    out_dir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update({"User-Agent": UA})

    by_key: Dict[str, Dict[str, Any]] = {}
    nse_sym_map: Dict[str, str] = {}
    bse_sym_map: Dict[str, str] = {}
    bse_code_map: Dict[str, str] = {}
    norm_name_map: Dict[str, str] = {}
    logs: List[str] = []

    nse_bhav_date: Optional[str] = None
    bse_bhav_date: Optional[str] = None

    # 1. NSE EQUITY_L.csv
    try:
        r = session.get("https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv", timeout=25)
        r.raise_for_status()
        reader = csv.DictReader(io.StringIO(r.text))
        reader.fieldnames = [h.strip() for h in (reader.fieldnames or [])]
        cnt = 0
        for row in reader:
            isin = (row.get("ISIN NUMBER") or "").strip()
            if not isin.startswith("INE"):
                continue
            sym = (row.get("SYMBOL") or "").strip()
            name = (row.get("NAME OF COMPANY") or "").strip()
            series = (row.get("SERIES") or "").strip()
            if _is_non_equity(name, series):
                continue
            rec = _ensure_rec(by_key, isin)
            rec["isin"] = isin
            rec["nseSymbol"] = sym
            rec["primarySymbol"] = sym
            rec["name"] = name
            if sym:
                nse_sym_map[sym.upper()] = isin
            nn = _norm_name(name)
            if nn and nn not in norm_name_map:
                norm_name_map[nn] = isin
            cnt += 1
        logs.append(f"NSE EQUITY_L loaded: {cnt}")
    except Exception as exc:
        logs.append(f"NSE EQUITY_L error: {exc}")

    # 2. NSE Latest UDiFF BhavCopy
    now_ist = datetime.now(IST)
    for d in range(10):
        dt = now_ist - timedelta(days=d)
        if dt.weekday() >= 5:
            continue
        ds = dt.strftime("%Y%m%d")
        url = f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ds}_F_0000.csv.zip"
        try:
            r = session.get(url, timeout=25)
            if r.status_code != 200:
                continue
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                csv_name = zf.namelist()[0]
                text = zf.read(csv_name).decode("utf-8", errors="replace")
            cnt = 0
            for row in csv.DictReader(io.StringIO(text)):
                isin = (row.get("ISIN") or "").strip()
                if not isin.startswith("INE"):
                    continue
                sym = (row.get("TckrSymb") or "").strip()
                series = (row.get("SctySrs") or "").strip()
                name = (row.get("FinInstrmNm") or "").strip()
                if _is_non_equity(name, series):
                    continue
                rec = _ensure_rec(by_key, isin)
                rec["isin"] = isin
                _set_if_null(rec, "nseSymbol", sym)
                _set_if_null(rec, "primarySymbol", sym)
                _set_if_null(rec, "name", name)
                cls = _num(row.get("ClsPric"), 2)
                prev = _num(row.get("PrvsClsgPric"), 2)
                vol = _num(row.get("TtlTradgVol"), 0)
                val = _num(row.get("TtlTrfVal"))
                if cls is not None:
                    rec["price"] = cls
                if cls is not None and prev is not None and prev > 0:
                    rec["changePct"] = round((cls - prev) / prev * 100.0, 2)
                if vol is not None:
                    rec["volume"] = vol
                if val is not None:
                    rec["turnoverCr"] = round(val / 1e7, 2)
                if sym:
                    nse_sym_map[sym.upper()] = isin
                nn = _norm_name(name)
                if nn and nn not in norm_name_map:
                    norm_name_map[nn] = isin
                cnt += 1
            nse_bhav_date = dt.strftime("%Y-%m-%d")
            logs.append(f"NSE BhavCopy ({nse_bhav_date}) loaded: {cnt}")
            break
        except Exception:
            continue

    # 3. BSE Latest UDiFF BhavCopy
    for d in range(10):
        dt = now_ist - timedelta(days=d)
        if dt.weekday() >= 5:
            continue
        ds = dt.strftime("%Y%m%d")
        url = f"https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{ds}_F_0000.CSV"
        try:
            r = session.get(url, headers={"Referer": "https://www.bseindia.com/"}, timeout=25)
            if r.status_code != 200 or "FinInstrmId" not in r.text:
                continue
            cnt = 0
            for row in csv.DictReader(io.StringIO(r.text)):
                isin = (row.get("ISIN") or "").strip()
                inst_tp = (row.get("FinInstrmTp") or "").strip()
                bse_grp = (row.get("SctySrs") or "").strip()
                name = (row.get("FinInstrmNm") or "").strip()
                if not isin.startswith("INE") or inst_tp != "STK" or _is_non_equity(name, bse_grp):
                    continue
                bse_code = (row.get("FinInstrmId") or "").strip()
                bse_sym = (row.get("TckrSymb") or "").strip()
                rec = _ensure_rec(by_key, isin)
                rec["isin"] = isin
                rec["bseCode"] = bse_code
                rec["bseSymbol"] = bse_sym
                rec["bseGroup"] = bse_grp
                _set_if_null(rec, "primarySymbol", bse_sym or bse_code)
                _set_if_null(rec, "name", name)
                cls = _num(row.get("ClsPric"), 2)
                prev = _num(row.get("PrvsClsgPric"), 2)
                vol = _num(row.get("TtlTradgVol"), 0)
                val = _num(row.get("TtlTrfVal"))
                if rec["price"] is None and cls is not None:
                    rec["price"] = cls
                if rec["changePct"] is None and cls is not None and prev is not None and prev > 0:
                    rec["changePct"] = round((cls - prev) / prev * 100.0, 2)
                if rec["volume"] is None and vol is not None:
                    rec["volume"] = vol
                if rec["turnoverCr"] is None and val is not None:
                    rec["turnoverCr"] = round(val / 1e7, 2)
                if bse_sym:
                    bse_sym_map[bse_sym.upper()] = isin
                if bse_code:
                    bse_code_map[bse_code] = isin
                nn = _norm_name(name)
                if nn and nn not in norm_name_map:
                    norm_name_map[nn] = isin
                cnt += 1
            bse_bhav_date = dt.strftime("%Y-%m-%d")
            logs.append(f"BSE BhavCopy ({bse_bhav_date}) loaded: {cnt}")
            break
        except Exception:
            continue

    # 4. TradingView India Scanner
    tv_cols = [
        "name", "description", "exchange", "sector", "industry", "close", "change",
        "volume", "market_cap_basic", "earnings_per_share_basic_ttm",
        "total_revenue_yoy_growth_ttm", "total_revenue_yoy_growth_fy",
        "net_income_yoy_growth_ttm", "net_income_yoy_growth_fy",
        "return_on_equity", "return_on_invested_capital", "debt_to_equity",
        "operating_margin", "price_earnings_ttm", "price_book_ratio",
        "free_cash_flow_ttm", "free_cash_flow_fy",
    ]
    for ex in ("NSE", "BSE"):
        try:
            payload = {
                "filter": [
                    {"left": "exchange", "operation": "equal", "right": ex},
                    {"left": "type", "operation": "in_range", "right": ["stock", "dr"]},
                ],
                "options": {"lang": "en"},
                "markets": ["india"],
                "columns": tv_cols,
                "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
                "range": [0, 5000 if ex == "NSE" else 6500],
            }
            r = session.post("https://scanner.tradingview.com/india/scan", json=payload, timeout=30)
            r.raise_for_status()
            cnt = 0
            matched = 0
            for item in r.json().get("data", []):
                d = item.get("d", [])
                sym = (d[0] or "").strip() if d[0] else ""
                desc = (d[1] or "").strip() if d[1] else ""
                if not sym or _is_non_equity(desc):
                    continue
                cnt += 1
                u_sym = sym.upper()
                key = None
                if ex == "NSE" and u_sym in nse_sym_map:
                    key = nse_sym_map[u_sym]
                elif ex == "BSE" and u_sym in bse_sym_map:
                    key = bse_sym_map[u_sym]
                elif ex == "BSE" and sym in bse_code_map:
                    key = bse_code_map[sym]
                else:
                    nn = _norm_name(desc)
                    if nn in norm_name_map:
                        key = norm_name_map[nn]

                if key is None:
                    key = f"TV:{ex}:{sym}"
                else:
                    matched += 1

                rec = _ensure_rec(by_key, key)
                if ex == "NSE":
                    _set_if_null(rec, "nseSymbol", sym)
                    nse_sym_map[u_sym] = key
                else:
                    _set_if_null(rec, "bseSymbol", sym)
                    bse_sym_map[u_sym] = key
                _set_if_null(rec, "primarySymbol", sym)
                if rec["name"] is None or (len(str(rec["name"])) <= 30 and len(desc) > len(str(rec["name"]))):
                    if desc:
                        rec["name"] = desc
                _set_if_null(rec, "sector", d[3])
                _set_if_null(rec, "industry", d[4])
                _set_if_null(rec, "price", _num(d[5], 2))
                _set_if_null(rec, "changePct", _num(d[6], 2))
                _set_if_null(rec, "volume", _num(d[7], 0))
                mcap_inr = _num(d[8])
                if mcap_inr is not None:
                    _set_if_null(rec, "marketCapCr", round(mcap_inr / 1e7, 2))
                _set_if_null(rec, "eps", _num(d[9], 2))
                _set_if_null(rec, "revenueGrowth1Y", _num(d[10], 2) if d[10] is not None else _num(d[11], 2))
                pat_gr = _num(d[12], 2) if d[12] is not None else _num(d[13], 2)
                if pat_gr is not None:
                    rec["netProfitGrowth1Y"] = pat_gr
                _set_if_null(rec, "roe", _num(d[14], 2))
                roic = _num(d[15], 2)
                if roic is not None:
                    rec["roic"] = roic
                _set_if_null(rec, "debtToEquity", _num(d[16], 2))
                opm_ebit = _num(d[17], 2)
                if opm_ebit is not None:
                    rec["opmEbitPct"] = opm_ebit
                _set_if_null(rec, "peRatio", _num(d[18], 2))
                _set_if_null(rec, "pbRatio", _num(d[19], 2))
                fcf_inr = _num(d[20]) if d[20] is not None else _num(d[21])
                if fcf_inr is not None:
                    _set_if_null(rec, "freeCashFlowCr", round(fcf_inr / 1e7, 2))
                nn2 = _norm_name(desc)
                if nn2 and nn2 not in norm_name_map:
                    norm_name_map[nn2] = key
            logs.append(f"TradingView {ex} loaded: {cnt} (matched: {matched})")
        except Exception as exc:
            logs.append(f"TradingView {ex} error: {exc}")

    # 5. Tickertape Screener API
    tt_fields = [
        "subindustry", "mrktCapf", "lastPrice", "incEps", "rvng", "5YrevChg",
        "epsg", "ebitg", "roe", "roce", "dbtEqt", "aopm", "pftMrg", "apef",
        "ttmPe", "pbr", "bookValue", "cafFcf", "cafCfoa", "cafCexp", "strown",
        "strown3", "chPromHldng6M", "promShrPled", "forInstHldng", "forInstHldng3M",
        "forInstHldng6M", "domInstHldng", "domInstHldng3M", "domInstHldng6M",
        "instown", "instown3", "chMutHldng6M", "insHolding", "retailHolding",
        "divDps", "expenseRatio",
    ]
    try:
        offset, page_size, total_expected = 0, 1000, 10000
        tt_cnt, tt_matched = 0, 0
        while offset < total_expected:
            payload = {
                "match": {},
                "sortBy": "mrktCapf",
                "sortOrder": -1,
                "project": tt_fields,
                "offset": offset,
                "count": page_size,
            }
            r = session.post("https://api.tickertape.in/screener/query", json=payload, timeout=30)
            r.raise_for_status()
            data_obj = r.json().get("data", {})
            total_expected = int(data_obj.get("stats", {}).get("count", 0))
            results = data_obj.get("results", [])
            if not results:
                break
            for item in results:
                stock = item.get("stock", {})
                info = stock.get("info", {})
                ar = stock.get("advancedRatios", {})
                if ar.get("expenseRatio") is not None:
                    continue
                ticker = (info.get("ticker") or "").strip()
                name = (info.get("name") or "").strip()
                sector = (info.get("sector") or "").strip()
                if _is_non_equity(name):
                    continue
                tt_cnt += 1
                u_t = ticker.upper()
                key = None
                if u_t in nse_sym_map:
                    key = nse_sym_map[u_t]
                elif u_t in bse_sym_map:
                    key = bse_sym_map[u_t]
                elif ticker in bse_code_map:
                    key = bse_code_map[ticker]
                else:
                    nn = _norm_name(name)
                    if nn in norm_name_map:
                        key = norm_name_map[nn]
                if key is None:
                    continue
                tt_matched += 1
                rec = by_key[key]
                if name and (rec["name"] is None or (len(str(rec["name"])) == 30 and len(name) > 30)):
                    rec["name"] = name
                if sector:
                    rec["sector"] = sector
                if ar.get("subindustry"):
                    rec["industry"] = str(ar["subindustry"])
                _set_if_null(rec, "price", _num(ar.get("lastPrice"), 2))
                for src_k, dst_k in [
                    ("mrktCapf", "marketCapCr"), ("incEps", "eps"), ("rvng", "revenueGrowth1Y"),
                    ("5YrevChg", "revenueGrowth5Y"), ("epsg", "epsGrowth1Y"), ("roe", "roe"),
                    ("roce", "roce"), ("dbtEqt", "debtToEquity"), ("aopm", "opmEbitdaPct"),
                    ("pftMrg", "netProfitMarginPct"), ("cafFcf", "freeCashFlowCr"),
                    ("cafCfoa", "operatingCashFlowCr"), ("cafCexp", "capexCr"),
                    ("strown3", "promoterChange3MPct"), ("chPromHldng6M", "promoterChange6MPct"),
                    ("forInstHldng", "fiiHoldingPct"), ("forInstHldng3M", "fiiChange3MPct"), ("forInstHldng6M", "fiiChange6MPct"),
                    ("domInstHldng", "diiHoldingPct"), ("domInstHldng3M", "diiChange3MPct"), ("domInstHldng6M", "diiChange6MPct"),
                    ("instown", "mfHoldingPct"), ("instown3", "mfChange3MPct"), ("chMutHldng6M", "mfChange6MPct"),
                    ("insHolding", "insuranceHoldingPct"), ("retailHolding", "retailHoldingPct"), ("divDps", "dividendYieldPct"),
                ]:
                    v = _num(ar.get(src_k), 2)
                    if v is not None:
                        rec[dst_k] = v
                f3, d3 = rec.get("fiiChange3MPct"), rec.get("diiChange3MPct")
                if f3 is not None or d3 is not None:
                    rec["instChange3MPct"] = round((f3 or 0.0) + (d3 or 0.0), 2)
                f6, d6 = rec.get("fiiChange6MPct"), rec.get("diiChange6MPct")
                if f6 is not None or d6 is not None:
                    rec["instChange6MPct"] = round((f6 or 0.0) + (d6 or 0.0), 2)
                if rec["netProfitGrowth1Y"] is None and rec["epsGrowth1Y"] is not None:
                    rec["netProfitGrowth1Y"] = rec["epsGrowth1Y"]
                pe = _num(ar.get("ttmPe"), 2)
                if pe is None:
                    pe = _num(ar.get("apef"), 2)
                if pe is not None:
                    rec["peRatio"] = pe
                pb = _num(ar.get("pbr"), 2)
                if pb is not None:
                    rec["pbRatio"] = pb
                if rec["price"] is not None and rec["pbRatio"] and rec["pbRatio"] > 0:
                    rec["bookValuePerShare"] = round(rec["price"] / rec["pbRatio"], 2)
                prom = _num(ar.get("strown"), 2)
                pled_tot = _num(ar.get("promShrPled"), 2)
                if prom is not None:
                    rec["promoterHoldingPct"] = prom
                if pled_tot is not None:
                    rec["promoterPledgedTotalPct"] = pled_tot
                    if prom and prom > 0:
                        rec["promoterPledgedOfHoldingPct"] = min(100.0, round(pled_tot / prom * 100.0, 2))
                    else:
                        rec["promoterPledgedOfHoldingPct"] = 0.0
            offset += len(results)
        logs.append(f"Tickertape loaded: {tt_cnt}, matched: {tt_matched}")
    except Exception as exc:
        logs.append(f"Tickertape error: {exc}")

    final_rows: List[Dict[str, Any]] = []
    dual_cnt, nse_only, bse_only = 0, 0, 0
    for rec in by_key.values():
        has_nse = bool(rec.get("nseSymbol"))
        has_bse = bool(rec.get("bseCode") or rec.get("bseSymbol"))
        if not has_nse and not has_bse:
            continue
        if has_nse and has_bse:
            rec["exchange"] = "NSE & BSE"
            dual_cnt += 1
        elif has_nse:
            rec["exchange"] = "NSE"
            nse_only += 1
        else:
            rec["exchange"] = "BSE"
            bse_only += 1
        if not rec.get("primarySymbol"):
            rec["primarySymbol"] = rec["nseSymbol"] if has_nse else (rec["bseSymbol"] or rec["bseCode"])
        final_rows.append(rec)

    final_rows.sort(key=lambda r: float(r["marketCapCr"]) if r.get("marketCapCr") is not None else -1.0, reverse=True)

    meta = {
        "generatedAt": now_ist.isoformat(timespec="seconds"),
        "totalCompanies": len(final_rows),
        "dualListedCount": dual_cnt,
        "nseOnlyCount": nse_only,
        "bseOnlyCount": bse_only,
        "nseTotalCount": dual_cnt + nse_only,
        "bseTotalCount": dual_cnt + bse_only,
        "nseBhavCopyDate": nse_bhav_date,
        "bseBhavCopyDate": bse_bhav_date,
        "sources": [
            "NSE India Archives (EQUITY_L.csv & UDiFF BhavCopy)",
            "BSE India (UDiFF Equity BhavCopy)",
            "Tickertape Screener & Holdings API",
            "TradingView India Market Scanner",
            "Screener.in & Yahoo Finance (on-demand deep dive)",
        ],
        "log": "\n".join(logs),
    }

    if len(final_rows) >= 100:
        df_out = pd.DataFrame(final_rows)[CSV_COLS]
        df_out.to_csv(out_dir / "companies_master.csv", index=False, encoding="utf-8")
        (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return meta


def sync_live_prices(out_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Fast-sync live NSE & BSE prices, 1D % change, and volume without clearing fundamentals."""
    if out_dir is None:
        out_dir = Path(__file__).resolve().parent / "data"
    csv_path = out_dir / "companies_master.csv"
    meta_path = out_dir / "metadata.json"
    if not csv_path.exists():
        return {"ok": False, "error": "Master dataset not extracted yet."}

    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    nse_quotes: Dict[str, Dict[str, Optional[float]]] = {}
    bse_quotes: Dict[str, Dict[str, Optional[float]]] = {}
    errors: List[str] = []

    for ex in ("NSE", "BSE"):
        try:
            payload = {
                "filter": [
                    {"left": "exchange", "operation": "equal", "right": ex},
                    {"left": "type", "operation": "in_range", "right": ["stock", "dr"]},
                ],
                "options": {"lang": "en"},
                "markets": ["india"],
                "columns": ["name", "close", "change", "volume"],
                "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
                "range": [0, 5000 if ex == "NSE" else 6500],
            }
            r = session.post("https://scanner.tradingview.com/india/scan", json=payload, timeout=25)
            r.raise_for_status()
            target = nse_quotes if ex == "NSE" else bse_quotes
            for item in r.json().get("data", []):
                d = item.get("d", [])
                if len(d) < 4 or not d[0]:
                    continue
                sym = str(d[0]).strip().upper()
                if not sym:
                    continue
                target[sym] = {
                    "price": _num(d[1], 2),
                    "changePct": _num(d[2], 2),
                    "volume": _num(d[3], 0),
                }
        except Exception as exc:
            errors.append(f"TradingView {ex}: {exc}")

    if not nse_quotes and not bse_quotes:
        return {"ok": False, "error": "; ".join(errors) or "No live quotes retrieved."}

    str_cols = {
        "primarySymbol": str, "name": str, "isin": str, "exchange": str,
        "nseSymbol": str, "bseCode": str, "bseSymbol": str, "bseGroup": str,
        "sector": str, "industry": str,
    }
    df = pd.read_csv(csv_path, dtype=str_cols, encoding="utf-8-sig")
    for col in ("price", "changePct", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    updated = 0
    for idx, row in df.iterrows():
        nse_sym = str(row.get("nseSymbol") or "").strip().upper() if pd.notna(row.get("nseSymbol")) else ""
        bse_sym = str(row.get("bseSymbol") or "").strip().upper() if pd.notna(row.get("bseSymbol")) else ""
        bse_code = str(row.get("bseCode") or "").strip().upper() if pd.notna(row.get("bseCode")) else ""

        q = None
        if nse_sym and nse_sym in nse_quotes:
            q = nse_quotes[nse_sym]
        elif bse_sym and bse_sym in bse_quotes:
            q = bse_quotes[bse_sym]
        elif bse_code and bse_code in bse_quotes:
            q = bse_quotes[bse_code]

        if q is not None:
            updated += 1
            if q["price"] is not None:
                df.at[idx, "price"] = q["price"]
            if q["changePct"] is not None:
                df.at[idx, "changePct"] = q["changePct"]
            if q["volume"] is not None:
                df.at[idx, "volume"] = q["volume"]

    df.to_csv(csv_path, index=False, encoding="utf-8")

    now_str = datetime.now(IST).isoformat(timespec="seconds")
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        meta["livePricesAt"] = now_str
        meta["livePricesUpdated"] = updated
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return {
        "ok": True,
        "updatedCount": updated,
        "nseQuotes": len(nse_quotes),
        "bseQuotes": len(bse_quotes),
        "livePricesAt": now_str,
        "errors": errors,
    }


def _parse_screener_table(soup: BeautifulSoup, section_id: str, last_cols: int = 6) -> Optional[pd.DataFrame]:
    sec = soup.find("section", id=section_id)
    if not sec:
        return None
    tbl = sec.find("table", class_="data-table")
    if not tbl:
        return None
    headers = [th.get_text(" ", strip=True) for th in tbl.select("thead th")]
    if len(headers) <= 1:
        return None
    col_headers = headers[1:][-last_cols:]
    rows = []
    for tr in tbl.select("tbody tr"):
        cells = [td.get_text(" ", strip=True).rstrip("+").strip() for td in tr.find_all("td")]
        if len(cells) > 1 and cells[0]:
            vals = cells[1:][-len(col_headers):]
            rows.append([cells[0]] + vals)
    if not rows:
        return None
    return pd.DataFrame(rows, columns=["Metric"] + col_headers)


def fetch_company_detail(symbol: str, bse_code: str = "") -> Dict[str, Any]:
    """Fetch live Screener.in financials, Tickertape holdings trend, and Yahoo Finance 1Y price chart."""
    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    out: Dict[str, Any] = {
        "screenerUrl": None,
        "growthBoxes": {},
        "profitLoss": None,
        "quarters": None,
        "cashFlows": None,
        "holdings": None,
        "description": None,
        "priceHistory": None,
        "priceSymbol": None,
        "tickertapeSlug": None,
    }

    # 1. Screener.in
    candidates = []
    if symbol:
        enc = quote(symbol, safe="")
        candidates.extend([f"https://www.screener.in/company/{enc}/consolidated/", f"https://www.screener.in/company/{enc}/"])
    if bse_code:
        candidates.extend([f"https://www.screener.in/company/{bse_code}/consolidated/", f"https://www.screener.in/company/{bse_code}/"])

    for url in candidates:
        try:
            r = session.get(url, timeout=12)
            if r.status_code != 200 or "top-ratios" not in r.text:
                continue
            soup = BeautifulSoup(r.text, "lxml")
            pl = _parse_screener_table(soup, "profit-loss", 6)
            if url.endswith("/consolidated/") and (pl is None or pl.empty):
                continue
            out["screenerUrl"] = url
            out["profitLoss"] = pl
            out["quarters"] = _parse_screener_table(soup, "quarters", 6)
            out["cashFlows"] = _parse_screener_table(soup, "cash-flow", 6)
            g_boxes: Dict[str, List[Dict[str, str]]] = {}
            for rt in soup.select("table.ranges-table"):
                th = rt.find("th")
                if not th:
                    continue
                title = th.get_text(" ", strip=True)
                items = []
                for tr in rt.find_all("tr"):
                    tds = tr.find_all("td")
                    if len(tds) == 2:
                        items.append({"period": tds[0].get_text(" ", strip=True).rstrip(":"), "value": tds[1].get_text(" ", strip=True)})
                if items:
                    g_boxes[title] = items
            out["growthBoxes"] = g_boxes
            break
        except Exception:
            continue

    # 2. Tickertape search + info + holdings
    sid = None
    for query in [symbol, bse_code]:
        if not query:
            continue
        try:
            sr = session.get(f"https://api.tickertape.in/search?text={quote(query)}&types=stock", timeout=10)
            stocks = sr.json().get("data", {}).get("stocks", [])
            if stocks:
                sid = stocks[0].get("sid")
                out["tickertapeSlug"] = stocks[0].get("slug")
                break
        except Exception:
            continue

    if sid:
        try:
            ir = session.get(f"https://api.tickertape.in/stocks/info/{sid}", timeout=10)
            out["description"] = ir.json().get("data", {}).get("info", {}).get("description")
        except Exception:
            pass
        try:
            hr = session.get(f"https://api.tickertape.in/stocks/holdings/{sid}", timeout=10)
            h_rows = []
            for pt in hr.json().get("data", []):
                d = pt.get("data", {})
                h_rows.append({
                    "Quarter": str(pt.get("date", ""))[:10],
                    "Promoter %": round(d["pmPctT"], 2) if d.get("pmPctT") is not None else None,
                    "Pledged (% Prom)": round(d["pmPctP"], 2) if d.get("pmPctP") is not None else None,
                    "Pledged (% Total)": round(d["plPctT"], 2) if d.get("plPctT") is not None else None,
                    "FII %": round(d["fiPctT"], 2) if d.get("fiPctT") is not None else None,
                    "DII %": round(d["diPctT"], 2) if d.get("diPctT") is not None else None,
                    "Retail %": round(d["rOthPctT"], 2) if d.get("rOthPctT") is not None else None,
                })
            if h_rows:
                out["holdings"] = pd.DataFrame(h_rows[-8:][::-1])
        except Exception:
            pass

    # 3. Yahoo Finance 1Y Weekly Price
    for yf_sym in [f"{symbol}.NS" if symbol else "", f"{bse_code}.BO" if bse_code else "", f"{symbol}.BO" if symbol else ""]:
        if not yf_sym:
            continue
        try:
            yr = session.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(yf_sym)}?range=1y&interval=1wk", timeout=10)
            res = (yr.json().get("chart", {}).get("result") or [])
            if not res:
                continue
            ts = res[0].get("timestamp", [])
            closes = res[0].get("indicators", {}).get("quote", [{}])[0].get("close", [])
            pts = []
            for t, c in zip(ts, closes):
                if c is not None:
                    pts.append({"Date": datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d"), "Close": round(float(c), 2)})
            if len(pts) > 2:
                out["priceHistory"] = pd.DataFrame(pts)
                out["priceSymbol"] = yf_sym
                break
        except Exception:
            continue

    return out


if __name__ == "__main__":
    meta = extract_all()
    print(json.dumps(meta, indent=2))
