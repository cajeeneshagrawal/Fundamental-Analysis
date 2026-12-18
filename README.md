# India NSE & BSE Equity Fundamentals Dashboard

A complete multi-source fundamental extractor and interactive screening dashboard for **all NSE and BSE listed Indian companies**.

## Connected Data Sources

1. **NSE India Archives (`nsearchives.nseindia.com`)**
   - `EQUITY_L.csv`: Master list of NSE listed equities (`SYMBOL`, `ISIN`, `SERIES`, `DATE OF LISTING`, `FACE VALUE`).
   - `BhavCopy_NSE_CM`: Latest UDiFF Equity BhavCopy (`Close`, `PrevClose`, `Volume`, `Turnover`).
2. **BSE India (`www.bseindia.com`)**
   - `BhavCopy_BSE_CM`: Latest UDiFF BSE Equity BhavCopy (`FinInstrmId` BSE Scrip Code, `TckrSymb`, `ISIN`, `SctySrs` Group, `Close`, `Volume`, `Turnover`).
3. **Tickertape (`api.tickertape.in`)**
   - Bulk fundamental & ownership extraction across NSE + BSE stocks: **EPS**, **Revenue Growth (1Y & 5Y)**, **ROE**, **ROCE**, **Debt to Equity**, **Operating Profit Margin (EBITDA %)**, **Net Profit Margin**, **P/E**, **P/B**, **Free Cash Flow (FCF)**, **Operating Cash Flow**, **CapEx**, **Promoter Holding %**, **Promoter Pledged %** (both % of total shares and % of promoter holding), **FII / DII / Retail Holding %**, and multi-quarter shareholding trends.
4. **TradingView India Scanner (`scanner.tradingview.com/india/scan`)**
   - All NSE & BSE equities providing **Net Profit Growth YoY (TTM / FY)**, **EBIT Operating Margin %**, **ROIC**, and fallback coverage across BSE-only and newly listed equities.
5. **Screener.in & Yahoo Finance (Live On-Demand Deep Dive)**
   - Clicking any company fetches live **10Y/5Y/3Y/TTM Compounded Growth**, **Annual P&L**, **Quarterly Results**, **Cash Flows** (from Screener.in), and **1-Year Price Chart** (from Yahoo Finance).

## Quick Start

1. Double-click `start_dashboard.bat` (or run from PowerShell):
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\fetch_all_data.ps1
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\server.ps1
   ```
2. Open `http://localhost:8765/` in your browser.
3. Click **Refresh Live Data** anytime in the header to re-extract the latest NSE/BSE data, or **Export Filtered CSV** / **Full CSV** to download datasets to Excel.

## Extracted Files (`data/`)

- `companies_master.json` — Master reconciled JSON dataset of all NSE & BSE companies.
- `companies_master.csv` — Excel-ready CSV with all 12+ requested metrics and identifiers.
- `nse_equity_list.csv`, `nse_bhavcopy.csv`, `bse_bhavcopy.csv` — Raw official exchange snapshots.
- `metadata.json` — Extraction timestamps, exchange counts, and source log.

## Deploying to Streamlit Community Cloud

This repository is ready for **Streamlit Community Cloud** (`https://share.streamlit.io`):

- **`streamlit_app.py`** — Multi-tab Streamlit app (Market Screener & Analytics, Buy/Sell Fundamental Signals, and Company Deep Dive).
- **`extractor.py` & `scoring.py`** — Python multi-source extractor and 5-pillar scoring engine.
- **`requirements.txt` & `.streamlit/config.toml`** — Python dependencies and dark theme configuration.
- **`.github/workflows/premarket_update.yml`** — GitHub Actions workflow scheduled at `03:00 UTC` (`08:30 AM IST`, Mon–Fri) to refresh `data/companies_master.csv` and `data/metadata.json` automatically before Indian market open.

### Steps to Deploy:
1. Create a GitHub repository and upload/push all files in this folder (including `data/companies_master.csv` and `data/metadata.json`).
2. Sign in to [share.streamlit.io](https://share.streamlit.io) with your GitHub account.
3. Click **Create app** -> select your repository, branch (`main`), and main file path **`streamlit_app.py`**, then click **Deploy**.

