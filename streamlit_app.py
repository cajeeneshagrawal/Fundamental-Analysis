"""Streamlit Community Cloud Dashboard for NSE & BSE Listed Equity Fundamentals."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from extractor import extract_all, fetch_company_detail
from scoring import STYLE_WEIGHTS, score_dataframe

DATA_DIR = Path(__file__).resolve().parent / "data"
CSV_PATH = DATA_DIR / "companies_master.csv"
META_PATH = DATA_DIR / "metadata.json"

st.set_page_config(
    page_title="India NSE & BSE Equity Fundamentals Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
      .block-container { padding-top: 1.4rem; padding-bottom: 2.5rem; }
      div[data-testid="stMetric"] {
        background-color: #121a29;
        border: 1px solid #25344d;
        border-radius: 10px;
        padding: 10px 14px;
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
    df = pd.read_csv(CSV_PATH, dtype=str_cols) if CSV_PATH.exists() else pd.DataFrame()
    meta = json.loads(META_PATH.read_text(encoding="utf-8")) if META_PATH.exists() else {}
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


def main() -> None:
    df_raw, meta = load_data()

    # Header
    h1, h2, h3 = st.columns([6, 1.5, 1.5])
    with h1:
        st.title("🇮🇳 India NSE & BSE Equity Fundamentals Dashboard")
        st.caption(
            "Unified intelligence across NSE India Archives, BSE BhavCopy, TradingView, Tickertape, Screener.in & Yahoo Finance"
        )
    with h2:
        if st.button("↻ Refresh Live Data", type="primary", use_container_width=True):
            with st.spinner("Extracting live NSE, BSE, TradingView & Tickertape data..."):
                extract_all(DATA_DIR)
                load_data.clear()
                st.rerun()
    with h3:
        if not df_raw.empty:
            st.download_button(
                "⬇ Full CSV",
                data=df_raw.to_csv(index=False).encode("utf-8"),
                file_name="nse_bse_companies_fundamentals.csv",
                mime="text/csv",
                use_container_width=True,
            )

    if df_raw.empty:
        st.error("Dataset not available yet. Click 'Refresh Live Data' to extract NSE & BSE fundamentals.")
        return

    # Metadata strip
    mcols = st.columns(7)
    mcols[0].metric("Total Companies", f"{int(meta.get('totalCompanies', len(df_raw))):,}")
    mcols[1].metric("NSE & BSE Dual", f"{int(meta.get('dualListedCount', 0)):,}")
    mcols[2].metric("NSE Listed Total", f"{int(meta.get('nseTotalCount', 0)):,}")
    mcols[3].metric("BSE Listed Total", f"{int(meta.get('bseTotalCount', 0)):,}")
    mcols[4].metric("NSE BhavCopy", str(meta.get("nseBhavCopyDate") or "—"))
    mcols[5].metric("BSE BhavCopy", str(meta.get("bseBhavCopyDate") or "—"))
    gen_str = str(meta.get("generatedAt") or "—").replace("T", " ")[:19]
    mcols[6].metric("Last Extracted (IST)", gen_str)

    # Pre-score balanced for quick badge counts
    df_scored_default = score_dataframe(df_raw, style="balanced")
    rated_default = df_scored_default[df_scored_default["signalScore"].notna()]
    buy_cnt = int(rated_default["signalLabel"].isin(["STRONG BUY", "BUY"]).sum())
    sell_cnt = int(rated_default["signalLabel"].isin(["STRONG SELL", "REDUCE"]).sum())

    tab_screener, tab_signals, tab_detail = st.tabs([
        "📊 Market Screener & Analytics",
        f"🎯 Buy / Sell Signals ({buy_cnt:,} Buy · {sell_cnt:,} Sell)",
        "🔍 Company Deep Dive",
    ])

    # =========================================================================
    # TAB 1: MARKET SCREENER & ANALYTICS
    # =========================================================================
    with tab_screener:
        preset = st.radio(
            "Strategy Presets",
            [
                "All Companies",
                "Quality Compounders",
                "High Growth",
                "Deep Value + FCF",
                "Zero-Debt Cash Cows",
                "High Promoter Skin",
                "Promoter Pledge Monitor",
            ],
            horizontal=True,
        )

        c1, c2, c3, c4 = st.columns([2.2, 1.1, 1.2, 1.2])
        search_q = c1.text_input("Search Symbol / Name / ISIN / BSE Code", placeholder="e.g. RELIANCE, 500325, TCS, Steel")
        ex_choice = c2.selectbox("Exchange", ["All (NSE & BSE)", "All NSE Listed", "All BSE Listed", "NSE & BSE", "NSE", "BSE"])
        sectors = ["All Sectors"] + sorted([str(s) for s in df_raw["sector"].dropna().unique()])
        sec_choice = c3.selectbox("Sector", sectors)
        mcap_choice = c4.selectbox(
            "Market Cap Tier",
            ["All Caps", "Large Cap (> ₹20,000 Cr)", "Mid Cap (₹5,000 – ₹20,000 Cr)", "Small Cap (₹500 – ₹5,000 Cr)", "Micro Cap (< ₹500 Cr)"],
        )

        with st.expander("⚙ Numeric Metric Filters (All 12 Fundamentals)", expanded=(preset != "All Companies")):
            nc1, nc2, nc3, nc4, nc5, nc6 = st.columns(6)
            eps_min = nc1.number_input("Min EPS (₹)", value=None, step=1.0)
            rev_min = nc2.number_input("Min Rev Growth 1Y (%)", value=15.0 if preset == "High Growth" else None, step=1.0)
            pat_min = nc3.number_input("Min Profit Growth 1Y (%)", value=20.0 if preset == "High Growth" else None, step=1.0)
            roe_min = nc4.number_input("Min ROE (%)", value=18.0 if preset == "Quality Compounders" else (12.0 if preset == "Deep Value + FCF" else None), step=1.0)
            roce_min = nc5.number_input("Min ROCE (%)", value=20.0 if preset == "Quality Compounders" else (15.0 if preset == "Zero-Debt Cash Cows" else None), step=1.0)
            de_max = nc6.number_input("Max Debt / Equity", value=0.5 if preset == "Quality Compounders" else (0.1 if preset == "Zero-Debt Cash Cows" else None), step=0.1)

            nc7, nc8, nc9, nc10, nc11, nc12 = st.columns(6)
            opm_min = nc7.number_input("Min OPM (%)", value=15.0 if preset == "High Growth" else None, step=1.0)
            pe_max = nc8.number_input("Max P/E", value=18.0 if preset == "Deep Value + FCF" else None, step=1.0)
            pb_max = nc9.number_input("Max P/B", value=2.5 if preset == "Deep Value + FCF" else None, step=0.5)
            fcf_min = nc10.number_input("Min FCF (₹ Cr)", value=100.0 if preset == "Zero-Debt Cash Cows" else (0.0 if preset in ("Quality Compounders", "Deep Value + FCF") else None), step=10.0)
            prom_min = nc11.number_input("Min Promoter (%)", value=60.0 if preset == "High Promoter Skin" else None, step=1.0)
            pledge_max = nc12.number_input("Max Pledged (% Prom)", value=0.0 if preset in ("Quality Compounders", "High Promoter Skin") else None, step=1.0)

        df_f = filter_exchange(df_raw, ex_choice)
        df_f = filter_mcap(df_f, mcap_choice)
        if sec_choice != "All Sectors":
            df_f = df_f[df_f["sector"] == sec_choice]
        if search_q.strip():
            q = search_q.strip().lower()
            mask = (
                df_f["primarySymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | df_f["name"].fillna("").str.lower().str.contains(q, regex=False)
                | df_f["isin"].fillna("").str.lower().str.contains(q, regex=False)
                | df_f["bseCode"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
                | df_f["industry"].fillna("").str.lower().str.contains(q, regex=False)
            )
            df_f = df_f[mask]

        if preset == "Promoter Pledge Monitor":
            df_f = df_f[df_f["promoterPledgedOfHoldingPct"] >= 5].sort_values("promoterPledgedOfHoldingPct", ascending=False)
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

        # Screener KPIs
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

        # 4 Charts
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
                x="Count",
                y="sec",
                orientation="h",
                color="Median_ROCE",
                color_continuous_scale="Tealgrn",
                title="Top Sectors by Screened Count & Median ROCE",
                labels={"sec": "Sector", "Median_ROCE": "Median ROCE %"},
                template="plotly_dark",
                height=320,
            )
            fig_sec.update_layout(margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="#121a29", plot_bgcolor="#121a29")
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
                    scat,
                    x="peRatio",
                    y="roce",
                    color="Tag",
                    hover_name="primarySymbol",
                    hover_data=["name", "marketCapCr", "roe", "debtToEquity"],
                    color_discrete_map={"FCF+": "#10b981", "FCF-/NA": "#3b82f6", "Pledged >10%": "#f59e0b"},
                    title="Valuation vs Capital Efficiency (P/E vs ROCE %)",
                    labels={"peRatio": "P/E Ratio", "roce": "ROCE %"},
                    template="plotly_dark",
                    height=320,
                )
                fig_sc.update_layout(margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="#121a29", plot_bgcolor="#121a29")
                st.plotly_chart(fig_sc, use_container_width=True)
            else:
                st.info("Not enough P/E & ROCE records in current filter.")

        ch3, ch4 = st.columns(2)
        with ch3:
            de_series = df_f["debtToEquity"].apply(
                lambda x: "N/A" if pd.isna(x) else ("Zero/Low (≤0.2)" if x <= 0.2 else ("Moderate (0.2-1)" if x <= 1.0 else "Leveraged (>1)"))
            ).value_counts().reset_index()
            de_series.columns = ["Tier", "Count"]
            fig_de = px.pie(
                de_series, names="Tier", values="Count", hole=0.45,
                title="Debt / Equity Distribution (Screened)",
                template="plotly_dark", height=300,
            )
            fig_de.update_layout(margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="#121a29")
            st.plotly_chart(fig_de, use_container_width=True)

        with ch4:
            leaders = df_f[df_f["roce"].notna() & df_f["roe"].notna() & (df_f["roce"] < 150) & ((df_f["marketCapCr"].isna()) | (df_f["marketCapCr"] >= 500))].sort_values("roce", ascending=False).head(10)
            if not leaders.empty:
                fig_lead = px.bar(
                    leaders.sort_values("roce"),
                    x="roce", y="primarySymbol", orientation="h",
                    hover_data=["name", "roe", "marketCapCr"],
                    title="Top Screened ROCE Leaders (%)",
                    labels={"roce": "ROCE %", "primarySymbol": "Symbol"},
                    template="plotly_dark", height=300,
                )
                fig_lead.update_layout(margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="#121a29", plot_bgcolor="#121a29")
                st.plotly_chart(fig_lead, use_container_width=True)

        # Table & export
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
            "promoterHoldingPct", "promoterPledgedOfHoldingPct",
        ]
        st.dataframe(
            df_f[show_cols],
            use_container_width=True,
            height=520,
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
            },
        )

    # =========================================================================
    # TAB 2: BUY / SELL SIGNALS (FUNDAMENTALS)
    # =========================================================================
    with tab_signals:
        st.info(
            "Rules-based 5-pillar scoring engine (0–100) across Capital Efficiency, Growth, Margins & Cash Flow, Balance Sheet & Promoter Pledge Risk, and Valuation. For quantitative research only — not investment advice."
        )

        sc1, sc2, sc3, sc4, sc5 = st.columns([1.3, 1.3, 1.1, 1.1, 1.4])
        style_label = sc1.selectbox(
            "Scoring Strategy",
            ["balanced", "quality", "value", "growth"],
            format_func=lambda k: {
                "balanced": "Balanced GARP (Default)",
                "quality": "Quality & Low Debt",
                "value": "Deep Value & Cash Yield",
                "growth": "High Growth Momentum",
            }[k],
        )
        df_sig = df_scored_default if style_label == "balanced" else score_dataframe(df_raw, style=style_label)
        df_sig = df_sig[df_sig["signalScore"].notna()].copy()
        df_sig["signalScore"] = df_sig["signalScore"].astype(int)

        sig_action = sc2.selectbox(
            "Signal Action",
            ["All Rated Signals", "All Buys (Strong Buy + Buy)", "All Sells (Strong Sell + Reduce)", "STRONG BUY", "BUY", "HOLD", "REDUCE", "STRONG SELL"],
        )
        sig_ex = sc3.selectbox("Exchange", ["All (NSE & BSE)", "All NSE Listed", "All BSE Listed", "NSE & BSE", "NSE", "BSE"], key="sig_ex")
        sig_sec = sc4.selectbox("Sector", sectors, key="sig_sec")
        sig_mcap = sc5.selectbox(
            "Liquidity / Market Cap",
            ["MCap >= ₹500 Cr (Liquid)", "MCap >= ₹100 Cr", "Large Cap (> ₹20,000 Cr)", "Mid Cap (₹5,000 – ₹20,000 Cr)", "Small Cap (₹500 – ₹5,000 Cr)", "All Caps"],
        )
        sig_search = st.text_input("Search Rated Stocks", placeholder="e.g. MUTHOOTFIN, TCS, BEL, JSWSTEEL...")

        univ = filter_exchange(df_sig, sig_ex)
        univ = filter_mcap(univ, sig_mcap)
        if sig_sec != "All Sectors":
            univ = univ[univ["sector"] == sig_sec]
        if sig_search.strip():
            q = sig_search.strip().lower()
            univ = univ[
                univ["primarySymbol"].fillna("").str.lower().str.contains(q, regex=False)
                | univ["name"].fillna("").str.lower().str.contains(q, regex=False)
                | univ["isin"].fillna("").str.lower().str.contains(q, regex=False)
            ]

        sk1, sk2, sk3, sk4, sk5 = st.columns(5)
        sk1.metric("Strong Buy (≥75)", f"{int((univ['signalLabel'] == 'STRONG BUY').sum()):,}")
        sk2.metric("Buy / Accumulate (60–74)", f"{int((univ['signalLabel'] == 'BUY').sum()):,}")
        sk3.metric("Hold / Watch (42–59)", f"{int((univ['signalLabel'] == 'HOLD').sum()):,}")
        sk4.metric("Reduce / Caution (28–41)", f"{int((univ['signalLabel'] == 'REDUCE').sum()):,}")
        sk5.metric("Strong Sell / Avoid (<28)", f"{int((univ['signalLabel'] == 'STRONG SELL').sum()):,}")

        # Conviction highlights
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

        # Filtered signals table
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
            "freeCashFlowCr", "promoterPledgedOfHoldingPct", "drivers",
        ]
        st.dataframe(
            sig_df_show[sig_cols],
            use_container_width=True,
            height=520,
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
                "drivers": "Key Drivers & Risk Flags",
            },
        )

    # =========================================================================
    # TAB 3: COMPANY DEEP DIVE
    # =========================================================================
    with tab_detail:
        options = df_scored_default.apply(lambda r: f"{r['primarySymbol']} — {r['name']} ({r['exchange']})", axis=1).tolist()
        sel_idx = st.selectbox("Select Any NSE / BSE Company to Inspect Live Financials", range(len(options)), format_func=lambda i: options[i])
        co = df_scored_default.iloc[sel_idx]

        st.subheader(f"{_txt(co['name'])} ({_txt(co['primarySymbol'])})")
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

        # 18-metric scorecard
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


if __name__ == "__main__":
    main()
