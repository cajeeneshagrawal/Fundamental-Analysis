"""Rules-based 5-pillar fundamental scoring engine for NSE & BSE equities."""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import pandas as pd

STYLE_WEIGHTS: Dict[str, Dict[str, int]] = {
    "balanced": {"eff": 25, "growth": 20, "margin": 20, "balance": 20, "val": 15},
    "quality": {"eff": 34, "growth": 14, "margin": 20, "balance": 24, "val": 8},
    "value": {"eff": 20, "growth": 12, "margin": 20, "balance": 18, "val": 30},
    "growth": {"eff": 20, "growth": 36, "margin": 20, "balance": 14, "val": 10},
}

SIGNAL_RANK: Dict[str, int] = {
    "STRONG BUY": 5,
    "BUY": 4,
    "HOLD": 3,
    "REDUCE": 2,
    "STRONG SELL": 1,
}


def _num(val: object) -> Optional[float]:
    if val is None or pd.isna(val):
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


def _score_band(val: float, bands: List[Tuple[float, float]]) -> float:
    for min_val, pts in bands:
        if val >= min_val:
            return pts
    return bands[-1][1]


def score_row(row: Dict[str, object], style: str = "balanced") -> Dict[str, object]:
    """Compute 0-100 score, Buy/Sell signal, pillar scores, and drivers for one company."""
    w = STYLE_WEIGHTS.get(style, STYLE_WEIGHTS["balanced"])
    is_fin = str(row.get("sector") or "") == "Financials"
    pos: List[str] = []
    neg: List[str] = []

    eps = _num(row.get("eps"))
    rev_gr = _num(row.get("revenueGrowth1Y"))
    pat_gr = _num(row.get("netProfitGrowth1Y"))
    roe = _num(row.get("roe"))
    roce = _num(row.get("roce"))
    de = _num(row.get("debtToEquity"))
    opm = _num(row.get("opmEbitdaPct"))
    pe = _num(row.get("peRatio"))
    pb = _num(row.get("pbRatio"))
    fcf = _num(row.get("freeCashFlowCr"))
    mcap = _num(row.get("marketCapCr"))
    prom = _num(row.get("promoterHoldingPct"))
    pledge = _num(row.get("promoterPledgedOfHoldingPct"))

    core = [eps, rev_gr, pat_gr, roe, roce, de, opm, pe, pb, fcf, prom]
    if sum(1 for x in core if x is not None) < 5:
        return {
            "signalScore": None,
            "signalLabel": None,
            "signalRank": 0,
            "pillarEff": None,
            "pillarGrowth": None,
            "pillarMargin": None,
            "pillarBalance": None,
            "pillarVal": None,
            "drivers": "",
        }

    # 1. Capital Efficiency
    eff_sum, eff_w = 0.0, 0.0
    if roce is not None and not is_fin:
        s = _score_band(roce, [(25, 1.0), (18, 0.82), (12, 0.58), (6, 0.35), (0, 0.15), (-1e9, 0.0)])
        eff_sum += s * 0.55
        eff_w += 0.55
        if roce >= 22:
            pos.append(f"+ High ROCE {roce:.1f}%")
        elif roce < 5:
            neg.append(f"- Weak ROCE {roce:.1f}%")
    if roe is not None:
        s = _score_band(roe, [(22, 1.0), (15, 0.8), (10, 0.55), (5, 0.3), (0, 0.15), (-1e9, 0.0)])
        wt = 1.0 if is_fin else 0.45
        eff_sum += s * wt
        eff_w += wt
        if roe >= 18:
            pos.append(f"+ Strong ROE {roe:.1f}%")
        elif roe < 4:
            neg.append(f"- Low ROE {roe:.1f}%")
    eff_ratio = eff_sum / eff_w if eff_w > 0 else 0.45

    # 2. Growth Momentum
    gr_sum, gr_w = 0.0, 0.0
    if rev_gr is not None:
        s = _score_band(rev_gr, [(25, 1.0), (15, 0.82), (8, 0.6), (0, 0.38), (-10, 0.15), (-1e9, 0.0)])
        gr_sum += s * 0.5
        gr_w += 0.5
        if rev_gr >= 15:
            pos.append(f"+ Rev +{rev_gr:.1f}%")
        elif rev_gr < -5:
            neg.append(f"- Rev {rev_gr:.1f}%")
    if pat_gr is not None:
        s = _score_band(pat_gr, [(30, 1.0), (15, 0.82), (5, 0.58), (0, 0.38), (-15, 0.15), (-1e9, 0.0)])
        gr_sum += s * 0.5
        gr_w += 0.5
        if pat_gr >= 20:
            pos.append(f"+ Profit +{pat_gr:.1f}%")
        elif pat_gr < -15:
            neg.append(f"- Profit {pat_gr:.1f}%")
    gr_ratio = gr_sum / gr_w if gr_w > 0 else 0.45

    # 3. Margins & Cash Flow
    mc_sum, mc_w = 0.0, 0.0
    if opm is not None:
        s = _score_band(opm, [(25, 1.0), (16, 0.8), (10, 0.58), (5, 0.35), (0, 0.15), (-1e9, 0.0)])
        mc_sum += s * 0.45
        mc_w += 0.45
        if opm >= 20:
            pos.append(f"+ OPM {opm:.1f}%")
        elif opm < 3:
            neg.append(f"- Thin/Neg OPM {opm:.1f}%")
    if fcf is not None and not is_fin:
        if fcf > 0:
            fcf_yield = (fcf / mcap) * 100.0 if (mcap and mcap > 0) else 1.0
            s = 1.0 if fcf_yield >= 3 else (0.82 if fcf_yield >= 1 else 0.65)
            pos.append(f"+ Positive FCF ₹{fcf:,.0f} Cr")
        else:
            s = 0.12
            neg.append("- Negative FCF")
        mc_sum += s * 0.4
        mc_w += 0.4
    if eps is not None:
        s = 1.0 if eps > 0 else 0.0
        mc_sum += s * 0.15
        mc_w += 0.15
        if eps <= 0:
            neg.append(f"- Loss-making (EPS ₹{eps:.1f})")
    mc_ratio = mc_sum / mc_w if mc_w > 0 else 0.45

    # 4. Balance Sheet & Governance
    bal_sum, bal_w = 0.0, 0.0
    if de is not None and not is_fin:
        if de <= 0.1:
            s = 1.0
            pos.append(f"+ Virtually Debt-Free (D/E {de:.2f})")
        elif de <= 0.5:
            s = 0.8
        elif de <= 1.0:
            s = 0.5
        elif de <= 2.0:
            s = 0.22
            neg.append(f"- High Debt (D/E {de:.2f})")
        else:
            s = 0.0
            neg.append(f"- Heavy Leverage (D/E {de:.2f})")
        bal_sum += s * 0.45
        bal_w += 0.45
    if prom is not None:
        s = 1.0 if prom >= 55 else (0.78 if prom >= 40 else (0.55 if prom >= 20 else (0.65 if is_fin else 0.35)))
        bal_sum += s * 0.2
        bal_w += 0.2
        if prom >= 55:
            pos.append(f"+ Promoter {prom:.1f}%")
    if pledge is not None:
        if pledge == 0:
            s = 1.0
        elif pledge <= 5:
            s = 0.75
        elif pledge <= 20:
            s = 0.35
            neg.append(f"- Promoter Pledge {pledge:.1f}%")
        else:
            s = 0.0
            neg.append(f"- High Pledge {pledge:.1f}%")
        bal_sum += s * 0.35
        bal_w += 0.35
    bal_ratio = bal_sum / bal_w if bal_w > 0 else 0.55

    # 5. Valuation Discipline
    val_sum, val_w = 0.0, 0.0
    if pe is not None:
        if pe <= 0:
            s = 0.0
        elif pe <= 16:
            s = 1.0
            pos.append(f"+ Attractive P/E {pe:.1f}x")
        elif pe <= 26:
            s = 0.78
        elif pe <= 40:
            s = 0.5
        elif pe <= 65:
            s = 0.25
            neg.append(f"- Expensive P/E {pe:.1f}x")
        else:
            s = 0.05
            neg.append(f"- Extreme P/E {pe:.1f}x")
        val_sum += s * 0.6
        val_w += 0.6
    if pb is not None:
        if pb <= 0:
            s = 0.0
        elif pb <= 2.5:
            s = 1.0
            if pb <= 2.0:
                pos.append(f"+ Reasonable P/B {pb:.1f}x")
        elif pb <= 5.0:
            s = 0.68
        elif pb <= 10.0:
            s = 0.35
        else:
            s = 0.12
            neg.append(f"- Rich P/B {pb:.1f}x")
        val_sum += s * 0.4
        val_w += 0.4
    val_ratio = val_sum / val_w if val_w > 0 else 0.45

    p_eff = round(eff_ratio * w["eff"])
    p_growth = round(gr_ratio * w["growth"])
    p_margin = round(mc_ratio * w["margin"])
    p_balance = round(bal_ratio * w["balance"])
    p_val = round(val_ratio * w["val"])

    total = max(0, min(100, p_eff + p_growth + p_margin + p_balance + p_val))
    if total >= 75:
        label = "STRONG BUY"
    elif total >= 60:
        label = "BUY"
    elif total >= 42:
        label = "HOLD"
    elif total >= 28:
        label = "REDUCE"
    else:
        label = "STRONG SELL"

    if eps is not None and eps <= 0:
        total = min(total, 36)
        label = "STRONG SELL" if total < 28 else "REDUCE"
    if pledge is not None and pledge > 25:
        total = min(total, 38)
        if label in ("STRONG BUY", "BUY", "HOLD"):
            label = "REDUCE"
    elif pledge is not None and pledge > 5 and label == "STRONG BUY":
        label = "BUY"
    if pe is not None and pe > 80 and label in ("STRONG BUY", "BUY"):
        label = "HOLD"

    drivers = " | ".join(pos[:3] + neg[:3])
    return {
        "signalScore": total,
        "signalLabel": label,
        "signalRank": SIGNAL_RANK.get(label, 0),
        "pillarEff": p_eff,
        "pillarGrowth": p_growth,
        "pillarMargin": p_margin,
        "pillarBalance": p_balance,
        "pillarVal": p_val,
        "drivers": drivers,
    }


def score_dataframe(df: pd.DataFrame, style: str = "balanced") -> pd.DataFrame:
    """Attach Buy/Sell signal scores and drivers columns to a DataFrame."""
    records = df.to_dict(orient="records")
    scored = [score_row(r, style=style) for r in records]
    scored_df = pd.DataFrame(scored, index=df.index)
    out = df.copy()
    for col in scored_df.columns:
        out[col] = scored_df[col]
    return out
