(() => {
  "use strict";

  const state = {
    all: [],
    filtered: [],
    metadata: null,
    sortKey: "marketCapCr",
    sortDir: "desc",
    page: 1,
    pageSize: 50,
    activePreset: "all",
    activeView: "screener",
    sigStyle: "balanced",
    signalsAll: [],
    signalsFiltered: [],
    sigSortKey: "signalScore",
    sigSortDir: "desc",
    sigPage: 1,
    sigPageSize: 50,
    fiiFiltered: [],
    fiiSortKey: "instChange3MPct",
    fiiSortDir: "desc",
    fiiPage: 1,
    fiiPageSize: 50,
    pledgeFiltered: [],
    pledgeSortKey: "promoterPledgedOfHoldingPct",
    pledgeSortDir: "desc",
    pledgePage: 1,
    pledgePageSize: 50,
    unpledgeFiltered: [],
    unpledgeSortKey: "unpledgedPromoterPct",
    unpledgeSortDir: "desc",
    unpledgePage: 1,
    unpledgePageSize: 50,
    newsRegion: "domestic",
    newsData: null,
    newsLoaded: false,
    eventsRaw: [],
    eventsEnriched: [],
    eventsFiltered: [],
    eventsDigest: null,
    eventsLoaded: false,
    evSortKey: "tsUnix",
    evSortDir: "desc",
    evPage: 1,
    evPageSize: 50,
    alerts: [],
    alertNotify: false,
    activeCompany: null,
    activeDetail: null,
    activeStmtTab: "profitLoss"
  };

  const STYLE_WEIGHTS = {
    balanced: { eff: 25, growth: 20, margin: 20, balance: 20, val: 15 },
    quality:  { eff: 34, growth: 14, margin: 20, balance: 24, val: 8 },
    value:    { eff: 20, growth: 12, margin: 20, balance: 18, val: 30 },
    growth:   { eff: 20, growth: 36, margin: 20, balance: 14, val: 10 }
  };

  const SIGNAL_RANK = { "STRONG BUY": 5, "BUY": 4, "HOLD": 3, "REDUCE": 2, "STRONG SELL": 1 };

  const $ = (id) => document.getElementById(id);

  const PRESETS = {
    all: () => ({}),
    quality: () => ({ roeMin: 18, roceMin: 20, deMax: 0.5, fcfMin: 0, pledgeMax: 0 }),
    growth: () => ({ revMin: 15, patMin: 20, opmMin: 15 }),
    value: () => ({ peMin: 1, peMax: 18, pbMax: 2.5, fcfMin: 0, roeMin: 12 }),
    zerodebt: () => ({ deMax: 0.1, fcfMin: 100, roceMin: 15 }),
    promoter: () => ({ promMin: 60, pledgeMax: 0 }),
    pledgeRisk: () => ({ pledgeMin: 5, sortKey: "promoterPledgedOfHoldingPct", sortDir: "desc" })
  };

  function escapeHtml(s) {
    if (s == null) return "";
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtNum(v, decimals = 2) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    return Number(v).toLocaleString("en-IN", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals
    });
  }

  function fmtInt(v) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    return Math.round(Number(v)).toLocaleString("en-IN");
  }

  function fmtCr(v) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    if (Math.abs(n) >= 100000) return "₹" + (n / 100000).toFixed(2) + "L Cr";
    return "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 1 }) + " Cr";
  }

  function fmtPct(v) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    return Number(v).toFixed(2) + "%";
  }

  function median(arr) {
    const nums = arr.filter((x) => x != null && Number.isFinite(Number(x))).map(Number).sort((a, b) => a - b);
    if (!nums.length) return null;
    const mid = Math.floor(nums.length / 2);
    return nums.length % 2 !== 0 ? nums[mid] : (nums[mid - 1] + nums[mid]) / 2;
  }

  function colorClass(v, zeroNeutral = true) {
    if (v == null) return "";
    if (v > 0) return "pos";
    if (v < 0) return "neg";
    return zeroNeutral ? "" : "pos";
  }

  function exchangeBadge(ex) {
    if (ex === "NSE & BSE") return '<span class="badge badge-dual">NSE &amp; BSE</span>';
    if (ex === "NSE") return '<span class="badge badge-nse">NSE</span>';
    return '<span class="badge badge-bse">BSE</span>';
  }

  function readNumericInput(id) {
    const el = $(id);
    if (!el || el.value.trim() === "") return null;
    const n = Number(el.value);
    return Number.isFinite(n) ? n : null;
  }

  function populateSectorDropdown() {
    const sectors = new Set();
    for (const c of state.all) {
      if (c.sector) sectors.add(c.sector);
    }
    const sorted = [...sectors].sort();
    ["f-sector", "s-sector", "fii-sector", "pl-sector", "unpl-sector"].forEach((id) => {
      const sel = $(id);
      if (!sel) return;
      const current = sel.value;
      sel.innerHTML = '<option value="ALL">All Sectors</option>';
      sorted.forEach((sec) => {
        const opt = document.createElement("option");
        opt.value = sec;
        opt.textContent = sec;
        sel.appendChild(opt);
      });
      if (sorted.includes(current)) sel.value = current;
    });
  }

  function populateSymbolDatalist() {
    const dl = $("symbol-datalist");
    if (!dl) return;
    const seen = new Set();
    const opts = [];
    for (const c of state.all) {
      const sym = (c.primarySymbol || "").trim();
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      opts.push(`<option value="${escapeHtml(sym)}">${escapeHtml(c.name || sym)}</option>`);
    }
    dl.innerHTML = opts.join("");
  }

  function scoreBand(val, bands) {
    for (const [minVal, pts] of bands) {
      if (val >= minVal) return pts;
    }
    return bands[bands.length - 1][1];
  }

  function scoreCompany(c, style = "balanced") {
    const w = STYLE_WEIGHTS[style] || STYLE_WEIGHTS.balanced;
    const isFin = c.sector === "Financials";
    const pos = [];
    const neg = [];

    // Count core metrics available
    const coreMetrics = [c.eps, c.revenueGrowth1Y, c.netProfitGrowth1Y, c.roe, c.roce, c.debtToEquity, c.opmEbitdaPct, c.peRatio, c.pbRatio, c.freeCashFlowCr, c.promoterHoldingPct];
    const availCount = coreMetrics.filter((x) => x != null).length;
    if (availCount < 5) {
      c.signalScore = null;
      c.signalLabel = null;
      c.signalRank = 0;
      c.signalPillars = null;
      c.signalDrivers = [];
      return;
    }

    // 1. Capital Efficiency (0..1)
    let effSum = 0, effW = 0;
    if (c.roce != null && !isFin) {
      const s = scoreBand(c.roce, [[25, 1.0], [18, 0.82], [12, 0.58], [6, 0.35], [0, 0.15], [-Infinity, 0.0]]);
      effSum += s * 0.55; effW += 0.55;
      if (c.roce >= 22) pos.push(`High ROCE ${c.roce.toFixed(1)}%`);
      else if (c.roce < 5) neg.push(`Weak ROCE ${c.roce.toFixed(1)}%`);
    }
    if (c.roe != null) {
      const s = scoreBand(c.roe, [[22, 1.0], [15, 0.8], [10, 0.55], [5, 0.3], [0, 0.15], [-Infinity, 0.0]]);
      const wt = isFin ? 1.0 : 0.45;
      effSum += s * wt; effW += wt;
      if (c.roe >= 18) pos.push(`Strong ROE ${c.roe.toFixed(1)}%`);
      else if (c.roe < 4) neg.push(`Low ROE ${c.roe.toFixed(1)}%`);
    }
    const effRatio = effW > 0 ? effSum / effW : 0.45;

    // 2. Growth Momentum (0..1)
    let grSum = 0, grW = 0;
    if (c.revenueGrowth1Y != null) {
      const s = scoreBand(c.revenueGrowth1Y, [[25, 1.0], [15, 0.82], [8, 0.6], [0, 0.38], [-10, 0.15], [-Infinity, 0.0]]);
      grSum += s * 0.5; grW += 0.5;
      if (c.revenueGrowth1Y >= 15) pos.push(`Rev +${c.revenueGrowth1Y.toFixed(1)}%`);
      else if (c.revenueGrowth1Y < -5) neg.push(`Rev ${c.revenueGrowth1Y.toFixed(1)}%`);
    }
    if (c.netProfitGrowth1Y != null) {
      const s = scoreBand(c.netProfitGrowth1Y, [[30, 1.0], [15, 0.82], [5, 0.58], [0, 0.38], [-15, 0.15], [-Infinity, 0.0]]);
      grSum += s * 0.5; grW += 0.5;
      if (c.netProfitGrowth1Y >= 20) pos.push(`Profit +${c.netProfitGrowth1Y.toFixed(1)}%`);
      else if (c.netProfitGrowth1Y < -15) neg.push(`Profit ${c.netProfitGrowth1Y.toFixed(1)}%`);
    }
    const grRatio = grW > 0 ? grSum / grW : 0.45;

    // 3. Margins & Cash Flow (0..1)
    let mcSum = 0, mcW = 0;
    if (c.opmEbitdaPct != null) {
      const s = scoreBand(c.opmEbitdaPct, [[25, 1.0], [16, 0.8], [10, 0.58], [5, 0.35], [0, 0.15], [-Infinity, 0.0]]);
      mcSum += s * 0.45; mcW += 0.45;
      if (c.opmEbitdaPct >= 20) pos.push(`OPM ${c.opmEbitdaPct.toFixed(1)}%`);
      else if (c.opmEbitdaPct < 3) neg.push(`Thin/Neg OPM ${c.opmEbitdaPct.toFixed(1)}%`);
    }
    if (c.freeCashFlowCr != null && !isFin) {
      let s = 0.2;
      if (c.freeCashFlowCr > 0) {
        const fcfYield = c.marketCapCr && c.marketCapCr > 0 ? (c.freeCashFlowCr / c.marketCapCr) * 100 : 1;
        s = fcfYield >= 3 ? 1.0 : fcfYield >= 1 ? 0.82 : 0.65;
        pos.push(`Positive FCF ₹${fmtInt(c.freeCashFlowCr)} Cr`);
      } else {
        s = 0.12;
        neg.push(`Negative FCF`);
      }
      mcSum += s * 0.4; mcW += 0.4;
    }
    if (c.eps != null) {
      const s = c.eps > 0 ? 1.0 : 0.0;
      mcSum += s * 0.15; mcW += 0.15;
      if (c.eps <= 0) neg.push(`Loss-making (EPS ₹${c.eps.toFixed(1)})`);
    }
    const mcRatio = mcW > 0 ? mcSum / mcW : 0.45;

    // 4. Balance Sheet & Promoter Governance (0..1)
    let balSum = 0, balW = 0;
    if (c.debtToEquity != null && !isFin) {
      let s = 0.5;
      if (c.debtToEquity <= 0.1) { s = 1.0; pos.push(`Virtually Debt-Free (D/E ${c.debtToEquity.toFixed(2)})`); }
      else if (c.debtToEquity <= 0.5) { s = 0.8; }
      else if (c.debtToEquity <= 1.0) { s = 0.5; }
      else if (c.debtToEquity <= 2.0) { s = 0.22; neg.push(`High Debt (D/E ${c.debtToEquity.toFixed(2)})`); }
      else { s = 0.0; neg.push(`Heavy Leverage (D/E ${c.debtToEquity.toFixed(2)})`); }
      balSum += s * 0.45; balW += 0.45;
    }
    if (c.promoterHoldingPct != null) {
      const s = c.promoterHoldingPct >= 55 ? 1.0 : c.promoterHoldingPct >= 40 ? 0.78 : c.promoterHoldingPct >= 20 ? 0.55 : (isFin ? 0.65 : 0.35);
      balSum += s * 0.2; balW += 0.2;
      if (c.promoterHoldingPct >= 55) pos.push(`Promoter ${c.promoterHoldingPct.toFixed(1)}%`);
    }
    if (c.promoterPledgedOfHoldingPct != null) {
      const pl = c.promoterPledgedOfHoldingPct;
      let s = 1.0;
      if (pl === 0) { s = 1.0; }
      else if (pl <= 5) { s = 0.75; }
      else if (pl <= 20) { s = 0.35; neg.push(`Promoter Pledge ${pl.toFixed(1)}%`); }
      else { s = 0.0; neg.push(`High Pledge ${pl.toFixed(1)}%`); }
      balSum += s * 0.35; balW += 0.35;
    }
    const balRatio = balW > 0 ? balSum / balW : 0.55;

    // 5. Valuation Discipline (0..1)
    let valSum = 0, valW = 0;
    if (c.peRatio != null) {
      let s = 0.0;
      if (c.peRatio <= 0) { s = 0.0; }
      else if (c.peRatio <= 16) { s = 1.0; pos.push(`Attractive P/E ${c.peRatio.toFixed(1)}x`); }
      else if (c.peRatio <= 26) { s = 0.78; }
      else if (c.peRatio <= 40) { s = 0.5; }
      else if (c.peRatio <= 65) { s = 0.25; neg.push(`Expensive P/E ${c.peRatio.toFixed(1)}x`); }
      else { s = 0.05; neg.push(`Extreme P/E ${c.peRatio.toFixed(1)}x`); }
      valSum += s * 0.6; valW += 0.6;
    }
    if (c.pbRatio != null) {
      let s = 0.4;
      if (c.pbRatio <= 0) { s = 0.0; }
      else if (c.pbRatio <= 2.5) { s = 1.0; if (c.pbRatio <= 2.0) pos.push(`Reasonable P/B ${c.pbRatio.toFixed(1)}x`); }
      else if (c.pbRatio <= 5.0) { s = 0.68; }
      else if (c.pbRatio <= 10.0) { s = 0.35; }
      else { s = 0.12; neg.push(`Rich P/B ${c.pbRatio.toFixed(1)}x`); }
      valSum += s * 0.4; valW += 0.4;
    }
    const valRatio = valW > 0 ? valSum / valW : 0.45;

    const pEff = Math.round(effRatio * w.eff);
    const pGrowth = Math.round(grRatio * w.growth);
    const pMargin = Math.round(mcRatio * w.margin);
    const pBalance = Math.round(balRatio * w.balance);
    const pVal = Math.round(valRatio * w.val);

    let total = Math.max(0, Math.min(100, pEff + pGrowth + pMargin + pBalance + pVal));

    // Risk / Red-Flag Guards
    let label = "HOLD";
    if (total >= 75) label = "STRONG BUY";
    else if (total >= 60) label = "BUY";
    else if (total >= 42) label = "HOLD";
    else if (total >= 28) label = "REDUCE";
    else label = "STRONG SELL";

    if (c.eps != null && c.eps <= 0) {
      total = Math.min(total, 36);
      label = total < 28 ? "STRONG SELL" : "REDUCE";
    }
    if (c.promoterPledgedOfHoldingPct != null && c.promoterPledgedOfHoldingPct > 25) {
      total = Math.min(total, 38);
      if (label === "STRONG BUY" || label === "BUY" || label === "HOLD") label = "REDUCE";
    } else if (c.promoterPledgedOfHoldingPct != null && c.promoterPledgedOfHoldingPct > 5 && label === "STRONG BUY") {
      label = "BUY";
    }
    if (c.peRatio != null && c.peRatio > 80 && (label === "STRONG BUY" || label === "BUY")) {
      label = "HOLD";
    }

    c.signalScore = total;
    c.signalLabel = label;
    c.signalRank = SIGNAL_RANK[label] || 0;
    c.signalPillars = {
      eff: { score: pEff, max: w.eff },
      growth: { score: pGrowth, max: w.growth },
      margin: { score: pMargin, max: w.margin },
      balance: { score: pBalance, max: w.balance },
      val: { score: pVal, max: w.val }
    };
    c.signalDrivers = [
      ...pos.slice(0, 3).map((t) => ({ type: "pos", text: "+ " + t })),
      ...neg.slice(0, 3).map((t) => ({ type: "neg", text: "− " + t }))
    ];
  }

  function signalBadgeHtml(label) {
    if (!label) return '<span class="sig-pill sig-pill-hold">UNRATED</span>';
    const cls = "sig-pill-" + label.toLowerCase().replace(/\s+/g, "-");
    return `<span class="sig-pill ${cls}">${escapeHtml(label)}</span>`;
  }

  function computeAllSignals() {
    for (const c of state.all) {
      scoreCompany(c, state.sigStyle);
    }
    state.signalsAll = state.all.filter((c) => c.signalScore != null);

    const buys = state.signalsAll.filter((c) => c.signalLabel === "STRONG BUY" || c.signalLabel === "BUY").length;
    const sells = state.signalsAll.filter((c) => c.signalLabel === "STRONG SELL" || c.signalLabel === "REDUCE").length;
    $("nav-buy-badge").textContent = `${fmtInt(buys)} B`;
    $("nav-sell-badge").textContent = `${fmtInt(sells)} S`;

    applySignalFilters();
  }

  function applySignalFilters() {
    const q = $("s-search").value.trim().toLowerCase();
    const sigFilter = $("s-signal").value;
    const ex = $("s-exchange").value;
    const sector = $("s-sector").value;
    const mcapTier = $("s-mcap").value;
    const sPriceMin = readNumericInput("s-price-min");
    const sPriceMax = readNumericInput("s-price-max");
    const sFiiMin = readNumericInput("s-fii-min");
    const sDiiMin = readNumericInput("s-dii-min");

    const universe = state.signalsAll.filter((c) => {
      if (q) {
        const hay = `${c.primarySymbol || ""} ${c.nseSymbol || ""} ${c.bseSymbol || ""} ${c.bseCode || ""} ${c.isin || ""} ${c.name || ""} ${c.industry || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (ex === "NSE_ALL" && !c.nseSymbol) return false;
      if (ex === "BSE_ALL" && !c.bseCode && !c.bseSymbol) return false;
      if ((ex === "NSE & BSE" || ex === "NSE" || ex === "BSE") && c.exchange !== ex) return false;
      if (sector !== "ALL" && c.sector !== sector) return false;

      const mc = c.marketCapCr;
      if (mcapTier === "GT500" && (mc == null || mc < 500)) return false;
      if (mcapTier === "GT100" && (mc == null || mc < 100)) return false;
      if (mcapTier === "LARGE" && (mc == null || mc <= 20000)) return false;
      if (mcapTier === "MID" && (mc == null || mc <= 5000 || mc > 20000)) return false;
      if (mcapTier === "SMALL" && (mc == null || mc < 500 || mc > 5000)) return false;
      if (sPriceMin != null && (c.price == null || c.price < sPriceMin)) return false;
      if (sPriceMax != null && (c.price == null || c.price > sPriceMax)) return false;
      if (sFiiMin != null && (c.fiiHoldingPct == null || c.fiiHoldingPct < sFiiMin)) return false;
      if (sDiiMin != null && (c.diiHoldingPct == null || c.diiHoldingPct < sDiiMin)) return false;

      return true;
    });

    // Update signal counts for the active liquidity/exchange/sector universe
    const counts = { "STRONG BUY": 0, "BUY": 0, "HOLD": 0, "REDUCE": 0, "STRONG SELL": 0 };
    for (const c of universe) counts[c.signalLabel]++;
    $("sig-cnt-strong-buy").textContent = fmtInt(counts["STRONG BUY"]);
    $("sig-cnt-buy").textContent = fmtInt(counts["BUY"]);
    $("sig-cnt-hold").textContent = fmtInt(counts["HOLD"]);
    $("sig-cnt-reduce").textContent = fmtInt(counts["REDUCE"]);
    $("sig-cnt-strong-sell").textContent = fmtInt(counts["STRONG SELL"]);

    state.signalsFiltered = universe.filter((c) => {
      if (sigFilter === "ALL") return true;
      if (sigFilter === "BUY_ALL") return c.signalLabel === "STRONG BUY" || c.signalLabel === "BUY";
      if (sigFilter === "SELL_ALL") return c.signalLabel === "STRONG SELL" || c.signalLabel === "REDUCE";
      return c.signalLabel === sigFilter;
    });

    sortSignals();
    state.sigPage = 1;
    renderConvictionLists(universe);
    renderSignalsTable();
  }

  function sortSignals() {
    const key = state.sigSortKey;
    const mult = state.sigSortDir === "asc" ? 1 : -1;
    state.signalsFiltered.sort((a, b) => {
      const va = a[key];
      const vb = b[key];
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === "string" || typeof vb === "string") {
        return String(va).localeCompare(String(vb)) * mult;
      }
      if (va === vb && key === "signalScore") {
        return (b.marketCapCr || 0) - (a.marketCapCr || 0);
      }
      return (Number(va) - Number(vb)) * mult;
    });
  }

  function renderConvictionLists(universe) {
    const topBuys = [...universe]
      .filter((c) => c.signalLabel === "STRONG BUY" || c.signalLabel === "BUY")
      .sort((a, b) => (b.signalScore - a.signalScore) || ((b.marketCapCr || 0) - (a.marketCapCr || 0)))
      .slice(0, 5);

    const topSells = [...universe]
      .filter((c) => c.signalLabel === "STRONG SELL" || c.signalLabel === "REDUCE")
      .sort((a, b) => (a.signalScore - b.signalScore) || ((b.marketCapCr || 0) - (a.marketCapCr || 0)))
      .slice(0, 5);

    const renderCard = (c) => `
      <div class="conv-item" data-id="${escapeHtml(c.id)}">
        <div class="conv-top">
          <div class="conv-title">
            <span class="co-sym">${escapeHtml(c.primarySymbol)}</span>
            <span>${escapeHtml(c.name)}</span>
            ${exchangeBadge(c.exchange)}
          </div>
          <div style="display:flex;align-items:center;gap:8px;">
            <strong>${c.signalScore}/100</strong>
            ${signalBadgeHtml(c.signalLabel)}
          </div>
        </div>
        <div class="conv-metrics">
          MCap ${fmtCr(c.marketCapCr)} · Price ₹${fmtNum(c.price, 2)} · P/E ${fmtNum(c.peRatio, 1)} · ROCE ${fmtPct(c.roce)} · ROE ${fmtPct(c.roe)} · Rev ${fmtPct(c.revenueGrowth1Y)} · Profit ${fmtPct(c.netProfitGrowth1Y)}
        </div>
        <div class="reason-tags">
          ${(c.signalDrivers || []).map((d) => `<span class="reason-tag reason-${d.type}">${escapeHtml(d.text)}</span>`).join("")}
        </div>
      </div>`;

    $("top-buys-list").innerHTML = topBuys.length ? topBuys.map(renderCard).join("") : '<div class="muted">No Buy candidates in current filter.</div>';
    $("top-sells-list").innerHTML = topSells.length ? topSells.map(renderCard).join("") : '<div class="muted">No Sell/Avoid flags in current filter.</div>';

    document.querySelectorAll(".conv-item").forEach((card) => {
      card.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === card.getAttribute("data-id"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function renderSignalsTable() {
    const total = state.signalsFiltered.length;
    const totalPages = Math.max(1, Math.ceil(total / state.sigPageSize));
    if (state.sigPage > totalPages) state.sigPage = totalPages;

    const startIdx = (state.sigPage - 1) * state.sigPageSize;
    const endIdx = Math.min(total, startIdx + state.sigPageSize);
    const slice = state.signalsFiltered.slice(startIdx, endIdx);

    $("sig-range-info").textContent = total
      ? `Showing ${fmtInt(startIdx + 1)}–${fmtInt(endIdx)} of ${fmtInt(total)} rated companies`
      : "No rated companies match active signal filters";
    $("sig-page-indicator").textContent = `Page ${state.sigPage} / ${totalPages}`;
    $("btn-sig-prev").disabled = state.sigPage <= 1;
    $("btn-sig-next").disabled = state.sigPage >= totalPages;

    document.querySelectorAll("#signals-table thead th[data-sig-sort]").forEach((th) => {
      th.classList.remove("sorted-asc", "sorted-desc");
      if (th.getAttribute("data-sig-sort") === state.sigSortKey) {
        th.classList.add(state.sigSortDir === "asc" ? "sorted-asc" : "sorted-desc");
      }
    });

    const tbody = $("signals-table-body");
    tbody.innerHTML = slice.map((c) => {
      const scoreColor = c.signalScore >= 75 ? "#10b981" : c.signalScore >= 60 ? "#22d3ee" : c.signalScore >= 42 ? "#94a3b8" : c.signalScore >= 28 ? "#f59e0b" : "#ef4444";
      const pledgeVal = c.promoterPledgedOfHoldingPct;
      const pledgeCls = pledgeVal != null && pledgeVal > 10 ? "neg" : pledgeVal != null && pledgeVal > 0 ? "warn" : "";
      return `<tr data-id="${escapeHtml(c.id)}">
        <td class="sticky-col">
          <div class="co-sym">${escapeHtml(c.primarySymbol || "—")}</div>
          <div class="co-name" title="${escapeHtml(c.name)}">${escapeHtml(c.name || "—")}</div>
          <div class="co-codes">${escapeHtml(c.sector || "—")}</div>
        </td>
        <td>${signalBadgeHtml(c.signalLabel)}</td>
        <td class="num">
          <div class="score-bar-wrap">
            <strong>${c.signalScore}</strong>
            <div class="score-bar"><div class="score-bar-fill" style="width:${c.signalScore}%;background:${scoreColor}"></div></div>
          </div>
        </td>
        <td>${exchangeBadge(c.exchange)}</td>
        <td class="num">${c.marketCapCr != null ? fmtInt(c.marketCapCr) : "—"}</td>
        <td class="num">${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"}</td>
        <td class="num">${fmtNum(c.peRatio, 2)}</td>
        <td class="num">${fmtNum(c.pbRatio, 2)}</td>
        <td class="num">${fmtPct(c.roce)}</td>
        <td class="num">${fmtPct(c.roe)}</td>
        <td class="num ${colorClass(c.revenueGrowth1Y)}">${fmtPct(c.revenueGrowth1Y)}</td>
        <td class="num ${colorClass(c.netProfitGrowth1Y)}">${fmtPct(c.netProfitGrowth1Y)}</td>
        <td class="num">${fmtPct(c.opmEbitdaPct)}</td>
        <td class="num">${fmtNum(c.debtToEquity, 2)}</td>
        <td class="num ${colorClass(c.freeCashFlowCr)}">${c.freeCashFlowCr != null ? fmtInt(c.freeCashFlowCr) : "—"}</td>
        <td class="num ${pledgeCls}">${fmtPct(pledgeVal)}</td>
        <td class="num">${fmtPct(c.fiiHoldingPct)}</td>
        <td class="num">${fmtPct(c.diiHoldingPct)}</td>
        <td><div class="reason-tags">${(c.signalDrivers || []).map((d) => `<span class="reason-tag reason-${d.type}">${escapeHtml(d.text)}</span>`).join("")}</div></td>
      </tr>`;
    }).join("");

    tbody.querySelectorAll("tr").forEach((tr) => {
      tr.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === tr.getAttribute("data-id"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function exportSignalsCsv() {
    if (!state.signalsFiltered.length) return;
    const cols = [
      "primarySymbol", "name", "signalLabel", "signalScore", "exchange", "nseSymbol", "bseCode", "sector",
      "marketCapCr", "price", "peRatio", "pbRatio", "roce", "roe", "revenueGrowth1Y", "netProfitGrowth1Y",
      "opmEbitdaPct", "debtToEquity", "freeCashFlowCr", "promoterHoldingPct", "promoterPledgedOfHoldingPct", "fiiHoldingPct", "diiHoldingPct", "drivers"
    ];
    const esc = (v) => {
      if (v == null) return "";
      const s = String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [cols.join(",")];
    for (const c of state.signalsFiltered) {
      lines.push(cols.map((k) => {
        if (k === "drivers") return esc((c.signalDrivers || []).map((d) => d.text).join(" | "));
        return esc(c[k]);
      }).join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `india_fundamental_signals_${state.sigStyle}_${state.signalsFiltered.length}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function switchView(view) {
    state.activeView = view;
    $("view-screener").classList.toggle("hidden", view !== "screener");
    $("view-signals").classList.toggle("hidden", view !== "signals");
    if ($("view-fii")) $("view-fii").classList.toggle("hidden", view !== "fii");
    if ($("view-pledge")) $("view-pledge").classList.toggle("hidden", view !== "pledge");
    if ($("view-unpledge")) $("view-unpledge").classList.toggle("hidden", view !== "unpledge");
    if ($("view-events")) $("view-events").classList.toggle("hidden", view !== "events");
    if ($("view-news")) $("view-news").classList.toggle("hidden", view !== "news");
    if ($("view-alerts")) $("view-alerts").classList.toggle("hidden", view !== "alerts");
    $("sidebar-screener").classList.toggle("hidden", view !== "screener");
    $("sidebar-signals").classList.toggle("hidden", view !== "signals");
    if ($("sidebar-fii")) $("sidebar-fii").classList.toggle("hidden", view !== "fii");
    if ($("sidebar-pledge")) $("sidebar-pledge").classList.toggle("hidden", view !== "pledge");
    if ($("sidebar-unpledge")) $("sidebar-unpledge").classList.toggle("hidden", view !== "unpledge");
    if ($("sidebar-events")) $("sidebar-events").classList.toggle("hidden", view !== "events");
    if ($("sidebar-news")) $("sidebar-news").classList.toggle("hidden", view !== "news");
    if ($("sidebar-alerts")) $("sidebar-alerts").classList.toggle("hidden", view !== "alerts");
    $("nav-tab-screener").classList.toggle("active", view === "screener");
    $("nav-tab-signals").classList.toggle("active", view === "signals");
    if ($("nav-tab-fii")) $("nav-tab-fii").classList.toggle("active", view === "fii");
    if ($("nav-tab-pledge")) $("nav-tab-pledge").classList.toggle("active", view === "pledge");
    if ($("nav-tab-unpledge")) $("nav-tab-unpledge").classList.toggle("active", view === "unpledge");
    if ($("nav-tab-events")) $("nav-tab-events").classList.toggle("active", view === "events");
    if ($("nav-tab-news")) $("nav-tab-news").classList.toggle("active", view === "news");
    if ($("nav-tab-alerts")) $("nav-tab-alerts").classList.toggle("active", view === "alerts");
    if (view === "events" && !state.eventsLoaded) loadCorporateEvents(false);
    if (view === "news" && !state.newsLoaded) loadMarketNews(false);
    if (window.location.hash !== "#" + view) {
      history.replaceState(null, "", "#" + view);
    }
  }

  function updateFilterCounter() {
    const ids = ["f-price-min","f-price-max","f-eps-min","f-rev-min","f-pat-min","f-roe-min","f-roce-min","f-de-max","f-opm-min","f-pe-min","f-pe-max","f-pb-max","f-fcf-min","f-prom-min","f-pledge-max","f-fii-min","f-dii-min"];
    let cnt = 0;
    if ($("f-search").value.trim()) cnt++;
    if ($("f-exchange").value !== "ALL") cnt++;
    if ($("f-sector").value !== "ALL") cnt++;
    if ($("f-mcap").value !== "ALL") cnt++;
    for (const id of ids) {
      if ($(id) && $(id).value.trim() !== "") cnt++;
    }
    const badge = $("active-filter-count");
    if (badge) {
      badge.textContent = cnt ? `${cnt} active filter${cnt > 1 ? "s" : ""}` : "All companies";
    }
  }

  function applyFilters() {
    const q = $("f-search").value.trim().toLowerCase();
    const ex = $("f-exchange").value;
    const sector = $("f-sector").value;
    const mcapTier = $("f-mcap").value;

    const priceMin = readNumericInput("f-price-min");
    const priceMax = readNumericInput("f-price-max");
    const epsMin = readNumericInput("f-eps-min");
    const revMin = readNumericInput("f-rev-min");
    const patMin = readNumericInput("f-pat-min");
    const roeMin = readNumericInput("f-roe-min");
    const roceMin = readNumericInput("f-roce-min");
    const deMax = readNumericInput("f-de-max");
    const opmMin = readNumericInput("f-opm-min");
    const peMin = readNumericInput("f-pe-min");
    const peMax = readNumericInput("f-pe-max");
    const pbMax = readNumericInput("f-pb-max");
    const fcfMin = readNumericInput("f-fcf-min");
    const promMin = readNumericInput("f-prom-min");
    const pledgeMax = readNumericInput("f-pledge-max");
    const pledgeMin = state.activePreset === "pledgeRisk" ? 5 : null;
    const fiiMin = readNumericInput("f-fii-min");
    const diiMin = readNumericInput("f-dii-min");

    state.filtered = state.all.filter((c) => {
      if (q) {
        const hay = `${c.primarySymbol || ""} ${c.nseSymbol || ""} ${c.bseSymbol || ""} ${c.bseCode || ""} ${c.isin || ""} ${c.name || ""} ${c.industry || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }

      if (ex === "NSE_ALL" && !c.nseSymbol) return false;
      if (ex === "BSE_ALL" && !c.bseCode && !c.bseSymbol) return false;
      if ((ex === "NSE & BSE" || ex === "NSE" || ex === "BSE") && c.exchange !== ex) return false;

      if (sector !== "ALL" && c.sector !== sector) return false;

      if (mcapTier !== "ALL") {
        const mc = c.marketCapCr;
        if (mc == null) return false;
        if (mcapTier === "LARGE" && mc <= 20000) return false;
        if (mcapTier === "MID" && (mc <= 5000 || mc > 20000)) return false;
        if (mcapTier === "SMALL" && (mc < 500 || mc > 5000)) return false;
        if (mcapTier === "MICRO" && mc >= 500) return false;
      }

      if (priceMin != null && (c.price == null || c.price < priceMin)) return false;
      if (priceMax != null && (c.price == null || c.price > priceMax)) return false;
      if (epsMin != null && (c.eps == null || c.eps < epsMin)) return false;
      if (revMin != null && (c.revenueGrowth1Y == null || c.revenueGrowth1Y < revMin)) return false;
      if (patMin != null && (c.netProfitGrowth1Y == null || c.netProfitGrowth1Y < patMin)) return false;
      if (roeMin != null && (c.roe == null || c.roe < roeMin)) return false;
      if (roceMin != null && (c.roce == null || c.roce < roceMin)) return false;
      if (deMax != null && (c.debtToEquity == null || c.debtToEquity > deMax)) return false;
      if (opmMin != null && (c.opmEbitdaPct == null || c.opmEbitdaPct < opmMin)) return false;
      if (peMin != null && (c.peRatio == null || c.peRatio < peMin)) return false;
      if (peMax != null && (c.peRatio == null || c.peRatio > peMax || c.peRatio <= 0)) return false;
      if (pbMax != null && (c.pbRatio == null || c.pbRatio > pbMax || c.pbRatio <= 0)) return false;
      if (fcfMin != null && (c.freeCashFlowCr == null || c.freeCashFlowCr < fcfMin)) return false;
      if (promMin != null && (c.promoterHoldingPct == null || c.promoterHoldingPct < promMin)) return false;
      if (pledgeMax != null && (c.promoterPledgedOfHoldingPct == null || c.promoterPledgedOfHoldingPct > pledgeMax)) return false;
      if (pledgeMin != null && (c.promoterPledgedOfHoldingPct == null || c.promoterPledgedOfHoldingPct < pledgeMin)) return false;
      if (fiiMin != null && (c.fiiHoldingPct == null || c.fiiHoldingPct < fiiMin)) return false;
      if (diiMin != null && (c.diiHoldingPct == null || c.diiHoldingPct < diiMin)) return false;

      return true;
    });

    sortFiltered();
    state.page = 1;
    updateFilterCounter();
    renderAll();
  }

  function sortFiltered() {
    const key = state.sortKey;
    const mult = state.sortDir === "asc" ? 1 : -1;
    state.filtered.sort((a, b) => {
      const va = a[key];
      const vb = b[key];
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === "string" || typeof vb === "string") {
        return String(va).localeCompare(String(vb)) * mult;
      }
      return (Number(va) - Number(vb)) * mult;
    });
  }

  function renderMetadata() {
    const m = state.metadata;
    if (!m) return;
    $("meta-total").textContent = fmtInt(m.totalCompanies);
    $("meta-dual").textContent = fmtInt(m.dualListedCount);
    $("meta-nse").textContent = fmtInt(m.nseTotalCount);
    $("meta-bse").textContent = fmtInt(m.bseTotalCount);
    $("meta-nse-date").textContent = m.nseBhavCopyDate || "—";
    $("meta-bse-date").textContent = m.bseBhavCopyDate || "—";
    $("meta-updated").textContent = m.generatedAt ? m.generatedAt.replace("T", " ").slice(0, 19) : "—";
    if ($("meta-live-prices")) {
      const lp = m.livePricesAt || m.generatedAt || "";
      $("meta-live-prices").textContent = lp ? lp.replace("T", " ").slice(0, 19) : "—";
    }
  }

  function renderKpis() {
    const list = state.filtered;
    $("kpi-count").textContent = fmtInt(list.length);
    const dual = list.filter((c) => c.exchange === "NSE & BSE").length;
    const nseOnly = list.filter((c) => c.exchange === "NSE").length;
    const bseOnly = list.filter((c) => c.exchange === "BSE").length;
    $("kpi-ex-split").textContent = `${fmtInt(dual)} Dual · ${fmtInt(nseOnly)} NSE-only · ${fmtInt(bseOnly)} BSE-only`;

    const medRoe = median(list.map((c) => c.roe));
    const medRoce = median(list.map((c) => c.roce));
    $("kpi-roe-roce").textContent = `${medRoe != null ? medRoe.toFixed(1) + "%" : "—"} / ${medRoce != null ? medRoce.toFixed(1) + "%" : "—"}`;

    const medPe = median(list.filter((c) => c.peRatio > 0 && c.peRatio < 500).map((c) => c.peRatio));
    const medPb = median(list.filter((c) => c.pbRatio > 0 && c.pbRatio < 100).map((c) => c.pbRatio));
    $("kpi-pe-pb").textContent = `${medPe != null ? medPe.toFixed(1) + "x" : "—"} / ${medPb != null ? medPb.toFixed(1) + "x" : "—"}`;

    const fcfPos = list.filter((c) => c.freeCashFlowCr != null && c.freeCashFlowCr > 0).length;
    const lowDe = list.filter((c) => c.debtToEquity != null && c.debtToEquity < 0.5).length;
    const pctFcf = list.length ? Math.round((fcfPos / list.length) * 100) : 0;
    const pctDe = list.length ? Math.round((lowDe / list.length) * 100) : 0;
    $("kpi-fcf-de").textContent = `${pctFcf}% FCF+ / ${pctDe}% Low D/E`;

    const highPledge = list.filter((c) => c.promoterPledgedOfHoldingPct != null && c.promoterPledgedOfHoldingPct > 10).length;
    $("kpi-pledge").textContent = fmtInt(highPledge);
  }

  function renderSectorChart() {
    const map = new Map();
    for (const c of state.filtered) {
      const sec = c.sector || "Unclassified";
      if (!map.has(sec)) map.set(sec, { count: 0, roces: [] });
      const entry = map.get(sec);
      entry.count++;
      if (c.roce != null) entry.roces.push(c.roce);
    }
    const top = [...map.entries()]
      .sort((a, b) => b[1].count - a[1].count)
      .slice(0, 9);

    if (!top.length) {
      $("chart-sectors").innerHTML = '<div class="muted">No matching companies</div>';
      return;
    }
    const maxCnt = top[0][1].count;
    $("chart-sectors").innerHTML = top
      .map(([sec, info]) => {
        const w = Math.max(4, Math.round((info.count / maxCnt) * 100));
        const medRoce = median(info.roces);
        const roceTxt = medRoce != null ? `${medRoce.toFixed(1)}%` : "—";
        return `
          <div class="bar-row" data-sector="${escapeHtml(sec)}">
            <div class="bar-label" title="${escapeHtml(sec)}">${escapeHtml(sec)}</div>
            <div class="bar-track"><div class="bar-fill" style="width:${w}%"></div></div>
            <div class="bar-val">${info.count} · ${roceTxt}</div>
          </div>`;
      })
      .join("");

    $("chart-sectors").querySelectorAll(".bar-row").forEach((row) => {
      row.addEventListener("click", () => {
        const sec = row.getAttribute("data-sector");
        if (sec && sec !== "Unclassified") {
          $("f-sector").value = $("f-sector").value === sec ? "ALL" : sec;
          applyFilters();
        }
      });
    });
  }

  function renderScatterChart() {
    const pts = state.filtered
      .filter((c) => c.peRatio != null && c.peRatio > 0 && c.peRatio <= 80 && c.roce != null && c.roce >= -20 && c.roce <= 70)
      .slice(0, 150);

    if (!pts.length) {
      $("chart-scatter").innerHTML = '<div class="muted">Not enough valuation/ROCE data in current filter</div>';
      return;
    }

    const W = 520, H = 220, PADL = 38, PADR = 14, PADT = 12, PADB = 26;
    const xMap = (pe) => PADL + (pe / 80) * (W - PADL - PADR);
    const yMap = (roce) => H - PADB - ((roce + 20) / 90) * (H - PADT - PADB);

    const gridLines = [0, 20, 40, 60, 80].map((pe) => {
      const x = xMap(pe);
      return `<line x1="${x}" y1="${PADT}" x2="${x}" y2="${H - PADB}" stroke="var(--border)" stroke-dasharray="2,3"/><text x="${x}" y="${H - 8}" fill="var(--text-muted)" font-size="10" text-anchor="middle">${pe}x</text>`;
    }).join("");

    const yLines = [-10, 0, 15, 30, 50].map((r) => {
      const y = yMap(r);
      return `<line x1="${PADL}" y1="${y}" x2="${W - PADR}" y2="${y}" stroke="var(--border)" stroke-dasharray="2,3"/><text x="${PADL - 5}" y="${y + 3}" fill="var(--text-muted)" font-size="10" text-anchor="end">${r}%</text>`;
    }).join("");

    const dots = pts.map((c) => {
      const x = xMap(c.peRatio).toFixed(1);
      const y = yMap(c.roce).toFixed(1);
      const r = c.marketCapCr ? Math.min(8, Math.max(3, Math.log10(c.marketCapCr + 10) * 1.3)).toFixed(1) : "3.5";
      const fill = (c.promoterPledgedOfHoldingPct || 0) > 10
        ? "#f59e0b"
        : (c.freeCashFlowCr != null && c.freeCashFlowCr > 0 ? "#10b981" : "#3b82f6");
      return `<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}" fill-opacity="0.72" stroke="#fff" stroke-width="0.6" data-id="${escapeHtml(c.id)}" style="cursor:pointer"><title>${escapeHtml(c.primarySymbol)} · P/E: ${c.peRatio} · ROCE: ${c.roce}% · MCap: ${fmtCr(c.marketCapCr)}</title></circle>`;
    }).join("");

    $("chart-scatter").innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:215px;">
        ${gridLines}${yLines}${dots}
        <text x="${W / 2}" y="${H}" fill="var(--text-muted)" font-size="9.5" text-anchor="middle">P/E Ratio (x) · Green = FCF+, Blue = FCF-/NA, Amber = Pledged &gt;10%</text>
      </svg>`;

    $("chart-scatter").querySelectorAll("circle").forEach((dot) => {
      dot.addEventListener("click", () => {
        const id = dot.getAttribute("data-id");
        const co = state.all.find((x) => x.id === id);
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function renderRiskChart() {
    const list = state.filtered;
    const deBuckets = { "Zero / Low (≤0.2)": 0, "Moderate (0.2–1.0)": 0, "Leveraged (>1.0)": 0, "N/A": 0 };
    const plBuckets = { "0% Pledged (Clean)": 0, "Low (0.1–10%)": 0, "Elevated (10–25%)": 0, "High (>25%)": 0 };

    for (const c of list) {
      if (c.debtToEquity == null) deBuckets["N/A"]++;
      else if (c.debtToEquity <= 0.2) deBuckets["Zero / Low (≤0.2)"]++;
      else if (c.debtToEquity <= 1.0) deBuckets["Moderate (0.2–1.0)"]++;
      else deBuckets["Leveraged (>1.0)"]++;

      const pl = c.promoterPledgedOfHoldingPct;
      if (pl == null || pl === 0) plBuckets["0% Pledged (Clean)"]++;
      else if (pl <= 10) plBuckets["Low (0.1–10%)"]++;
      else if (pl <= 25) plBuckets["Elevated (10–25%)"]++;
      else plBuckets["High (>25%)"]++;
    }

    const mkRows = (obj, colors) => Object.entries(obj).map(([k, v], i) => {
      const pct = list.length ? ((v / list.length) * 100).toFixed(1) : "0.0";
      return `<div class="dist-item"><span>${k}</span><span class="dist-pill" style="background:${colors[i]}22;color:${colors[i]}">${fmtInt(v)} (${pct}%)</span></div>`;
    }).join("");

    $("chart-risk").innerHTML = `
      <div class="dist-grid">
        <div class="dist-block">
          <h4>Debt / Equity Tiers</h4>
          ${mkRows(deBuckets, ["#10b981", "#3b82f6", "#ef4444", "#94a3b8"])}
        </div>
        <div class="dist-block">
          <h4>Promoter Pledge Risk</h4>
          ${mkRows(plBuckets, ["#10b981", "#3b82f6", "#f59e0b", "#ef4444"])}
        </div>
      </div>`;
  }

  function renderLeadersChart() {
    const leaders = [...state.filtered]
      .filter((c) => c.roce != null && c.roe != null && c.roce < 150 && (c.marketCapCr == null || c.marketCapCr >= 500))
      .sort((a, b) => (b.roce || 0) - (a.roce || 0))
      .slice(0, 8);

    if (!leaders.length) {
      $("chart-leaders").innerHTML = '<div class="muted">No leaders with ROCE &amp; ROE in current filter</div>';
      return;
    }

    const maxRoce = Math.max(...leaders.map((c) => c.roce), 25);
    $("chart-leaders").innerHTML = leaders.map((c) => {
      const w = Math.max(6, Math.round((c.roce / maxRoce) * 100));
      return `
        <div class="bar-row leader-row" data-id="${escapeHtml(c.id)}">
          <div class="bar-label" title="${escapeHtml(c.name)}"><strong>${escapeHtml(c.primarySymbol)}</strong></div>
          <div class="bar-track"><div class="bar-fill" style="width:${w}%;background:linear-gradient(90deg,#10b981,#22d3ee)"></div></div>
          <div class="bar-val">${c.roce.toFixed(1)}% / ${c.roe.toFixed(1)}%</div>
        </div>`;
    }).join("");

    $("chart-leaders").querySelectorAll(".leader-row").forEach((row) => {
      row.addEventListener("click", () => {
        const id = row.getAttribute("data-id");
        const co = state.all.find((x) => x.id === id);
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function renderTable() {
    const total = state.filtered.length;
    const totalPages = Math.max(1, Math.ceil(total / state.pageSize));
    if (state.page > totalPages) state.page = totalPages;

    const startIdx = (state.page - 1) * state.pageSize;
    const endIdx = Math.min(total, startIdx + state.pageSize);
    const slice = state.filtered.slice(startIdx, endIdx);

    $("table-range-info").textContent = total
      ? `Showing ${fmtInt(startIdx + 1)}–${fmtInt(endIdx)} of ${fmtInt(total)} screened companies`
      : "No companies match active filters";
    $("page-indicator").textContent = `Page ${state.page} / ${totalPages}`;
    $("btn-prev-page").disabled = state.page <= 1;
    $("btn-next-page").disabled = state.page >= totalPages;

    document.querySelectorAll("#companies-table thead th").forEach((th) => {
      th.classList.remove("sorted-asc", "sorted-desc");
      if (th.getAttribute("data-sort") === state.sortKey) {
        th.classList.add(state.sortDir === "asc" ? "sorted-asc" : "sorted-desc");
      }
    });

    const tbody = $("table-body");
    tbody.innerHTML = slice.map((c) => {
      const chgCls = colorClass(c.changePct);
      const revCls = colorClass(c.revenueGrowth1Y);
      const patCls = colorClass(c.netProfitGrowth1Y);
      const fcfCls = colorClass(c.freeCashFlowCr);
      const pledgeVal = c.promoterPledgedOfHoldingPct;
      const pledgeCls = pledgeVal != null && pledgeVal > 10 ? "neg" : pledgeVal != null && pledgeVal > 0 ? "warn" : "";

      return `<tr data-id="${escapeHtml(c.id)}">
        <td class="sticky-col">
          <div class="co-sym">${escapeHtml(c.primarySymbol || "—")}</div>
          <div class="co-name" title="${escapeHtml(c.name)}">${escapeHtml(c.name || "—")}</div>
          <div class="co-codes">${c.bseCode ? "BSE:" + escapeHtml(c.bseCode) + " · " : ""}${escapeHtml(c.isin || "")}</div>
        </td>
        <td>${exchangeBadge(c.exchange)}</td>
        <td>${escapeHtml(c.sector || "—")}</td>
        <td class="num">${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"}</td>
        <td class="num ${chgCls}">${c.changePct != null ? (c.changePct > 0 ? "+" : "") + c.changePct.toFixed(2) + "%" : "—"}</td>
        <td class="num">${c.marketCapCr != null ? fmtInt(c.marketCapCr) : "—"}</td>
        <td class="num">${fmtNum(c.eps, 2)}</td>
        <td class="num ${revCls}">${fmtPct(c.revenueGrowth1Y)}</td>
        <td class="num ${patCls}">${fmtPct(c.netProfitGrowth1Y)}</td>
        <td class="num">${fmtPct(c.roe)}</td>
        <td class="num">${fmtPct(c.roce)}</td>
        <td class="num">${fmtNum(c.debtToEquity, 2)}</td>
        <td class="num">${fmtPct(c.opmEbitdaPct)}</td>
        <td class="num">${fmtNum(c.peRatio, 2)}</td>
        <td class="num">${fmtNum(c.pbRatio, 2)}</td>
        <td class="num ${fcfCls}">${c.freeCashFlowCr != null ? fmtInt(c.freeCashFlowCr) : "—"}</td>
        <td class="num">${fmtPct(c.promoterHoldingPct)}</td>
        <td class="num ${pledgeCls}">${fmtPct(pledgeVal)}</td>
        <td class="num">${fmtPct(c.fiiHoldingPct)}</td>
        <td class="num">${fmtPct(c.diiHoldingPct)}</td>
      </tr>`;
    }).join("");

    tbody.querySelectorAll("tr").forEach((tr) => {
      tr.addEventListener("click", () => {
        const id = tr.getAttribute("data-id");
        const co = state.all.find((x) => x.id === id);
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function renderAll() {
    renderKpis();
    renderSectorChart();
    renderScatterChart();
    renderRiskChart();
    renderLeadersChart();
    renderTable();
  }

  function renderPriceChart(pts) {
    if (!pts || pts.length < 2) {
      $("drawer-price-chart").innerHTML = '<div class="muted">Historical price chart unavailable for this ticker.</div>';
      return;
    }
    const W = 740, H = 180, P = 28;
    const vals = pts.map((p) => p.close);
    const min = Math.min(...vals), max = Math.max(...vals);
    const span = max - min || 1;
    const xAt = (i) => P + (i / (pts.length - 1)) * (W - P * 2);
    const yAt = (v) => H - P - ((v - min) / span) * (H - P * 2);

    const linePts = pts.map((p, i) => `${xAt(i).toFixed(1)},${yAt(p.close).toFixed(1)}`).join(" ");
    const areaPts = `${xAt(0).toFixed(1)},${H - P} ${linePts} ${xAt(pts.length - 1).toFixed(1)},${H - P}`;
    const up = pts[pts.length - 1].close >= pts[0].close;
    const stroke = up ? "#10b981" : "#ef4444";

    $("drawer-price-chart").innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:180px;">
        <defs>
          <linearGradient id="pGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${stroke}" stop-opacity="0.35"/>
            <stop offset="100%" stop-color="${stroke}" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <polygon points="${areaPts}" fill="url(#pGrad)"/>
        <polyline points="${linePts}" fill="none" stroke="${stroke}" stroke-width="2.2"/>
        <text x="${P}" y="14" fill="var(--text-muted)" font-size="11">High: ₹${fmtNum(max, 2)} · Low: ₹${fmtNum(min, 2)}</text>
        <text x="${P}" y="${H - 6}" fill="var(--text-muted)" font-size="10.5">${pts[0].date}</text>
        <text x="${W - P}" y="${H - 6}" fill="var(--text-muted)" font-size="10.5" text-anchor="end">${pts[pts.length - 1].date}</text>
      </svg>`;
  }

  function renderStatementTable(tabKey) {
    state.activeStmtTab = tabKey;
    document.querySelectorAll(".stmt-tab").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-tab") === tabKey);
    });
    const d = state.activeDetail;
    const tbl = d ? d[tabKey] : null;
    if (!tbl || !tbl.rows || !tbl.rows.length) {
      $("drawer-stmt-table").innerHTML = '<div class="muted">Financial statement table not available for this company.</div>';
      return;
    }
    const head = `<tr><th>Metric</th>${tbl.headers.map((h) => `<th class="num">${escapeHtml(h)}</th>`).join("")}</tr>`;
    const body = tbl.rows.slice(0, 12).map((r) => `
      <tr>
        <td><strong>${escapeHtml(r.label)}</strong></td>
        ${r.values.map((v) => `<td class="num">${escapeHtml(v)}</td>`).join("")}
      </tr>`).join("");
    $("drawer-stmt-table").innerHTML = `<table><thead>${head}</thead><tbody>${body}</tbody></table>`;
  }

  async function openCompanyDrawer(c) {
    state.activeCompany = c;
    state.activeDetail = null;
    $("drawer-backdrop").classList.remove("hidden");
    $("detail-drawer").classList.remove("hidden");

    $("drawer-badges").innerHTML = `${exchangeBadge(c.exchange)} ${c.nseSeries ? `<span class="badge badge-nse">Series: ${escapeHtml(c.nseSeries)}</span>` : ""} ${c.bseGroup ? `<span class="badge badge-bse">BSE Group: ${escapeHtml(c.bseGroup)}</span>` : ""}`;
    $("drawer-title").textContent = `${c.name || c.primarySymbol} (${c.primarySymbol})`;
    $("drawer-sub").textContent = `ISIN: ${c.isin || "—"} · NSE: ${c.nseSymbol || "—"} · BSE Code: ${c.bseCode || "—"} · ${c.sector || "—"} / ${c.industry || "—"}`;
    $("drawer-price").textContent = c.price != null ? `₹${fmtNum(c.price, 2)}` : "—";
    const chg = c.changePct;
    $("drawer-change").textContent = chg != null ? `${chg > 0 ? "+" : ""}${chg.toFixed(2)}%` : "—";
    $("drawer-change").className = `change-pill ${chg >= 0 ? "pos" : "neg"}`;

    const links = [];
    if (c.nseSymbol) links.push(`<a class="btn btn-sm btn-secondary" target="_blank" rel="noopener" href="https://www.nseindia.com/get-quotes/equity?symbol=${encodeURIComponent(c.nseSymbol)}">NSE Page ↗</a>`);
    if (c.bseCode) links.push(`<a class="btn btn-sm btn-secondary" target="_blank" rel="noopener" href="https://www.bseindia.com/stock-share-price/x/x/${encodeURIComponent(c.bseCode)}/">BSE Page ↗</a>`);
    links.push(`<a class="btn btn-sm btn-secondary" target="_blank" rel="noopener" href="https://www.screener.in/company/${encodeURIComponent(c.nseSymbol || c.bseCode || c.primarySymbol)}/">Screener.in ↗</a>`);
    if (c.tickertapeSlug) links.push(`<a class="btn btn-sm btn-secondary" target="_blank" rel="noopener" href="https://www.tickertape.in${escapeHtml(c.tickertapeSlug)}">Tickertape ↗</a>`);
    links.push(`<button type="button" id="btn-drawer-alert" class="btn btn-sm btn-primary">+ Alert</button>`);
    $("drawer-links").innerHTML = links.join("");
    if ($("btn-drawer-alert")) {
      $("btn-drawer-alert").addEventListener("click", () => {
        closeDrawer();
        switchView("alerts");
        $("a-symbol").value = c.primarySymbol || "";
        if (c.price != null) $("a-threshold").value = c.price;
        $("a-rule").value = "price_lte";
        updateAlertThresholdState();
        $("a-threshold").focus();
      });
    }

    if (c.signalScore != null && c.signalPillars) {
      const p = c.signalPillars;
      $("drawer-signal-box").classList.remove("hidden");
      $("drawer-signal-box").innerHTML = `
        <div class="drawer-sig-head">
          <div style="display:flex;align-items:center;gap:10px;">
            <strong>Fundamental Signal:</strong>
            ${signalBadgeHtml(c.signalLabel)}
            <span>Score: <strong>${c.signalScore} / 100</strong></span>
          </div>
          <span class="muted">Strategy: ${escapeHtml(state.sigStyle)}</span>
        </div>
        <div class="pillar-grid">
          <div class="pillar-chip">Capital Efficiency<strong>${p.eff.score} / ${p.eff.max}</strong></div>
          <div class="pillar-chip">Growth<strong>${p.growth.score} / ${p.growth.max}</strong></div>
          <div class="pillar-chip">Margins &amp; Cash<strong>${p.margin.score} / ${p.margin.max}</strong></div>
          <div class="pillar-chip">Balance &amp; Pledge<strong>${p.balance.score} / ${p.balance.max}</strong></div>
          <div class="pillar-chip">Valuation<strong>${p.val.score} / ${p.val.max}</strong></div>
        </div>
        <div class="reason-tags">
          ${(c.signalDrivers || []).map((d) => `<span class="reason-tag reason-${d.type}">${escapeHtml(d.text)}</span>`).join("")}
        </div>`;
    } else {
      $("drawer-signal-box").classList.add("hidden");
    }

    const tiles = [
      ["Market Cap", fmtCr(c.marketCapCr)],
      ["EPS (TTM)", c.eps != null ? "₹" + fmtNum(c.eps, 2) : "—"],
      ["Revenue Growth (1Y)", fmtPct(c.revenueGrowth1Y)],
      ["Revenue Growth (5Y)", fmtPct(c.revenueGrowth5Y)],
      ["Net Profit Growth (1Y)", fmtPct(c.netProfitGrowth1Y)],
      ["ROE %", fmtPct(c.roe)],
      ["ROCE %", fmtPct(c.roce)],
      ["Debt to Equity", fmtNum(c.debtToEquity, 2)],
      ["Operating Profit Margin", fmtPct(c.opmEbitdaPct)],
      ["EBIT Margin %", fmtPct(c.opmEbitPct)],
      ["P/E Ratio", fmtNum(c.peRatio, 2)],
      ["P/B Ratio", fmtNum(c.pbRatio, 2)],
      ["Free Cash Flow", fmtCr(c.freeCashFlowCr)],
      ["Operating Cash Flow", fmtCr(c.operatingCashFlowCr)],
      ["Promoter Holding", fmtPct(c.promoterHoldingPct)],
      ["Promoter Pledged (% of Prom)", fmtPct(c.promoterPledgedOfHoldingPct)],
      ["Pledged (% of Total Eq)", fmtPct(c.promoterPledgedTotalPct)],
      ["FII / DII Holding", `${fmtPct(c.fiiHoldingPct)} / ${fmtPct(c.diiHoldingPct)}`],
      ["FII / DII 3M Δ", `${c.fiiChange3MPct != null ? (c.fiiChange3MPct > 0 ? "+" : "") + c.fiiChange3MPct.toFixed(2) + "%" : "—"} / ${c.diiChange3MPct != null ? (c.diiChange3MPct > 0 ? "+" : "") + c.diiChange3MPct.toFixed(2) + "%" : "—"}`]
    ];
    $("drawer-scorecard").innerHTML = tiles.map(([k, v]) => `<div class="score-tile"><div class="st-label">${k}</div><div class="st-val">${v}</div></div>`).join("");

    $("drawer-price-chart").innerHTML = '<div class="muted">Fetching 1Y price chart…</div>';
    $("drawer-holdings").innerHTML = '<div class="muted">Fetching multi-quarter shareholding &amp; pledge history…</div>';
    $("drawer-growth-boxes").innerHTML = "";
    $("drawer-stmt-table").innerHTML = '<div class="muted">Fetching Screener.in financial statements…</div>';
    $("drawer-screener-status").textContent = "Fetching live filings…";
    $("drawer-chart-src").textContent = "Fetching Yahoo Finance…";
    $("drawer-desc").textContent = "Loading…";

    try {
      const qs = new URLSearchParams({
        symbol: c.nseSymbol || c.bseSymbol || c.primarySymbol || "",
        bseCode: c.bseCode || "",
        sid: c.tickertapeSid || ""
      });
      const resp = await fetch(`/api/company-detail?${qs.toString()}`);
      const d = await resp.json();
      if (state.activeCompany !== c) return;
      state.activeDetail = d;

      $("drawer-chart-src").textContent = d.priceSymbol ? `Yahoo Finance (${d.priceSymbol})` : "Unavailable";
      renderPriceChart(d.priceHistory);

      $("drawer-screener-status").textContent = d.screenerUrl ? `Loaded from ${d.screenerUrl}` : "Screener page unavailable";
      const gr = d.screenerGrowth || {};
      const grKeys = Object.keys(gr);
      if (grKeys.length) {
        $("drawer-growth-boxes").innerHTML = grKeys.map((title) => `
          <div class="growth-box">
            <h5>${escapeHtml(title)}</h5>
            ${gr[title].map((it) => `<div class="growth-line"><span>${escapeHtml(it.period)}</span><strong>${escapeHtml(it.value)}</strong></div>`).join("")}
          </div>`).join("");
      }

      if (d.holdingsHistory && d.holdingsHistory.length) {
        const rows = d.holdingsHistory.slice(-6).reverse().map((h) => `
          <tr>
            <td>${escapeHtml(h.date)}</td>
            <td class="num">${fmtPct(h.promoterPct)}</td>
            <td class="num ${h.pledgedOfPromoterPct > 0 ? "warn" : ""}">${fmtPct(h.pledgedOfPromoterPct)}</td>
            <td class="num">${fmtPct(h.pledgedOfTotalPct)}</td>
            <td class="num">${fmtPct(h.fiiPct)}</td>
            <td class="num">${fmtPct(h.diiPct)}</td>
            <td class="num">${fmtPct(h.retailPct)}</td>
          </tr>`).join("");
        $("drawer-holdings").innerHTML = `
          <div class="stmt-table-wrap"><table>
            <thead><tr><th>Quarter</th><th class="num">Promoter %</th><th class="num">Pledged (% Prom)</th><th class="num">Pledged (% Tot)</th><th class="num">FII %</th><th class="num">DII %</th><th class="num">Retail %</th></tr></thead>
            <tbody>${rows}</tbody>
          </table></div>`;
      } else {
        $("drawer-holdings").innerHTML = '<div class="muted">Quarterly shareholding trend unavailable for this security.</div>';
      }

      renderStatementTable(state.activeStmtTab);
      $("drawer-desc").textContent = d.description || "No business description returned.";
    } catch (err) {
      $("drawer-screener-status").textContent = "Failed to fetch live details";
    }
  }

  function closeDrawer() {
    $("drawer-backdrop").classList.add("hidden");
    $("detail-drawer").classList.add("hidden");
    state.activeCompany = null;
  }

  function exportFilteredCsv() {
    if (!state.filtered.length) return;
    const cols = [
      "primarySymbol", "name", "isin", "exchange", "nseSymbol", "bseCode", "sector", "industry",
      "price", "changePct", "marketCapCr", "eps", "revenueGrowth1Y", "netProfitGrowth1Y",
      "roe", "roce", "debtToEquity", "opmEbitdaPct", "peRatio", "pbRatio", "freeCashFlowCr",
      "promoterHoldingPct", "promoterPledgedOfHoldingPct", "promoterPledgedTotalPct", "fiiHoldingPct", "diiHoldingPct"
    ];
    const esc = (v) => {
      if (v == null) return "";
      const s = String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [cols.join(",")];
    for (const c of state.filtered) {
      lines.push(cols.map((k) => esc(c[k])).join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `india_stocks_screened_${state.filtered.length}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function applyPreset(name) {
    state.activePreset = name;
    document.querySelectorAll(".preset-chip").forEach((b) => b.classList.toggle("active", b.getAttribute("data-preset") === name));

    const ids = ["f-eps-min","f-rev-min","f-pat-min","f-roe-min","f-roce-min","f-de-max","f-opm-min","f-pe-min","f-pe-max","f-pb-max","f-fcf-min","f-prom-min","f-pledge-max"];
    ids.forEach((id) => { $(id).value = ""; });

    const cfg = PRESETS[name] ? PRESETS[name]() : {};
    if (cfg.roeMin != null) $("f-roe-min").value = cfg.roeMin;
    if (cfg.roceMin != null) $("f-roce-min").value = cfg.roceMin;
    if (cfg.deMax != null) $("f-de-max").value = cfg.deMax;
    if (cfg.revMin != null) $("f-rev-min").value = cfg.revMin;
    if (cfg.patMin != null) $("f-pat-min").value = cfg.patMin;
    if (cfg.opmMin != null) $("f-opm-min").value = cfg.opmMin;
    if (cfg.peMin != null) $("f-pe-min").value = cfg.peMin;
    if (cfg.peMax != null) $("f-pe-max").value = cfg.peMax;
    if (cfg.pbMax != null) $("f-pb-max").value = cfg.pbMax;
    if (cfg.fcfMin != null) $("f-fcf-min").value = cfg.fcfMin;
    if (cfg.promMin != null) $("f-prom-min").value = cfg.promMin;
    if (cfg.pledgeMax != null) $("f-pledge-max").value = cfg.pledgeMax;
    if (cfg.sortKey) {
      state.sortKey = cfg.sortKey;
      state.sortDir = cfg.sortDir || "desc";
    } else {
      state.sortKey = "marketCapCr";
      state.sortDir = "desc";
    }
    applyFilters();
  }

  async function loadDataset() {
    $("sync-status").textContent = "Loading NSE & BSE dataset…";
    $("sync-status").className = "sync-pill";
    try {
      const res = await fetch("/api/companies");
      const data = await res.json();
      if (!data.ready || !data.companies || !data.companies.length) {
        $("empty-banner").classList.remove("hidden");
        $("sync-status").textContent = "Dataset not extracted yet";
        $("sync-status").className = "sync-pill error";
        return;
      }
      $("empty-banner").classList.add("hidden");
      state.all = (data.companies || []).filter(Boolean).map((c) => {
        const prom = c.promoterHoldingPct;
        const pledTot = c.promoterPledgedTotalPct;
        const pledOfProm = c.promoterPledgedOfHoldingPct;
        c.unpledgedPromoterPct = prom != null && pledTot != null
          ? Math.max(0, Math.round((prom - pledTot) * 100) / 100)
          : (prom != null && pledOfProm === 0 ? prom : null);
        c.pledgedValueCr = c.marketCapCr != null && pledTot != null
          ? Math.round(((c.marketCapCr * pledTot) / 100) * 100) / 100
          : null;
        c.unpledgedOfPromoterPct = pledOfProm != null
          ? Math.max(0, Math.round((100 - pledOfProm) * 100) / 100)
          : (prom != null && pledTot != null && prom > 0 ? Math.max(0, Math.round(((prom - pledTot) / prom * 100) * 100) / 100) : null);
        c.unpledgedValueCr = c.marketCapCr != null && c.unpledgedPromoterPct != null
          ? Math.round(((c.marketCapCr * c.unpledgedPromoterPct) / 100) * 100) / 100
          : null;
        c.pledgeRiskRank = pledOfProm == null ? -1 : (pledOfProm >= 50 ? 4 : pledOfProm >= 25 ? 3 : pledOfProm >= 10 ? 2 : pledOfProm > 0 ? 1 : 0);
        c.unpledgeTierRank = (prom == null || prom <= 0) ? -1 : (pledOfProm === 0 ? (c.unpledgedPromoterPct >= 50 ? 3 : 2) : (pledOfProm < 100 ? 1 : 0));
        return c;
      });
      state.metadata = data.metadata;
      populateSectorDropdown();
      populateSymbolDatalist();
      renderMetadata();
      applyFilters();
      computeAllSignals();
      applyFiiFilters();
      applyPledgeFilters();
      applyUnpledgeFilters();
      if (state.eventsLoaded) {
        enrichCorporateEvents();
        applyEventFilters();
      }
      await loadAlerts();
      evaluateAllAlerts(false);
      $("sync-status").textContent = `● ${fmtInt(state.all.length)}`;
      $("sync-status").title = `Live dataset: ${fmtInt(state.all.length)} companies`;
      $("sync-status").className = "sync-pill ok";
      checkScheduleStatus();
    } catch (err) {
      $("sync-status").textContent = "Server connection error";
      $("sync-status").className = "sync-pill error";
    }
  }

  let scheduleTimer = null;
  let wasBgRunning = false;
  async function checkScheduleStatus() {
    try {
      const res = await fetch("/api/schedule-status");
      if (!res.ok) return;
      const st = await res.json();
      const el = $("meta-premarket");
      if (el) {
        if (st.autoRefreshState === "running") {
          el.textContent = "Updating now…";
          el.style.color = "var(--accent)";
        } else {
          const nextTxt = st.nextPreMarketRun ? st.nextPreMarketRun.replace("T", " ").slice(0, 16) : "08:30 IST";
          el.textContent = `${nextTxt} IST`;
          el.title = st.windowsTaskInstalled ? "Scheduled via Windows Task + Server Timer" : "Scheduled via Server Timer";
          el.style.color = "";
        }
      }
      if (wasBgRunning && st.autoRefreshState !== "running") {
        wasBgRunning = false;
        await loadDataset();
      } else if (st.autoRefreshState === "running") {
        wasBgRunning = true;
      }
      clearTimeout(scheduleTimer);
      scheduleTimer = setTimeout(checkScheduleStatus, st.autoRefreshState === "running" ? 5000 : 60000);
    } catch (_) { }
  }

  async function triggerLivePrices() {
    const btn = $("btn-live-prices");
    if (btn) btn.disabled = true;
    $("sync-status").textContent = "Syncing live NSE & BSE prices…";
    $("sync-status").className = "sync-pill";
    try {
      const res = await fetch("/api/live-prices", { method: "POST" });
      const info = await res.json();
      if (!res.ok || info.ok === false) throw new Error(info.error || "Live price sync failed");
      await loadDataset();
      evaluateAllAlerts(true);
      $("sync-status").textContent = `Live Prices · ${fmtInt(info.updatedCount)} updated`;
      $("sync-status").className = "sync-pill ok";
    } catch (err) {
      $("sync-status").textContent = "Live price sync failed";
      $("sync-status").className = "sync-pill error";
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function triggerRefresh() {
    const btn = $("btn-refresh");
    const bootBtn = $("btn-bootstrap");
    btn.disabled = true;
    if (bootBtn) bootBtn.disabled = true;
    $("sync-status").textContent = "Extracting NSE, BSE, Tickertape & TradingView…";
    $("sync-status").className = "sync-pill";
    try {
      const res = await fetch("/api/refresh", { method: "POST" });
      if (!res.ok) throw new Error("Refresh failed");
      await loadDataset();
      evaluateAllAlerts(true);
    } catch (err) {
      $("sync-status").textContent = "Refresh failed — check console";
      $("sync-status").className = "sync-pill error";
    } finally {
      btn.disabled = false;
      if (bootBtn) bootBtn.disabled = false;
    }
  }

  const ALERT_RULES = {
    price_lte:   { label: "Live Price ≤",        field: "price",                       cmp: "lte", kind: "price",       unit: "₹" },
    price_gte:   { label: "Live Price ≥",        field: "price",                       cmp: "gte", kind: "price",       unit: "₹" },
    change_gte:  { label: "1D Change ≥",         field: "changePct",                   cmp: "gte", kind: "price",       unit: "%" },
    change_lte:  { label: "1D Change ≤",         field: "changePct",                   cmp: "lte", kind: "price",       unit: "%" },
    pe_lte:      { label: "P/E Ratio ≤",         field: "peRatio",                     cmp: "lte", kind: "fundamental", unit: "x" },
    roce_gte:    { label: "ROCE ≥",              field: "roce",                        cmp: "gte", kind: "fundamental", unit: "%" },
    roe_gte:     { label: "ROE ≥",               field: "roe",                         cmp: "gte", kind: "fundamental", unit: "%" },
    fii_gte:     { label: "FII Holding ≥",       field: "fiiHoldingPct",               cmp: "gte", kind: "fundamental", unit: "%" },
    pledge_gte:  { label: "Promoter Pledge ≥",   field: "promoterPledgedOfHoldingPct", cmp: "gte", kind: "fundamental", unit: "%" },
    signal_buy:  { label: "Signal = Buy / Strong Buy",     field: "signalLabel",         cmp: "buy", kind: "fundamental", unit: "" },
    signal_sell: { label: "Signal = Reduce / Strong Sell", field: "signalLabel",         cmp: "sell",kind: "fundamental", unit: "" }
  };

  function findCompanyByQuery(q) {
    const u = (q || "").trim().toUpperCase();
    if (!u) return null;
    return state.all.find((c) =>
      (c.primarySymbol && c.primarySymbol.toUpperCase() === u) ||
      (c.nseSymbol && c.nseSymbol.toUpperCase() === u) ||
      (c.bseSymbol && c.bseSymbol.toUpperCase() === u) ||
      (c.bseCode && c.bseCode.toUpperCase() === u)
    ) || state.all.find((c) => (c.name || "").toUpperCase().includes(u)) || null;
  }

  function formatAlertVal(val, unit) {
    if (val == null || Number.isNaN(Number(val))) return "—";
    if (unit === "₹") return `₹${fmtNum(val, 2)}`;
    if (unit === "%") return `${Number(val).toFixed(2)}%`;
    return fmtNum(val, 2);
  }

  function evaluateAlert(a) {
    const meta = ALERT_RULES[a.rule] || ALERT_RULES.price_lte;
    const co = findCompanyByQuery(a.symbol);
    const thr = a.threshold != null && a.threshold !== "" ? Number(a.threshold) : null;
    if (!co) {
      return { meta, co: null, triggered: false, curText: "Ticker missing", distText: "—", targetText: meta.cmp === "buy" || meta.cmp === "sell" ? meta.label : `${meta.label} ${formatAlertVal(thr, meta.unit)}` };
    }

    const enabled = a.enabled !== false;
    let triggered = false;
    let curText = "—";
    let distText = "—";
    let targetText = meta.label;

    if (meta.cmp === "buy" || meta.cmp === "sell") {
      curText = co.signalLabel ? `${co.signalLabel} (${co.signalScore}/100)` : "Unrated";
      if (enabled && co.signalLabel) {
        triggered = meta.cmp === "buy"
          ? (co.signalLabel === "STRONG BUY" || co.signalLabel === "BUY")
          : (co.signalLabel === "STRONG SELL" || co.signalLabel === "REDUCE");
      }
      distText = triggered ? "MATCHED" : "Waiting";
    } else {
      const cur = co[meta.field];
      curText = formatAlertVal(cur, meta.unit);
      targetText = `${meta.label} ${formatAlertVal(thr, meta.unit)}`;
      if (enabled && cur != null && thr != null && Number.isFinite(thr)) {
        triggered = meta.cmp === "lte" ? cur <= thr : cur >= thr;
        if (triggered) {
          distText = "TRIGGERED";
        } else if (thr !== 0) {
          const gap = ((cur - thr) / Math.abs(thr)) * 100;
          distText = `${gap > 0 ? "+" : ""}${gap.toFixed(1)}%`;
        }
      }
    }
    return { meta, co, triggered, curText, distText, targetText };
  }

  async function loadAlerts() {
    try {
      const res = await fetch("/api/alerts");
      if (!res.ok) return;
      const data = await res.json();
      state.alerts = Array.isArray(data.alerts) ? data.alerts : [];
    } catch (_) {
      state.alerts = [];
    }
  }

  async function saveAlerts() {
    try {
      await fetch("/api/alerts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ alerts: state.alerts })
      });
    } catch (_) { }
  }

  function evaluateAllAlerts(sendDesktopNotice = false) {
    const evals = state.alerts.map((a) => ({ alert: a, res: evaluateAlert(a) }));
    const triggered = evals.filter((x) => x.alert.enabled !== false && x.res.triggered);
    const activeCount = state.alerts.filter((a) => a.enabled !== false).length;
    const watching = activeCount - triggered.length;
    const priceCnt = evals.filter((x) => x.res.meta.kind === "price").length;
    const fundCnt = evals.length - priceCnt;

    const badge = $("nav-alert-badge");
    if (badge) {
      badge.textContent = triggered.length > 0 ? `${triggered.length} Hit` : String(state.alerts.length);
      badge.className = `tab-badge ${triggered.length > 0 ? "badge-trig" : (state.alerts.length ? "badge-watch" : "")}`;
    }

    if ($("alert-kpi-total")) $("alert-kpi-total").textContent = fmtInt(state.alerts.length);
    if ($("alert-kpi-triggered")) $("alert-kpi-triggered").textContent = fmtInt(triggered.length);
    if ($("alert-kpi-watching")) $("alert-kpi-watching").textContent = fmtInt(Math.max(0, watching));
    if ($("alert-kpi-split")) $("alert-kpi-split").textContent = `${priceCnt} / ${fundCnt}`;

    if (sendDesktopNotice && state.alertNotify && triggered.length && "Notification" in window && Notification.permission === "granted") {
      const topHit = triggered[0];
      new Notification(`Alert Triggered: ${topHit.alert.symbol}`, {
        body: `${topHit.res.targetText} (Current: ${topHit.res.curText})${triggered.length > 1 ? ` +${triggered.length - 1} more` : ""}`
      });
    }

    renderAlertsView(evals, triggered);
  }

  function renderAlertsView(evals, triggered) {
    const trigEl = $("alerts-triggered-list");
    const tbody = $("alerts-table-body");
    if (!trigEl || !tbody) return;

    if (!triggered.length) {
      trigEl.innerHTML = `<div class="muted">${state.alerts.length ? "No alert conditions are currently triggered. Rules will trigger live on price updates." : "No watchlist alerts configured yet — add a stock rule in the left sidebar or click + Alert inside any company drawer."}</div>`;
    } else {
      trigEl.innerHTML = triggered.map(({ alert, res }) => {
        const c = res.co;
        return `
          <div class="alert-card" data-id="${escapeHtml(c ? c.id : "")}">
            <div class="alert-card-head">
              <div><strong>${escapeHtml(alert.symbol)}</strong> <span class="muted">${escapeHtml(c ? c.name : "")}</span></div>
              <span class="alert-pill alert-pill-hit">TRIGGERED</span>
            </div>
            <div style="font-size:12px;"><strong>${escapeHtml(res.targetText)}</strong> · Live: <strong>${escapeHtml(res.curText)}</strong></div>
            <div class="muted">${c ? `Price ${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"} · ROCE ${fmtPct(c.roce)} · FII ${fmtPct(c.fiiHoldingPct)}` : ""}${alert.note ? " · " + escapeHtml(alert.note) : ""}</div>
          </div>`;
      }).join("");
      trigEl.querySelectorAll(".alert-card[data-id]").forEach((card) => {
        card.addEventListener("click", () => {
          const co = state.all.find((x) => x.id === card.getAttribute("data-id"));
          if (co) openCompanyDrawer(co);
        });
      });
    }

    const filterMode = $("a-filter") ? $("a-filter").value : "ALL";
    const rowsToShow = evals.filter(({ alert, res }) => {
      if (filterMode === "TRIGGERED") return alert.enabled !== false && res.triggered;
      if (filterMode === "WATCHING") return alert.enabled !== false && !res.triggered;
      return true;
    });

    if ($("alerts-range-info")) {
      $("alerts-range-info").textContent = `Showing ${rowsToShow.length} of ${state.alerts.length} watchlist alert rule${state.alerts.length === 1 ? "" : "s"}`;
    }

    if (!rowsToShow.length) {
      tbody.innerHTML = `<tr><td colspan="12" class="muted" style="text-align:center;padding:18px;">No alert rules match the current filter.</td></tr>`;
      return;
    }

    tbody.innerHTML = rowsToShow.map(({ alert, res }) => {
      const c = res.co;
      const paused = alert.enabled === false;
      const statusHtml = paused
        ? '<span class="alert-pill alert-pill-paused">PAUSED</span>'
        : (res.triggered ? '<span class="alert-pill alert-pill-hit">TRIGGERED</span>' : '<span class="alert-pill alert-pill-watch">WATCHING</span>');
      return `<tr data-id="${escapeHtml(c ? c.id : "")}">
        <td class="sticky-col">
          <div class="co-sym">${escapeHtml(alert.symbol)}</div>
          <div class="co-name">${escapeHtml(c ? c.name : "Not matched")}</div>
        </td>
        <td>${c ? exchangeBadge(c.exchange) : "—"}</td>
        <td><strong>${escapeHtml(res.targetText)}</strong></td>
        <td class="num"><strong>${escapeHtml(res.curText)}</strong></td>
        <td class="num ${res.triggered ? "warn" : ""}">${escapeHtml(res.distText)}</td>
        <td class="num">${c && c.price != null ? "₹" + fmtNum(c.price, 2) : "—"}</td>
        <td class="num ${c ? colorClass(c.changePct) : ""}">${c && c.changePct != null ? (c.changePct > 0 ? "+" : "") + c.changePct.toFixed(2) + "%" : "—"}</td>
        <td class="num">${c ? `${fmtPct(c.fiiHoldingPct)} / ${fmtPct(c.roce)}` : "—"}</td>
        <td>${c && c.signalLabel ? signalBadgeHtml(c.signalLabel) : "—"}</td>
        <td>${statusHtml}</td>
        <td>${escapeHtml(alert.note || "—")}</td>
        <td>
          <div class="alert-actions">
            <button type="button" class="btn btn-secondary btn-sm btn-alert-toggle" data-aid="${escapeHtml(alert.id)}">${paused ? "Resume" : "Pause"}</button>
            <button type="button" class="btn btn-ghost btn-sm btn-alert-del" data-aid="${escapeHtml(alert.id)}" title="Delete alert">✕</button>
          </div>
        </td>
      </tr>`;
    }).join("");

    tbody.querySelectorAll("tr").forEach((tr) => {
      tr.addEventListener("click", (e) => {
        if (e.target.closest("button")) return;
        const co = state.all.find((x) => x.id === tr.getAttribute("data-id"));
        if (co) openCompanyDrawer(co);
      });
    });
    tbody.querySelectorAll(".btn-alert-toggle").forEach((b) => {
      b.addEventListener("click", async (e) => {
        e.stopPropagation();
        const item = state.alerts.find((x) => x.id === b.getAttribute("data-aid"));
        if (item) {
          item.enabled = item.enabled === false;
          await saveAlerts();
          evaluateAllAlerts(false);
        }
      });
    });
    tbody.querySelectorAll(".btn-alert-del").forEach((b) => {
      b.addEventListener("click", async (e) => {
        e.stopPropagation();
        const aid = b.getAttribute("data-aid");
        state.alerts = state.alerts.filter((x) => x.id !== aid);
        await saveAlerts();
        evaluateAllAlerts(false);
      });
    });
  }

  function updateAlertThresholdState() {
    const rule = $("a-rule") ? $("a-rule").value : "price_lte";
    const needsNum = rule !== "signal_buy" && rule !== "signal_sell";
    if ($("a-threshold-wrap")) $("a-threshold-wrap").style.opacity = needsNum ? "1" : "0.45";
    if ($("a-threshold")) $("a-threshold").disabled = !needsNum;
  }

  async function addAlertFromSidebar() {
    const symRaw = ($("a-symbol").value || "").trim();
    const rule = $("a-rule").value;
    const meta = ALERT_RULES[rule];
    const thrVal = $("a-threshold").value.trim();
    const note = ($("a-note").value || "").trim();
    const fb = $("a-form-feedback");

    const co = findCompanyByQuery(symRaw);
    if (!co) {
      fb.textContent = "Enter a valid NSE/BSE symbol or company name.";
      fb.style.color = "var(--red)";
      return;
    }
    const needsNum = meta.cmp !== "buy" && meta.cmp !== "sell";
    const num = needsNum ? Number(thrVal) : null;
    if (needsNum && (thrVal === "" || !Number.isFinite(num))) {
      fb.textContent = "Enter a valid target numeric threshold.";
      fb.style.color = "var(--red)";
      return;
    }

    state.alerts.unshift({
      id: "al_" + Date.now() + "_" + Math.random().toString(36).slice(2, 6),
      symbol: co.primarySymbol || symRaw.toUpperCase(),
      rule,
      threshold: num,
      note,
      enabled: true,
      createdAt: new Date().toISOString().slice(0, 19)
    });
    await saveAlerts();
    evaluateAllAlerts(false);
    $("a-threshold").value = "";
    $("a-note").value = "";
    fb.textContent = `Added alert for ${co.primarySymbol}`;
    fb.style.color = "var(--green)";
  }

  function fmtDelta(v) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`;
  }

  function applyFiiFilters() {
    if (!$("fii-search")) return;
    const q = $("fii-search").value.trim().toLowerCase();
    const flow = $("fii-flow-preset").value;
    const ex = $("fii-exchange").value;
    const sector = $("fii-sector").value;
    const mcapTier = $("fii-mcap").value;

    const fiiChgMin = readNumericInput("fii-chg3m-min");
    const fiiChgMax = readNumericInput("fii-chg3m-max");
    const diiChgMin = readNumericInput("dii-chg3m-min");
    const diiChgMax = readNumericInput("dii-chg3m-max");
    const fiiHoldMin = readNumericInput("fii-hold-min");
    const diiHoldMin = readNumericInput("dii-hold-min");
    const pMin = readNumericInput("fii-price-min");
    const pMax = readNumericInput("fii-price-max");

    state.fiiFiltered = state.all.filter((c) => {
      if (q) {
        const hay = `${c.primarySymbol || ""} ${c.nseSymbol || ""} ${c.bseSymbol || ""} ${c.bseCode || ""} ${c.isin || ""} ${c.name || ""} ${c.industry || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (ex === "NSE_ALL" && !c.nseSymbol) return false;
      if (ex === "BSE_ALL" && !c.bseCode && !c.bseSymbol) return false;
      if ((ex === "NSE & BSE" || ex === "NSE" || ex === "BSE") && c.exchange !== ex) return false;
      if (sector !== "ALL" && c.sector !== sector) return false;

      const mc = c.marketCapCr;
      if (mcapTier === "GT500" && (mc == null || mc < 500)) return false;
      if (mcapTier === "LARGE" && (mc == null || mc <= 20000)) return false;
      if (mcapTier === "MID" && (mc == null || mc <= 5000 || mc > 20000)) return false;
      if (mcapTier === "SMALL" && (mc == null || mc < 500 || mc > 5000)) return false;
      if (mcapTier === "MICRO" && (mc == null || mc >= 500)) return false;

      const f3 = c.fiiChange3MPct;
      const d3 = c.diiChange3MPct;
      if (flow === "BOTH_BUY_3M" && (f3 == null || d3 == null || f3 <= 0 || d3 <= 0)) return false;
      if (flow === "BOTH_SELL_3M" && (f3 == null || d3 == null || f3 >= 0 || d3 >= 0)) return false;
      if (flow === "FII_ACCUM_3M" && (f3 == null || f3 < 1)) return false;
      if (flow === "FII_EXIT_3M" && (f3 == null || f3 > -1)) return false;
      if (flow === "DII_ACCUM_3M" && (d3 == null || d3 < 1)) return false;
      if (flow === "DII_EXIT_3M" && (d3 == null || d3 > -1)) return false;
      if (flow === "FII_SELL_DII_BUY" && (f3 == null || d3 == null || f3 >= 0 || d3 <= 0)) return false;
      if (flow === "FII_BUY_DII_SELL" && (f3 == null || d3 == null || f3 <= 0 || d3 >= 0)) return false;

      if (fiiChgMin != null && (f3 == null || f3 < fiiChgMin)) return false;
      if (fiiChgMax != null && (f3 == null || f3 > fiiChgMax)) return false;
      if (diiChgMin != null && (d3 == null || d3 < diiChgMin)) return false;
      if (diiChgMax != null && (d3 == null || d3 > diiChgMax)) return false;
      if (fiiHoldMin != null && (c.fiiHoldingPct == null || c.fiiHoldingPct < fiiHoldMin)) return false;
      if (diiHoldMin != null && (c.diiHoldingPct == null || c.diiHoldingPct < diiHoldMin)) return false;
      if (pMin != null && (c.price == null || c.price < pMin)) return false;
      if (pMax != null && (c.price == null || c.price > pMax)) return false;
      return true;
    });

    const list = state.fiiFiltered;
    const withData = list.filter((c) => c.fiiChange3MPct != null || c.diiChange3MPct != null).length;
    const fiiUp = list.filter((c) => c.fiiChange3MPct != null && c.fiiChange3MPct > 0).length;
    const fiiDown = list.filter((c) => c.fiiChange3MPct != null && c.fiiChange3MPct < 0).length;
    const diiUp = list.filter((c) => c.diiChange3MPct != null && c.diiChange3MPct > 0).length;
    const diiDown = list.filter((c) => c.diiChange3MPct != null && c.diiChange3MPct < 0).length;
    const bothBuy = list.filter((c) => c.fiiChange3MPct > 0 && c.diiChange3MPct > 0).length;
    const bothSell = list.filter((c) => c.fiiChange3MPct < 0 && c.diiChange3MPct < 0).length;

    $("fii-kpi-count").textContent = fmtInt(list.length);
    $("fii-kpi-withdata").textContent = `${fmtInt(withData)} with 3M change data`;
    $("fii-kpi-up").textContent = fmtInt(fiiUp);
    $("fii-kpi-down").textContent = `${fmtInt(fiiDown)} decreased`;
    $("dii-kpi-up").textContent = fmtInt(diiUp);
    $("dii-kpi-down").textContent = `${fmtInt(diiDown)} decreased`;
    $("both-kpi-buy").textContent = fmtInt(bothBuy);
    $("both-kpi-sell").textContent = fmtInt(bothSell);

    sortFii();
    state.fiiPage = 1;
    renderFiiHighlights(list);
    renderFiiTable();
  }

  function sortFii() {
    const key = state.fiiSortKey;
    const mult = state.fiiSortDir === "asc" ? 1 : -1;
    state.fiiFiltered.sort((a, b) => {
      const va = a[key];
      const vb = b[key];
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === "string" || typeof vb === "string") {
        return String(va).localeCompare(String(vb)) * mult;
      }
      return (Number(va) - Number(vb)) * mult;
    });
  }

  function renderFiiHighlights(list) {
    const liq = list.filter((c) => c.instChange3MPct != null && (c.marketCapCr == null || c.marketCapCr >= 500));
    const pool = liq.length >= 5 ? liq : list.filter((c) => c.instChange3MPct != null);
    const buys = [...pool].filter((c) => c.instChange3MPct > 0).sort((a, b) => b.instChange3MPct - a.instChange3MPct).slice(0, 5);
    const sells = [...pool].filter((c) => c.instChange3MPct < 0).sort((a, b) => a.instChange3MPct - b.instChange3MPct).slice(0, 5);

    const mkCard = (c, isBuy) => `
      <div class="conv-item" data-id="${escapeHtml(c.id)}">
        <div class="conv-top">
          <div class="conv-title">${escapeHtml(c.primarySymbol)} <span class="muted" style="font-weight:500;">${escapeHtml(c.name)}</span></div>
          <span class="sig-pill ${isBuy ? "sig-pill-strong-buy" : "sig-pill-strong-sell"}">Net ${fmtDelta(c.instChange3MPct)}</span>
        </div>
        <div class="conv-metrics">
          ${escapeHtml(c.exchange)} · MCap ${fmtCr(c.marketCapCr)} · Price ${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"} · FII ${fmtPct(c.fiiHoldingPct)} (<strong>${fmtDelta(c.fiiChange3MPct)}</strong>) · DII ${fmtPct(c.diiHoldingPct)} (<strong>${fmtDelta(c.diiChange3MPct)}</strong>)
        </div>
      </div>`;

    $("top-fii-buy-list").innerHTML = buys.length ? buys.map((c) => mkCard(c, true)).join("") : '<div class="muted">No net FII+DII accumulation in current filter.</div>';
    $("top-fii-sell-list").innerHTML = sells.length ? sells.map((c) => mkCard(c, false)).join("") : '<div class="muted">No net FII+DII reduction in current filter.</div>';

    document.querySelectorAll("#view-fii .conv-item").forEach((el) => {
      el.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === el.getAttribute("data-id"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function renderFiiTable() {
    const total = state.fiiFiltered.length;
    const totalPages = Math.max(1, Math.ceil(total / state.fiiPageSize));
    if (state.fiiPage > totalPages) state.fiiPage = totalPages;

    const startIdx = (state.fiiPage - 1) * state.fiiPageSize;
    const endIdx = Math.min(total, startIdx + state.fiiPageSize);
    const slice = state.fiiFiltered.slice(startIdx, endIdx);

    $("fii-range-info").textContent = total
      ? `Showing ${fmtInt(startIdx + 1)}–${fmtInt(endIdx)} of ${fmtInt(total)} companies`
      : "No companies match active FII/DII filters";
    $("fii-page-indicator").textContent = `Page ${state.fiiPage} / ${totalPages}`;
    $("btn-fii-prev").disabled = state.fiiPage <= 1;
    $("btn-fii-next").disabled = state.fiiPage >= totalPages;

    document.querySelectorAll("#fii-table thead th[data-fii-sort]").forEach((th) => {
      th.classList.remove("sorted-asc", "sorted-desc");
      if (th.getAttribute("data-fii-sort") === state.fiiSortKey) {
        th.classList.add(state.fiiSortDir === "asc" ? "sorted-asc" : "sorted-desc");
      }
    });

    const tbody = $("fii-table-body");
    tbody.innerHTML = slice.map((c) => `
      <tr data-id="${escapeHtml(c.id)}">
        <td class="sticky-col">
          <div class="co-sym">${escapeHtml(c.primarySymbol || "—")}</div>
          <div class="co-name" title="${escapeHtml(c.name)}">${escapeHtml(c.name || "—")}</div>
          <div class="co-codes">${escapeHtml(c.sector || "—")}</div>
        </td>
        <td>${exchangeBadge(c.exchange)}</td>
        <td class="num">${c.marketCapCr != null ? fmtInt(c.marketCapCr) : "—"}</td>
        <td class="num">${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"}</td>
        <td class="num">${fmtPct(c.fiiHoldingPct)}</td>
        <td class="num ${colorClass(c.fiiChange3MPct)}"><strong>${fmtDelta(c.fiiChange3MPct)}</strong></td>
        <td class="num ${colorClass(c.fiiChange6MPct)}">${fmtDelta(c.fiiChange6MPct)}</td>
        <td class="num">${fmtPct(c.diiHoldingPct)}</td>
        <td class="num ${colorClass(c.diiChange3MPct)}"><strong>${fmtDelta(c.diiChange3MPct)}</strong></td>
        <td class="num ${colorClass(c.diiChange6MPct)}">${fmtDelta(c.diiChange6MPct)}</td>
        <td class="num ${colorClass(c.instChange3MPct)}"><strong>${fmtDelta(c.instChange3MPct)}</strong></td>
        <td class="num">${fmtPct(c.mfHoldingPct)}</td>
        <td class="num ${colorClass(c.mfChange3MPct)}">${fmtDelta(c.mfChange3MPct)}</td>
        <td class="num">${fmtPct(c.promoterHoldingPct)}</td>
        <td class="num ${colorClass(c.promoterChange3MPct)}">${fmtDelta(c.promoterChange3MPct)}</td>
        <td class="num">${fmtPct(c.insuranceHoldingPct)}</td>
        <td class="num">${fmtPct(c.roce)}</td>
      </tr>`).join("");

    tbody.querySelectorAll("tr").forEach((tr) => {
      tr.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === tr.getAttribute("data-id"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function exportFiiCsv() {
    if (!state.fiiFiltered.length) return;
    const cols = [
      "primarySymbol", "name", "exchange", "nseSymbol", "bseCode", "sector", "marketCapCr", "price",
      "fiiHoldingPct", "fiiChange3MPct", "fiiChange6MPct", "diiHoldingPct", "diiChange3MPct", "diiChange6MPct",
      "instChange3MPct", "instChange6MPct", "mfHoldingPct", "mfChange3MPct", "mfChange6MPct",
      "promoterHoldingPct", "promoterChange3MPct", "promoterChange6MPct", "insuranceHoldingPct", "roce", "peRatio"
    ];
    const esc = (v) => {
      if (v == null) return "";
      const s = String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [cols.join(",")];
    for (const c of state.fiiFiltered) {
      lines.push(cols.map((k) => esc(c[k])).join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `india_fii_dii_changes_${state.fiiFiltered.length}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function pledgeRiskBadge(c) {
    const p = c.promoterPledgedOfHoldingPct;
    if (p == null) return '<span class="sig-pill sig-pill-hold">No Data</span>';
    if (p === 0) return '<span class="sig-pill sig-pill-strong-buy">Clean 0%</span>';
    if (p >= 50) return '<span class="sig-pill sig-pill-strong-sell">Critical ≥50%</span>';
    if (p >= 25) return '<span class="sig-pill sig-pill-reduce">High 25–50%</span>';
    if (p >= 10) return '<span class="sig-pill alert-pill-hit">Moderate 10–25%</span>';
    return '<span class="sig-pill sig-pill-buy">Low &lt;10%</span>';
  }

  function applyPledgeFilters() {
    if (!$("pl-search")) return;
    const q = $("pl-search").value.trim().toLowerCase();
    const tier = $("pl-tier").value;
    const ex = $("pl-exchange").value;
    const sector = $("pl-sector").value;
    const mcapTier = $("pl-mcap").value;

    const pctMin = readNumericInput("pl-pct-min");
    const pctMax = readNumericInput("pl-pct-max");
    const promMin = readNumericInput("pl-prom-min");
    const valMin = readNumericInput("pl-val-min");
    const pMin = readNumericInput("pl-price-min");
    const pMax = readNumericInput("pl-price-max");

    state.pledgeFiltered = state.all.filter((c) => {
      if (q) {
        const hay = `${c.primarySymbol || ""} ${c.nseSymbol || ""} ${c.bseSymbol || ""} ${c.bseCode || ""} ${c.isin || ""} ${c.name || ""} ${c.industry || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (ex === "NSE_ALL" && !c.nseSymbol) return false;
      if (ex === "BSE_ALL" && !c.bseCode && !c.bseSymbol) return false;
      if ((ex === "NSE & BSE" || ex === "NSE" || ex === "BSE") && c.exchange !== ex) return false;
      if (sector !== "ALL" && c.sector !== sector) return false;

      const mc = c.marketCapCr;
      if (mcapTier === "GT500" && (mc == null || mc < 500)) return false;
      if (mcapTier === "LARGE" && (mc == null || mc <= 20000)) return false;
      if (mcapTier === "MID" && (mc == null || mc <= 5000 || mc > 20000)) return false;
      if (mcapTier === "SMALL" && (mc == null || mc < 500 || mc > 5000)) return false;
      if (mcapTier === "MICRO" && (mc == null || mc >= 500)) return false;

      const pl = c.promoterPledgedOfHoldingPct;
      if (tier === "PLEDGED_ANY" && (pl == null || pl <= 0)) return false;
      if (tier === "CRITICAL" && (pl == null || pl < 50)) return false;
      if (tier === "HIGH" && (pl == null || pl < 25 || pl >= 50)) return false;
      if (tier === "MODERATE" && (pl == null || pl < 10 || pl >= 25)) return false;
      if (tier === "LOW" && (pl == null || pl <= 0 || pl >= 10)) return false;
      if (tier === "CLEAN" && (pl == null || pl !== 0 || c.promoterHoldingPct == null || c.promoterHoldingPct <= 0)) return false;
      if (tier === "DOUBLE_RISK" && (pl == null || pl < 25 || c.debtToEquity == null || c.debtToEquity < 1)) return false;

      if (pctMin != null && (pl == null || pl < pctMin)) return false;
      if (pctMax != null && (pl == null || pl > pctMax)) return false;
      if (promMin != null && (c.promoterHoldingPct == null || c.promoterHoldingPct < promMin)) return false;
      if (valMin != null && (c.pledgedValueCr == null || c.pledgedValueCr < valMin)) return false;
      if (pMin != null && (c.price == null || c.price < pMin)) return false;
      if (pMax != null && (c.price == null || c.price > pMax)) return false;
      return true;
    });

    const list = state.pledgeFiltered;
    const withProm = list.filter((c) => c.promoterHoldingPct != null).length;
    const cleanCnt = list.filter((c) => c.promoterHoldingPct > 0 && c.promoterPledgedOfHoldingPct === 0).length;
    const anyCnt = list.filter((c) => c.promoterPledgedOfHoldingPct != null && c.promoterPledgedOfHoldingPct > 0).length;
    const critCnt = list.filter((c) => c.promoterPledgedOfHoldingPct != null && c.promoterPledgedOfHoldingPct >= 50).length;
    const totalPledCr = list.reduce((acc, c) => acc + (c.pledgedValueCr || 0), 0);

    $("pl-kpi-total").textContent = fmtInt(list.length);
    $("pl-kpi-withprom").textContent = `${fmtInt(withProm)} with promoter data`;
    $("pl-kpi-clean").textContent = fmtInt(cleanCnt);
    $("pl-kpi-any").textContent = fmtInt(anyCnt);
    $("pl-kpi-crit").textContent = fmtInt(critCnt);
    $("pl-kpi-val").textContent = fmtCr(totalPledCr);

    sortPledge();
    state.pledgePage = 1;
    renderPledgeHighlights(list);
    renderPledgeTable();
  }

  function sortPledge() {
    const key = state.pledgeSortKey;
    const mult = state.pledgeSortDir === "asc" ? 1 : -1;
    state.pledgeFiltered.sort((a, b) => {
      const va = a[key];
      const vb = b[key];
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === "string" || typeof vb === "string") {
        return String(va).localeCompare(String(vb)) * mult;
      }
      if (va === vb && key === "promoterPledgedOfHoldingPct") {
        return (b.marketCapCr || 0) - (a.marketCapCr || 0);
      }
      return (Number(va) - Number(vb)) * mult;
    });
  }

  function renderPledgeHighlights(list) {
    const pledged = list.filter((c) => c.promoterPledgedOfHoldingPct != null && c.promoterPledgedOfHoldingPct > 0);
    const liqPct = pledged.filter((c) => c.marketCapCr == null || c.marketCapCr >= 500);
    const topPct = [...(liqPct.length >= 5 ? liqPct : pledged)]
      .sort((a, b) => (b.promoterPledgedOfHoldingPct - a.promoterPledgedOfHoldingPct) || ((b.marketCapCr || 0) - (a.marketCapCr || 0)))
      .slice(0, 5);
    const topVal = [...pledged]
      .filter((c) => c.pledgedValueCr != null && c.pledgedValueCr > 0)
      .sort((a, b) => b.pledgedValueCr - a.pledgedValueCr)
      .slice(0, 5);

    const mkCard = (c, badgeTxt) => `
      <div class="conv-item" data-id="${escapeHtml(c.id)}">
        <div class="conv-top">
          <div class="conv-title">${escapeHtml(c.primarySymbol)} <span class="muted" style="font-weight:500;">${escapeHtml(c.name)}</span></div>
          <span class="sig-pill ${c.promoterPledgedOfHoldingPct >= 50 ? "sig-pill-strong-sell" : "sig-pill-reduce"}">${badgeTxt}</span>
        </div>
        <div class="conv-metrics">
          ${escapeHtml(c.exchange)} · MCap ${fmtCr(c.marketCapCr)} · Prom ${fmtPct(c.promoterHoldingPct)} · Pledged ${fmtPct(c.promoterPledgedOfHoldingPct)} (${fmtCr(c.pledgedValueCr)}) · D/E ${fmtNum(c.debtToEquity, 2)}
        </div>
      </div>`;

    $("top-pledge-pct-list").innerHTML = topPct.length
      ? topPct.map((c) => mkCard(c, `${c.promoterPledgedOfHoldingPct.toFixed(1)}% Pledged`)).join("")
      : '<div class="muted">No pledged companies in current filter.</div>';
    $("top-pledge-val-list").innerHTML = topVal.length
      ? topVal.map((c) => mkCard(c, fmtCr(c.pledgedValueCr))).join("")
      : '<div class="muted">No pledged value exposure in current filter.</div>';

    document.querySelectorAll("#view-pledge .conv-item").forEach((el) => {
      el.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === el.getAttribute("data-id"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function renderPledgeTable() {
    const total = state.pledgeFiltered.length;
    const totalPages = Math.max(1, Math.ceil(total / state.pledgePageSize));
    if (state.pledgePage > totalPages) state.pledgePage = totalPages;

    const startIdx = (state.pledgePage - 1) * state.pledgePageSize;
    const endIdx = Math.min(total, startIdx + state.pledgePageSize);
    const slice = state.pledgeFiltered.slice(startIdx, endIdx);

    $("pl-range-info").textContent = total
      ? `Showing ${fmtInt(startIdx + 1)}–${fmtInt(endIdx)} of ${fmtInt(total)} companies`
      : "No companies match active pledge filters";
    $("pl-page-indicator").textContent = `Page ${state.pledgePage} / ${totalPages}`;
    $("btn-pl-prev").disabled = state.pledgePage <= 1;
    $("btn-pl-next").disabled = state.pledgePage >= totalPages;

    document.querySelectorAll("#pledge-table thead th[data-pl-sort]").forEach((th) => {
      th.classList.remove("sorted-asc", "sorted-desc");
      if (th.getAttribute("data-pl-sort") === state.pledgeSortKey) {
        th.classList.add(state.pledgeSortDir === "asc" ? "sorted-asc" : "sorted-desc");
      }
    });

    const tbody = $("pledge-table-body");
    tbody.innerHTML = slice.map((c) => {
      const pl = c.promoterPledgedOfHoldingPct;
      const plCls = pl != null && pl >= 50 ? "neg" : pl != null && pl > 0 ? "warn" : (pl === 0 ? "pos" : "");
      return `<tr data-id="${escapeHtml(c.id)}">
        <td class="sticky-col">
          <div class="co-sym">${escapeHtml(c.primarySymbol || "—")}</div>
          <div class="co-name" title="${escapeHtml(c.name)}">${escapeHtml(c.name || "—")}</div>
          <div class="co-codes">${escapeHtml(c.sector || "—")}</div>
        </td>
        <td>${exchangeBadge(c.exchange)}</td>
        <td class="num">${c.marketCapCr != null ? fmtInt(c.marketCapCr) : "—"}</td>
        <td class="num">${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"}</td>
        <td class="num">${fmtPct(c.promoterHoldingPct)}</td>
        <td class="num ${plCls}"><strong>${fmtPct(pl)}</strong></td>
        <td class="num">${fmtPct(c.promoterPledgedTotalPct)}</td>
        <td class="num">${fmtPct(c.unpledgedPromoterPct)}</td>
        <td class="num">${c.pledgedValueCr != null ? fmtInt(c.pledgedValueCr) : "—"}</td>
        <td class="num ${colorClass(c.promoterChange3MPct)}">${fmtDelta(c.promoterChange3MPct)}</td>
        <td class="num ${colorClass(c.promoterChange6MPct)}">${fmtDelta(c.promoterChange6MPct)}</td>
        <td class="num">${fmtNum(c.debtToEquity, 2)}</td>
        <td class="num">${fmtPct(c.roce)}</td>
        <td>${pledgeRiskBadge(c)}</td>
      </tr>`;
    }).join("");

    tbody.querySelectorAll("tr").forEach((tr) => {
      tr.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === tr.getAttribute("data-id"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function exportPledgeCsv() {
    if (!state.pledgeFiltered.length) return;
    const cols = [
      "primarySymbol", "name", "exchange", "nseSymbol", "bseCode", "sector", "marketCapCr", "price",
      "promoterHoldingPct", "promoterPledgedOfHoldingPct", "promoterPledgedTotalPct", "unpledgedPromoterPct",
      "pledgedValueCr", "promoterChange3MPct", "promoterChange6MPct", "debtToEquity", "roce", "peRatio"
    ];
    const esc = (v) => {
      if (v == null) return "";
      const s = String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [cols.join(",")];
    for (const c of state.pledgeFiltered) {
      lines.push(cols.map((k) => esc(c[k])).join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `india_promoter_pledge_data_${state.pledgeFiltered.length}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function unpledgeTierBadge(c) {
    const prom = c.promoterHoldingPct;
    const pl = c.promoterPledgedOfHoldingPct;
    if (prom == null || prom <= 0) return '<span class="sig-pill sig-pill-hold">No Prom / Institutional</span>';
    if (pl === 0) {
      return c.unpledgedPromoterPct >= 50
        ? '<span class="sig-pill sig-pill-strong-buy">Fortress ≥50% Clean</span>'
        : '<span class="sig-pill sig-pill-buy">100% Unpledged</span>';
    }
    if (pl != null && pl < 100) return '<span class="sig-pill alert-pill-hit">Partially Free</span>';
    return '<span class="sig-pill sig-pill-strong-sell">0% Free (Full Pledged)</span>';
  }

  function applyUnpledgeFilters() {
    if (!$("unpl-search")) return;
    const q = $("unpl-search").value.trim().toLowerCase();
    const tier = $("unpl-tier").value;
    const ex = $("unpl-exchange").value;
    const sector = $("unpl-sector").value;
    const mcapTier = $("unpl-mcap").value;

    const eqMin = readNumericInput("unpl-eq-min");
    const promFreeMin = readNumericInput("unpl-prom-min");
    const valMin = readNumericInput("unpl-val-min");
    const deMax = readNumericInput("unpl-de-max");
    const pMin = readNumericInput("unpl-price-min");
    const pMax = readNumericInput("unpl-price-max");

    state.unpledgeFiltered = state.all.filter((c) => {
      if (q) {
        const hay = `${c.primarySymbol || ""} ${c.nseSymbol || ""} ${c.bseSymbol || ""} ${c.bseCode || ""} ${c.isin || ""} ${c.name || ""} ${c.industry || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (ex === "NSE_ALL" && !c.nseSymbol) return false;
      if (ex === "BSE_ALL" && !c.bseCode && !c.bseSymbol) return false;
      if ((ex === "NSE & BSE" || ex === "NSE" || ex === "BSE") && c.exchange !== ex) return false;
      if (sector !== "ALL" && c.sector !== sector) return false;

      const mc = c.marketCapCr;
      if (mcapTier === "GT500" && (mc == null || mc < 500)) return false;
      if (mcapTier === "LARGE" && (mc == null || mc <= 20000)) return false;
      if (mcapTier === "MID" && (mc == null || mc <= 5000 || mc > 20000)) return false;
      if (mcapTier === "SMALL" && (mc == null || mc < 500 || mc > 5000)) return false;
      if (mcapTier === "MICRO" && (mc == null || mc >= 500)) return false;

      const pl = c.promoterPledgedOfHoldingPct;
      const prom = c.promoterHoldingPct;
      const unp = c.unpledgedPromoterPct;
      if (tier === "FULLY_UNPLEDGED" && (prom == null || prom <= 0 || pl !== 0)) return false;
      if (tier === "FORTRESS_50" && (unp == null || unp < 50 || pl !== 0)) return false;
      if (tier === "PARTIAL_FREE" && (pl == null || pl <= 0 || pl >= 100)) return false;
      if (tier === "ZERO_DEBT_CLEAN" && (prom == null || prom <= 0 || pl !== 0 || c.debtToEquity == null || c.debtToEquity > 0.5)) return false;
      if (tier === "VALUE_CLEAN" && (prom == null || prom <= 0 || pl !== 0 || c.roce == null || c.roce < 15 || c.peRatio == null || c.peRatio <= 0 || c.peRatio > 25)) return false;

      if (eqMin != null && (unp == null || unp < eqMin)) return false;
      if (promFreeMin != null && (c.unpledgedOfPromoterPct == null || c.unpledgedOfPromoterPct < promFreeMin)) return false;
      if (valMin != null && (c.unpledgedValueCr == null || c.unpledgedValueCr < valMin)) return false;
      if (deMax != null && (c.debtToEquity == null || c.debtToEquity > deMax)) return false;
      if (pMin != null && (c.price == null || c.price < pMin)) return false;
      if (pMax != null && (c.price == null || c.price > pMax)) return false;
      return true;
    });

    const list = state.unpledgeFiltered;
    const withData = list.filter((c) => c.unpledgedPromoterPct != null).length;
    const fullCnt = list.filter((c) => c.promoterHoldingPct > 0 && c.promoterPledgedOfHoldingPct === 0).length;
    const highSkinCnt = list.filter((c) => c.unpledgedPromoterPct != null && c.unpledgedPromoterPct >= 50 && c.promoterPledgedOfHoldingPct === 0).length;
    const partialCnt = list.filter((c) => c.promoterPledgedOfHoldingPct != null && c.promoterPledgedOfHoldingPct > 0 && c.promoterPledgedOfHoldingPct < 100).length;
    const totUnplCr = list.reduce((acc, c) => acc + (c.unpledgedValueCr || 0), 0);

    $("unpl-kpi-total").textContent = fmtInt(list.length);
    $("unpl-kpi-withdata").textContent = `${fmtInt(withData)} with unpledged data`;
    $("unpl-kpi-full").textContent = fmtInt(fullCnt);
    $("unpl-kpi-50").textContent = fmtInt(highSkinCnt);
    $("unpl-kpi-partial").textContent = fmtInt(partialCnt);
    $("unpl-kpi-val").textContent = fmtCr(totUnplCr);

    sortUnpledge();
    state.unpledgePage = 1;
    renderUnpledgeHighlights(list);
    renderUnpledgeTable();
  }

  function sortUnpledge() {
    const key = state.unpledgeSortKey;
    const mult = state.unpledgeSortDir === "asc" ? 1 : -1;
    state.unpledgeFiltered.sort((a, b) => {
      const va = a[key];
      const vb = b[key];
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === "string" || typeof vb === "string") {
        return String(va).localeCompare(String(vb)) * mult;
      }
      if (va === vb && key === "unpledgedPromoterPct") {
        return (b.marketCapCr || 0) - (a.marketCapCr || 0);
      }
      return (Number(va) - Number(vb)) * mult;
    });
  }

  function renderUnpledgeHighlights(list) {
    const clean = list.filter((c) => c.promoterHoldingPct > 0 && c.promoterPledgedOfHoldingPct === 0 && c.unpledgedPromoterPct != null);
    const liqClean = clean.filter((c) => c.marketCapCr == null || c.marketCapCr >= 500);
    const topPct = [...(liqClean.length >= 5 ? liqClean : clean)]
      .sort((a, b) => (b.unpledgedPromoterPct - a.unpledgedPromoterPct) || ((b.marketCapCr || 0) - (a.marketCapCr || 0)))
      .slice(0, 5);
    const topVal = [...clean]
      .filter((c) => c.unpledgedValueCr != null && c.unpledgedValueCr > 0)
      .sort((a, b) => b.unpledgedValueCr - a.unpledgedValueCr)
      .slice(0, 5);

    const mkCard = (c, badgeTxt) => `
      <div class="conv-item" data-id="${escapeHtml(c.id)}">
        <div class="conv-top">
          <div class="conv-title">${escapeHtml(c.primarySymbol)} <span class="muted" style="font-weight:500;">${escapeHtml(c.name)}</span></div>
          <span class="sig-pill sig-pill-strong-buy">${badgeTxt}</span>
        </div>
        <div class="conv-metrics">
          ${escapeHtml(c.exchange)} · MCap ${fmtCr(c.marketCapCr)} · Price ${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"} · Unpledged ${fmtPct(c.unpledgedPromoterPct)} (${fmtCr(c.unpledgedValueCr)}) · D/E ${fmtNum(c.debtToEquity, 2)}
        </div>
      </div>`;

    $("top-unpl-pct-list").innerHTML = topPct.length
      ? topPct.map((c) => mkCard(c, `${c.unpledgedPromoterPct.toFixed(1)}% Clean`)).join("")
      : '<div class="muted">No 100% unpledged shares match active filters.</div>';
    $("top-unpl-val-list").innerHTML = topVal.length
      ? topVal.map((c) => mkCard(c, fmtCr(c.unpledgedValueCr))).join("")
      : '<div class="muted">No unpledged market value matches active filters.</div>';

    document.querySelectorAll("#view-unpledge .conv-item").forEach((el) => {
      el.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === el.getAttribute("data-id"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function renderUnpledgeTable() {
    const total = state.unpledgeFiltered.length;
    const totalPages = Math.max(1, Math.ceil(total / state.unpledgePageSize));
    if (state.unpledgePage > totalPages) state.unpledgePage = totalPages;

    const startIdx = (state.unpledgePage - 1) * state.unpledgePageSize;
    const endIdx = Math.min(total, startIdx + state.unpledgePageSize);
    const slice = state.unpledgeFiltered.slice(startIdx, endIdx);

    $("unpl-range-info").textContent = total
      ? `Showing ${fmtInt(startIdx + 1)}–${fmtInt(endIdx)} of ${fmtInt(total)} companies`
      : "No companies match active unpledged filters";
    $("unpl-page-indicator").textContent = `Page ${state.unpledgePage} / ${totalPages}`;
    $("btn-unpl-prev").disabled = state.unpledgePage <= 1;
    $("btn-unpl-next").disabled = state.unpledgePage >= totalPages;

    document.querySelectorAll("#unpledge-table thead th[data-unpl-sort]").forEach((th) => {
      th.classList.remove("sorted-asc", "sorted-desc");
      if (th.getAttribute("data-unpl-sort") === state.unpledgeSortKey) {
        th.classList.add(state.unpledgeSortDir === "asc" ? "sorted-asc" : "sorted-desc");
      }
    });

    const tbody = $("unpledge-table-body");
    tbody.innerHTML = slice.map((c) => `
      <tr data-id="${escapeHtml(c.id)}">
        <td class="sticky-col">
          <div class="co-sym">${escapeHtml(c.primarySymbol || "—")}</div>
          <div class="co-name" title="${escapeHtml(c.name)}">${escapeHtml(c.name || "—")}</div>
          <div class="co-codes">${escapeHtml(c.sector || "—")}</div>
        </td>
        <td>${exchangeBadge(c.exchange)}</td>
        <td class="num">${c.marketCapCr != null ? fmtInt(c.marketCapCr) : "—"}</td>
        <td class="num">${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"}</td>
        <td class="num pos"><strong>${fmtPct(c.unpledgedPromoterPct)}</strong></td>
        <td class="num">${fmtPct(c.unpledgedOfPromoterPct)}</td>
        <td class="num">${c.unpledgedValueCr != null ? fmtInt(c.unpledgedValueCr) : "—"}</td>
        <td class="num">${fmtPct(c.promoterHoldingPct)}</td>
        <td class="num ${c.promoterPledgedOfHoldingPct > 0 ? "warn" : "pos"}">${fmtPct(c.promoterPledgedOfHoldingPct)}</td>
        <td class="num ${colorClass(c.promoterChange3MPct)}">${fmtDelta(c.promoterChange3MPct)}</td>
        <td class="num ${colorClass(c.promoterChange6MPct)}">${fmtDelta(c.promoterChange6MPct)}</td>
        <td class="num">${fmtNum(c.debtToEquity, 2)}</td>
        <td class="num">${fmtPct(c.roce)}</td>
        <td>${unpledgeTierBadge(c)}</td>
      </tr>`).join("");

    tbody.querySelectorAll("tr").forEach((tr) => {
      tr.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === tr.getAttribute("data-id"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function exportUnpledgeCsv() {
    if (!state.unpledgeFiltered.length) return;
    const cols = [
      "primarySymbol", "name", "exchange", "nseSymbol", "bseCode", "sector", "marketCapCr", "price",
      "unpledgedPromoterPct", "unpledgedOfPromoterPct", "unpledgedValueCr",
      "promoterHoldingPct", "promoterPledgedOfHoldingPct", "promoterPledgedTotalPct",
      "promoterChange3MPct", "promoterChange6MPct", "debtToEquity", "roce", "peRatio"
    ];
    const esc = (v) => {
      if (v == null) return "";
      const s = String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [cols.join(",")];
    for (const c of state.unpledgeFiltered) {
      lines.push(cols.map((k) => esc(c[k])).join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `india_unpledged_equity_data_${state.unpledgeFiltered.length}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function switchNewsRegion(region) {
    state.newsRegion = region;
    if ($("news-subtab-domestic")) $("news-subtab-domestic").classList.toggle("active", region === "domestic");
    if ($("news-subtab-international")) $("news-subtab-international").classList.toggle("active", region === "international");
    if ($("news-side-dom")) {
      $("news-side-dom").className = `btn btn-sm ${region === "domestic" ? "btn-primary" : "btn-secondary"}`;
    }
    if ($("news-side-intl")) {
      $("news-side-intl").className = `btn btn-sm ${region === "international" ? "btn-primary" : "btn-secondary"}`;
    }
    populateNewsSources();
    renderNewsView();
  }

  function populateNewsSources() {
    const sel = $("news-source");
    if (!sel || !state.newsData) return;
    const list = state.newsRegion === "international" ? (state.newsData.international || []) : (state.newsData.domestic || []);
    const sources = [...new Set(list.map((x) => x.source).filter(Boolean))].sort();
    const cur = sel.value;
    sel.innerHTML = '<option value="ALL">All Sources</option>';
    sources.forEach((s) => {
      const o = document.createElement("option");
      o.value = s;
      o.textContent = s;
      sel.appendChild(o);
    });
    if (sources.includes(cur)) sel.value = cur;
  }

  async function loadMarketNews(force = false) {
    if ($("news-updated-lbl")) $("news-updated-lbl").textContent = "Fetching live news feeds…";
    if ($("news-cards-list") && !state.newsData) {
      $("news-cards-list").innerHTML = '<div class="panel muted">Loading Domestic &amp; International market summaries…</div>';
    }
    try {
      const res = await fetch(`/api/news${force ? "?refresh=1" : ""}`);
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || "News load failed");
      state.newsData = data;
      state.newsLoaded = true;
      if ($("news-dom-cnt")) $("news-dom-cnt").textContent = fmtInt((data.domestic || []).length);
      if ($("news-intl-cnt")) $("news-intl-cnt").textContent = fmtInt((data.international || []).length);
      if ($("news-updated-lbl") && data.fetchedAt) {
        $("news-updated-lbl").textContent = `Updated: ${data.fetchedAt.replace("T", " ").slice(0, 19)}`;
      }
      populateNewsSources();
      renderNewsView();
    } catch (err) {
      if ($("news-updated-lbl")) $("news-updated-lbl").textContent = "News fetch failed";
      if ($("news-cards-list")) $("news-cards-list").innerHTML = '<div class="panel muted">Could not load live market news feeds. Click Refresh News to retry.</div>';
    }
  }

  function findMentionedCompanies(text) {
    if (!state.all || !state.all.length || !text) return [];
    const upper = text.toUpperCase();
    const hits = [];
    for (const c of state.all) {
      if (hits.length >= 3) break;
      if (!c.primarySymbol || (c.marketCapCr || 0) < 10000) continue;
      const sym = c.primarySymbol.toUpperCase();
      if (sym.length >= 4 && !/^(BANK|INDIA|POWER|STEEL|TECH|LIFE|HOME|STAR|GOLD|FAST|OIL)$/.test(sym)) {
        const re = new RegExp(`\\b${sym.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`);
        if (re.test(upper)) {
          hits.push(c);
          continue;
        }
      }
      if (c.name && c.name.length >= 8) {
        const shortName = c.name.replace(/\s+(Limited|Ltd\.?)$/i, "").trim().toUpperCase();
        if (shortName.length >= 6 && upper.includes(shortName)) {
          hits.push(c);
        }
      }
    }
    return hits;
  }

  function istDateKey(tsUnix) {
    if (!tsUnix || Number(tsUnix) <= 0) return "";
    return new Date((Number(tsUnix) + 19800) * 1000).toISOString().slice(0, 10);
  }

  function shiftIstDateKey(daysAgo = 0) {
    const istNowMs = Date.now() + 19800 * 1000 - daysAgo * 86400 * 1000;
    return new Date(istNowMs).toISOString().slice(0, 10);
  }

  function applyNewsDatePreset() {
    const preset = $("news-date-preset") ? $("news-date-preset").value : "ALL";
    const fromEl = $("news-date-from");
    const toEl = $("news-date-to");
    if (!fromEl || !toEl) return;
    if (preset === "ALL") {
      fromEl.value = "";
      toEl.value = "";
    } else if (preset === "TODAY") {
      const t = shiftIstDateKey(0);
      fromEl.value = t;
      toEl.value = t;
    } else if (preset === "24H") {
      fromEl.value = shiftIstDateKey(1);
      toEl.value = shiftIstDateKey(0);
    } else if (preset === "3D") {
      fromEl.value = shiftIstDateKey(2);
      toEl.value = shiftIstDateKey(0);
    } else if (preset === "7D") {
      fromEl.value = shiftIstDateKey(6);
      toEl.value = shiftIstDateKey(0);
    }
    renderNewsView();
  }

  function renderNewsView() {
    if (!state.newsData || !$("news-cards-list")) return;
    const isIntl = state.newsRegion === "international";
    const allList = isIntl ? (state.newsData.international || []) : (state.newsData.domestic || []);
    const digest = (isIntl ? state.newsData.internationalDigest : state.newsData.domesticDigest) || {};

    const q = ($("news-search") ? $("news-search").value : "").trim().toLowerCase();
    const topic = $("news-topic") ? $("news-topic").value : "ALL";
    const sentiment = $("news-sentiment") ? $("news-sentiment").value : "ALL";
    const source = $("news-source") ? $("news-source").value : "ALL";
    const datePreset = $("news-date-preset") ? $("news-date-preset").value : "ALL";
    const dateFrom = $("news-date-from") ? $("news-date-from").value : "";
    const dateTo = $("news-date-to") ? $("news-date-to").value : "";
    const nowUnix = Math.floor(Date.now() / 1000);
    const hasDateFilter = datePreset !== "ALL" || Boolean(dateFrom) || Boolean(dateTo);

    const filtered = allList.filter((item) => {
      if (topic !== "ALL" && item.topic !== topic) return false;
      if (sentiment !== "ALL" && item.sentiment !== sentiment) return false;
      if (source !== "ALL" && item.source !== source) return false;
      if (hasDateFilter) {
        const ts = Number(item.tsUnix || 0);
        if (!ts) return false;
        if (datePreset === "24H") {
          if (ts < nowUnix - 86400) return false;
        } else {
          const itemDay = istDateKey(ts);
          if (dateFrom && itemDay < dateFrom) return false;
          if (dateTo && itemDay > dateTo) return false;
        }
      }
      if (q) {
        const hay = `${item.title || ""} ${item.summary || ""} ${item.source || ""} ${item.topic || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const bullCnt = filtered.filter((x) => x.sentiment === "Bullish").length;
    const bearCnt = filtered.filter((x) => x.sentiment === "Cautious").length;
    const neutCnt = filtered.length - bullCnt - bearCnt;

    $("news-kpi-title").textContent = isIntl ? "International Summary Stories" : "Domestic Summary Stories";
    $("news-kpi-total").textContent = fmtInt(filtered.length);
    let dateSuffix = "";
    if (datePreset === "24H") dateSuffix = " · Last 24h";
    else if (dateFrom && dateTo) dateSuffix = dateFrom === dateTo ? ` · ${dateFrom}` : ` · ${dateFrom} to ${dateTo}`;
    else if (dateFrom) dateSuffix = ` · From ${dateFrom}`;
    else if (dateTo) dateSuffix = ` · Up to ${dateTo}`;
    $("news-kpi-shown").textContent = `Out of ${fmtInt(allList.length)} ${isIntl ? "global" : "India"} summaries${dateSuffix}`;
    $("news-kpi-bull").textContent = fmtInt(bullCnt);
    $("news-kpi-bear").textContent = fmtInt(bearCnt);
    $("news-kpi-neut").textContent = fmtInt(neutCnt);
    $("news-digest-heading").textContent = isIntl
      ? "🌍 International Markets Executive Summary Brief"
      : "🇮🇳 Domestic (India NSE/BSE) Markets Executive Summary Brief";

    const themes = digest.themes || [];
    $("news-theme-pills").innerHTML = themes.map((t) => `
      <button type="button" class="news-theme-pill ${topic === t.topic ? "active" : ""}" data-topic="${escapeHtml(t.topic)}">
        ${escapeHtml(t.topic)} (${t.count})
      </button>`).join("");
    $("news-theme-pills").querySelectorAll(".news-theme-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tp = btn.getAttribute("data-topic");
        $("news-topic").value = $("news-topic").value === tp ? "ALL" : tp;
        renderNewsView();
      });
    });

    const bullets = filtered.slice(0, 4).map((x) => `<li><strong>[${escapeHtml(x.topic)}]</strong> ${escapeHtml(x.summary || x.title)} <span class="muted">(${escapeHtml(x.source)})</span></li>`);
    $("news-brief-bullets").innerHTML = bullets.length
      ? bullets.join("")
      : '<li class="muted">No matching summaries for current news filters.</li>';

    if (!filtered.length) {
      $("news-cards-list").innerHTML = '<div class="panel muted">No market news summaries match your active filter. Click Reset to view all stories.</div>';
      return;
    }

    $("news-cards-list").innerHTML = filtered.map((item) => {
      const sentCls = item.sentiment === "Bullish" ? "sig-pill-strong-buy" : (item.sentiment === "Cautious" ? "sig-pill-strong-sell" : "sig-pill-hold");
      const mentioned = isIntl ? [] : findMentionedCompanies(`${item.title} ${item.summary}`);
      const chips = mentioned.map((c) => `<button type="button" class="preset-chip" style="padding:2px 8px;font-size:10.5px;" data-news-coid="${escapeHtml(c.id)}">${escapeHtml(c.primarySymbol)} ${c.price != null ? "₹" + fmtNum(c.price, 0) : ""}</button>`).join("");
      return `
        <article class="news-card">
          <div class="news-card-meta">
            <div class="news-card-badges">
              <span class="badge badge-dual">${escapeHtml(item.source)}</span>
              <span class="badge badge-nse">${escapeHtml(item.topic)}</span>
              <span class="sig-pill ${sentCls}">${escapeHtml(item.sentiment)}</span>
            </div>
            <span class="muted">${escapeHtml(item.publishedAt || "")}</span>
          </div>
          <a class="news-title" href="${escapeHtml(item.link || "#")}" target="_blank" rel="noopener">${escapeHtml(item.title)} ↗</a>
          <p class="news-summary">${escapeHtml(item.summary || "")}</p>
          ${chips ? `<div class="news-tickers">${chips}</div>` : ""}
        </article>`;
    }).join("");

    $("news-cards-list").querySelectorAll("button[data-news-coid]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === btn.getAttribute("data-news-coid"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function normCoName(s) {
    return String(s || "")
      .toUpperCase()
      .replace(/\b(LIMITED|LTD|PRIVATE|PVT|INDIA|IND|CORP|CORPORATION|CO)\b/g, "")
      .replace(/[^A-Z0-9]/g, "");
  }

  function buildEventLookup() {
    const byBse = new Map();
    const byName = new Map();
    for (const c of state.all) {
      if (c.bseCode) byBse.set(String(c.bseCode).trim(), c);
      const nk = normCoName(c.name);
      if (nk && nk.length >= 4 && !byName.has(nk)) byName.set(nk, c);
    }
    return { byBse, byName };
  }

  function enrichCorporateEvents() {
    const { byBse, byName } = buildEventLookup();
    const evSectorSel = $("ev-sector");
    if (evSectorSel && evSectorSel.options.length <= 1 && state.all.length) {
      const secs = Array.from(new Set(state.all.map((c) => c.sector).filter(Boolean))).sort();
      secs.forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s;
        opt.textContent = s;
        evSectorSel.appendChild(opt);
      });
    }
    state.eventsEnriched = (state.eventsRaw || []).map((ev) => {
      let matched = null;
      if (ev.bseCode && byBse.has(String(ev.bseCode).trim())) matched = byBse.get(String(ev.bseCode).trim());
      if (!matched) {
        const nk = normCoName(ev.company);
        if (nk && byName.has(nk)) matched = byName.get(nk);
      }
      return {
        ...ev,
        matchedId: matched ? matched.id : null,
        primarySymbol: matched ? matched.primarySymbol : "",
        sector: matched ? (matched.sector || "—") : "—",
        marketCapCr: matched && matched.marketCapCr != null ? Number(matched.marketCapCr) : null,
        price: matched && matched.price != null ? Number(matched.price) : null,
      };
    });
  }

  async function loadCorporateEvents(force = false) {
    if ($("ev-updated-lbl")) $("ev-updated-lbl").textContent = force ? "Syncing NSE & BSE filings…" : "Loading live events…";
    try {
      const res = await fetch(force ? "/api/events?refresh=1" : "/api/events");
      const data = await res.json();
      if (data && data.ok) {
        state.eventsRaw = data.events || [];
        state.eventsDigest = data.digest || {};
        state.eventsLoaded = true;
        if ($("ev-updated-lbl")) $("ev-updated-lbl").textContent = `Updated: ${(data.fetchedAt || "").replace("T", " ")}`;
        enrichCorporateEvents();
        applyEventFilters();
      }
    } catch (err) {
      if ($("ev-updated-lbl")) $("ev-updated-lbl").textContent = "Failed to load corporate events";
    }
  }

  function applyEventDatePreset() {
    const preset = $("ev-date-preset") ? $("ev-date-preset").value : "ALL";
    const fromEl = $("ev-date-from");
    const toEl = $("ev-date-to");
    if (!fromEl || !toEl) return;
    const today = shiftIstDateKey(0);
    if (preset === "ALL") {
      fromEl.value = "";
      toEl.value = "";
    } else if (preset === "TODAY") {
      fromEl.value = today;
      toEl.value = today;
    } else if (preset === "UPCOMING") {
      fromEl.value = today;
      toEl.value = "";
    } else if (preset === "3D") {
      fromEl.value = shiftIstDateKey(2);
      toEl.value = today;
    } else if (preset === "7D") {
      fromEl.value = shiftIstDateKey(6);
      toEl.value = today;
    }
    applyEventFilters();
  }

  function applyEventFilters() {
    if (!state.eventsLoaded) return;
    const q = ($("ev-search") ? $("ev-search").value : "").trim().toLowerCase();
    const cat = $("ev-type") ? $("ev-type").value : "ALL";
    const ex = $("ev-exchange") ? $("ev-exchange").value : "ALL";
    const mcap = $("ev-mcap") ? $("ev-mcap").value : "ALL";
    const sec = $("ev-sector") ? $("ev-sector").value : "ALL";
    const datePreset = $("ev-date-preset") ? $("ev-date-preset").value : "ALL";
    const dateFrom = $("ev-date-from") ? $("ev-date-from").value : "";
    const dateTo = $("ev-date-to") ? $("ev-date-to").value : "";
    const todayIst = shiftIstDateKey(0);
    const hasDate = datePreset !== "ALL" || Boolean(dateFrom) || Boolean(dateTo);

    document.querySelectorAll("#ev-quick-pills .preset-chip").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-ev-pill") === cat);
    });

    state.eventsFiltered = state.eventsEnriched.filter((ev) => {
      if (cat !== "ALL" && ev.eventType !== cat) return false;
      if (ex !== "ALL" && ev.exchange !== ex) return false;
      if (mcap === "MATCHED" && !ev.matchedId) return false;
      if (mcap === "LARGE" && !(ev.marketCapCr != null && ev.marketCapCr > 20000)) return false;
      if (mcap === "MID" && !(ev.marketCapCr != null && ev.marketCapCr >= 5000 && ev.marketCapCr <= 20000)) return false;
      if (mcap === "SMALL" && !(ev.marketCapCr != null && ev.marketCapCr < 5000)) return false;
      if (sec !== "ALL" && ev.sector !== sec) return false;
      if (hasDate) {
        const dKey = ev.eventDate || ev.filedDateIst || "";
        if (!dKey) return false;
        if (datePreset === "UPCOMING") {
          if (!ev.isScheduled || dKey < todayIst) return false;
        } else {
          if (dateFrom && dKey < dateFrom) return false;
          if (dateTo && dKey > dateTo) return false;
        }
      }
      if (q) {
        const hay = `${ev.company} ${ev.primarySymbol} ${ev.bseCode} ${ev.eventType} ${ev.summary} ${ev.sector}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const finCnt = state.eventsFiltered.filter((x) => x.eventType === "Financial Release").length;
    const splitBonusCnt = state.eventsFiltered.filter((x) => x.eventType === "Stock Split" || x.eventType === "Bonus / Rights").length;
    const buyDivCnt = state.eventsFiltered.filter((x) => x.eventType === "Buyback" || x.eventType === "Dividend").length;
    const upcCnt = state.eventsFiltered.filter((x) => x.isScheduled && (x.eventDate || "") >= todayIst).length;

    $("ev-kpi-total").textContent = fmtInt(state.eventsFiltered.length);
    $("ev-kpi-shown").textContent = `Out of ${fmtInt(state.eventsEnriched.length)} NSE & BSE filings`;
    $("ev-kpi-fin").textContent = fmtInt(finCnt);
    $("ev-kpi-split").textContent = fmtInt(splitBonusCnt);
    $("ev-kpi-buyback").textContent = fmtInt(buyDivCnt);
    $("ev-kpi-upcoming").textContent = fmtInt(upcCnt);

    sortEvents();
    state.evPage = 1;
    renderEventsTable();
  }

  function sortEvents() {
    const key = state.evSortKey;
    const dir = state.evSortDir === "asc" ? 1 : -1;
    state.eventsFiltered.sort((a, b) => {
      const va = a[key];
      const vb = b[key];
      if (va == null && vb == null) return 0;
      if (va == null || va === "") return 1;
      if (vb == null || vb === "") return -1;
      if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir;
      return String(va).localeCompare(String(vb)) * dir;
    });
  }

  function evBadgeClass(tp) {
    if (tp === "Financial Release") return "ev-fin";
    if (tp === "Stock Split") return "ev-split";
    if (tp === "Buyback") return "ev-buyback";
    if (tp === "Dividend") return "ev-div";
    if (tp === "Bonus / Rights") return "ev-bonus";
    if (tp === "Fund Raising / Issue") return "ev-fund";
    if (tp === "Acquisition / M&A") return "ev-ma";
    if (tp === "Board Meeting / AGM") return "ev-board";
    return "ev-other";
  }

  function renderEventsTable() {
    const body = $("events-table-body");
    if (!body) return;
    const total = state.eventsFiltered.length;
    const totalPages = Math.max(1, Math.ceil(total / state.evPageSize));
    if (state.evPage > totalPages) state.evPage = totalPages;
    const start = (state.evPage - 1) * state.evPageSize;
    const slice = state.eventsFiltered.slice(start, start + state.evPageSize);

    $("ev-range-info").textContent = total
      ? `Showing ${start + 1}–${start + slice.length} of ${fmtInt(total)} events`
      : "No corporate events match current filters";
    $("ev-page-indicator").textContent = `Page ${state.evPage} / ${totalPages}`;
    $("btn-ev-prev").disabled = state.evPage <= 1;
    $("btn-ev-next").disabled = state.evPage >= totalPages;

    document.querySelectorAll("#events-table thead th[data-ev-sort]").forEach((th) => {
      th.classList.remove("sorted-asc", "sorted-desc");
      if (th.getAttribute("data-ev-sort") === state.evSortKey) {
        th.classList.add(state.evSortDir === "asc" ? "sorted-asc" : "sorted-desc");
      }
    });

    if (!slice.length) {
      body.innerHTML = `<tr><td colspan="9" class="muted" style="text-align:center;padding:24px;">No matching NSE/BSE events found. Click Reset to view all filings.</td></tr>`;
      return;
    }

    body.innerHTML = slice.map((ev) => {
      const clickable = ev.matchedId ? `data-ev-coid="${escapeHtml(ev.matchedId)}" style="cursor:pointer;"` : "";
      const symTag = ev.primarySymbol ? escapeHtml(ev.primarySymbol) : escapeHtml(ev.company);
      const subLine = ev.primarySymbol
        ? `${escapeHtml(ev.company)}${ev.sector && ev.sector !== "—" ? " · " + escapeHtml(ev.sector) : ""}`
        : (ev.bseCode ? `BSE ${escapeHtml(ev.bseCode)}` : escapeHtml(ev.source));
      const exCls = ev.exchange === "NSE" ? "badge-nse" : "badge-bse";
      const shortFeed = (ev.source || "").replace(/^NSE\s+|^BSE\s+/i, "").replace(/Announcements/i, "Filings");
      const dateStr = ev.eventDate || "—";
      const schedTag = ev.isScheduled ? ' <span class="badge badge-dual" style="font-size:9px;">Sched</span>' : "";
      const filedShort = (ev.filedAt || "—").replace(/\s+IST$/, "");
      return `
        <tr>
          <td class="sticky-col" ${clickable} title="${escapeHtml(ev.company)}">
            <div class="ev-co-title">${symTag}</div>
            <div class="ev-co-sub">${subLine}</div>
          </td>
          <td><span class="ev-badge ${evBadgeClass(ev.eventType)}">${escapeHtml(ev.eventType)}</span></td>
          <td><span class="badge ${exCls}">${escapeHtml(ev.exchange)}</span><div class="co-codes">${escapeHtml(shortFeed)}</div></td>
          <td><strong>${escapeHtml(dateStr)}</strong>${schedTag}</td>
          <td class="muted">${escapeHtml(filedShort)}</td>
          <td style="white-space:normal;min-width:190px;max-width:255px;line-height:1.3;">${escapeHtml(ev.summary)}</td>
          <td class="num">${ev.marketCapCr != null ? fmtCr(ev.marketCapCr) : "—"}</td>
          <td class="num">${ev.price != null ? "₹" + fmtNum(ev.price, 0) : "—"}</td>
          <td><a class="btn btn-secondary btn-sm" href="${escapeHtml(ev.link || "#")}" target="_blank" rel="noopener">PDF ↗</a></td>
        </tr>`;
    }).join("");

    body.querySelectorAll("td[data-ev-coid]").forEach((td) => {
      td.addEventListener("click", () => {
        const co = state.all.find((x) => x.id === td.getAttribute("data-ev-coid"));
        if (co) openCompanyDrawer(co);
      });
    });
  }

  function exportEventsCsv() {
    const headers = ["Company", "MatchedSymbol", "BSECode", "EventCategory", "Exchange", "FeedSource", "EventOrExDate", "FiledIST", "MarketCapCr", "PriceINR", "Details", "FilingURL"];
    const esc = (v) => {
      const s = v == null ? "" : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const rows = [headers.join(",")];
    for (const ev of state.eventsFiltered) {
      rows.push([
        ev.company, ev.primarySymbol, ev.bseCode, ev.eventType, ev.exchange, ev.source,
        ev.eventDate, ev.filedAt, ev.marketCapCr ?? "", ev.price ?? "", ev.summary, ev.link
      ].map(esc).join(","));
    }
    const blob = new Blob([rows.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `nse_bse_corporate_events_${state.eventsFiltered.length}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function wireEvents() {
    let timer = null;
    const debounceFilter = () => {
      clearTimeout(timer);
      timer = setTimeout(applyFilters, 150);
    };

    $("f-search").addEventListener("input", debounceFilter);
    ["f-exchange", "f-sector", "f-mcap"].forEach((id) => $(id).addEventListener("change", applyFilters));
    document.querySelectorAll(".advanced-filters input").forEach((inp) => inp.addEventListener("input", debounceFilter));

    document.querySelectorAll(".preset-chip").forEach((btn) => {
      btn.addEventListener("click", () => applyPreset(btn.getAttribute("data-preset")));
    });

    $("btn-toggle-sidebar").addEventListener("click", () => {
      $("workspace-layout").classList.toggle("sidebar-collapsed");
    });

    $("btn-reset").addEventListener("click", () => {
      $("f-search").value = "";
      $("f-exchange").value = "ALL";
      $("f-sector").value = "ALL";
      $("f-mcap").value = "ALL";
      $("f-price-min").value = "";
      $("f-price-max").value = "";
      $("f-fii-min").value = "";
      $("f-dii-min").value = "";
      applyPreset("all");
    });

    document.querySelectorAll("#companies-table thead th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.getAttribute("data-sort");
        if (state.sortKey === key) {
          state.sortDir = state.sortDir === "desc" ? "asc" : "desc";
        } else {
          state.sortKey = key;
          state.sortDir = key === "primarySymbol" || key === "exchange" || key === "sector" ? "asc" : "desc";
        }
        sortFiltered();
        state.page = 1;
        renderTable();
      });
    });

    $("page-size").addEventListener("change", (e) => {
      state.pageSize = Number(e.target.value) || 50;
      state.page = 1;
      renderTable();
    });
    $("btn-prev-page").addEventListener("click", () => { if (state.page > 1) { state.page--; renderTable(); } });
    $("btn-next-page").addEventListener("click", () => { state.page++; renderTable(); });

    if ($("btn-live-prices")) $("btn-live-prices").addEventListener("click", triggerLivePrices);
    $("btn-refresh").addEventListener("click", triggerRefresh);
    $("btn-bootstrap").addEventListener("click", triggerRefresh);
    $("btn-export-filtered").addEventListener("click", exportFilteredCsv);
    $("btn-theme").addEventListener("click", () => {
      const html = document.documentElement;
      html.setAttribute("data-theme", html.getAttribute("data-theme") === "dark" ? "light" : "dark");
    });

    $("btn-close-drawer").addEventListener("click", closeDrawer);
    $("drawer-backdrop").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });

    document.querySelectorAll(".stmt-tab").forEach((btn) => {
      btn.addEventListener("click", () => renderStatementTable(btn.getAttribute("data-tab")));
    });

    // Primary view tabs & Buy/Sell Signals controls
    $("nav-tab-screener").addEventListener("click", () => switchView("screener"));
    $("nav-tab-signals").addEventListener("click", () => switchView("signals"));
    if ($("nav-tab-fii")) $("nav-tab-fii").addEventListener("click", () => switchView("fii"));
    if ($("nav-tab-pledge")) $("nav-tab-pledge").addEventListener("click", () => switchView("pledge"));
    if ($("nav-tab-unpledge")) $("nav-tab-unpledge").addEventListener("click", () => switchView("unpledge"));
    if ($("nav-tab-events")) $("nav-tab-events").addEventListener("click", () => switchView("events"));
    if ($("nav-tab-news")) $("nav-tab-news").addEventListener("click", () => switchView("news"));
    if ($("nav-tab-alerts")) $("nav-tab-alerts").addEventListener("click", () => switchView("alerts"));

    let sigTimer = null;
    $("s-search").addEventListener("input", () => {
      clearTimeout(sigTimer);
      sigTimer = setTimeout(applySignalFilters, 150);
    });
    ["s-price-min", "s-price-max", "s-fii-min", "s-dii-min"].forEach((id) => $(id).addEventListener("input", () => {
      clearTimeout(sigTimer);
      sigTimer = setTimeout(applySignalFilters, 150);
    }));
    ["s-signal", "s-exchange", "s-sector", "s-mcap"].forEach((id) => $(id).addEventListener("change", applySignalFilters));
    $("s-style").addEventListener("change", (e) => {
      state.sigStyle = e.target.value;
      const w = STYLE_WEIGHTS[state.sigStyle] || STYLE_WEIGHTS.balanced;
      $("sig-weights-summary").textContent = `Eff ${w.eff}% · Growth ${w.growth}% · Margins ${w.margin}% · Balance ${w.balance}% · Val ${w.val}%`;
      computeAllSignals();
    });

    document.querySelectorAll(".sig-card").forEach((card) => {
      card.addEventListener("click", () => {
        const sig = card.getAttribute("data-sig");
        $("s-signal").value = $("s-signal").value === sig ? "ALL" : sig;
        applySignalFilters();
      });
    });

    document.querySelectorAll("#signals-table thead th[data-sig-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.getAttribute("data-sig-sort");
        if (state.sigSortKey === key) {
          state.sigSortDir = state.sigSortDir === "desc" ? "asc" : "desc";
        } else {
          state.sigSortKey = key;
          state.sigSortDir = key === "primarySymbol" || key === "exchange" ? "asc" : "desc";
        }
        sortSignals();
        state.sigPage = 1;
        renderSignalsTable();
      });
    });

    $("sig-page-size").addEventListener("change", (e) => {
      state.sigPageSize = Number(e.target.value) || 50;
      state.sigPage = 1;
      renderSignalsTable();
    });
    $("btn-sig-prev").addEventListener("click", () => { if (state.sigPage > 1) { state.sigPage--; renderSignalsTable(); } });
    $("btn-sig-next").addEventListener("click", () => { state.sigPage++; renderSignalsTable(); });
    $("btn-export-signals").addEventListener("click", exportSignalsCsv);
    $("btn-reset-signals").addEventListener("click", () => {
      $("s-search").value = "";
      $("s-signal").value = "ALL";
      $("s-exchange").value = "ALL";
      $("s-sector").value = "ALL";
      $("s-mcap").value = "GT500";
      $("s-price-min").value = "";
      $("s-price-max").value = "";
      $("s-fii-min").value = "";
      $("s-dii-min").value = "";
      state.sigSortKey = "signalScore";
      state.sigSortDir = "desc";
      applySignalFilters();
    });
    if ($("a-rule")) $("a-rule").addEventListener("change", updateAlertThresholdState);
    if ($("btn-add-alert")) $("btn-add-alert").addEventListener("click", addAlertFromSidebar);
    if ($("a-filter")) $("a-filter").addEventListener("change", () => evaluateAllAlerts(false));
    if ($("btn-clear-alerts")) {
      $("btn-clear-alerts").addEventListener("click", async () => {
        state.alerts = state.alerts.filter((a) => !(a.enabled !== false && evaluateAlert(a).triggered));
        await saveAlerts();
        evaluateAllAlerts(false);
      });
    }
    if ($("btn-enable-notify")) {
      $("btn-enable-notify").addEventListener("click", async () => {
        if (!("Notification" in window)) return;
        const perm = await Notification.requestPermission();
        state.alertNotify = perm === "granted" ? !state.alertNotify : false;
        $("btn-enable-notify").textContent = `🔔 Browser Notify: ${state.alertNotify ? "On" : "Off"}`;
      });
    }
    if ($("btn-sample-alerts")) {
      $("btn-sample-alerts").addEventListener("click", async () => {
        const samples = [
          { symbol: "ITC", rule: "roce_gte", threshold: 25, note: "High-ROCE compounder monitor" },
          { symbol: "RELIANCE", rule: "price_lte", threshold: 1300, note: "Target accumulation level" },
          { symbol: "BEL", rule: "fii_gte", threshold: 15, note: "Institutional holding threshold" }
        ];
        for (const s of samples) {
          if (!state.alerts.some((a) => a.symbol === s.symbol && a.rule === s.rule)) {
            state.alerts.push({ id: "al_" + Date.now() + "_" + Math.random().toString(36).slice(2, 6), ...s, enabled: true, createdAt: new Date().toISOString().slice(0, 19) });
          }
        }
        await saveAlerts();
        evaluateAllAlerts(false);
      });
    }
    let fiiTimer = null;
    ["fii-search", "fii-chg3m-min", "fii-chg3m-max", "dii-chg3m-min", "dii-chg3m-max", "fii-hold-min", "dii-hold-min", "fii-price-min", "fii-price-max"].forEach((id) => {
      if ($(id)) $(id).addEventListener("input", () => {
        clearTimeout(fiiTimer);
        fiiTimer = setTimeout(applyFiiFilters, 150);
      });
    });
    ["fii-flow-preset", "fii-exchange", "fii-sector", "fii-mcap"].forEach((id) => {
      if ($(id)) $(id).addEventListener("change", applyFiiFilters);
    });
    document.querySelectorAll("#fii-table thead th[data-fii-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.getAttribute("data-fii-sort");
        if (state.fiiSortKey === key) {
          state.fiiSortDir = state.fiiSortDir === "desc" ? "asc" : "desc";
        } else {
          state.fiiSortKey = key;
          state.fiiSortDir = key === "primarySymbol" || key === "exchange" ? "asc" : "desc";
        }
        sortFii();
        state.fiiPage = 1;
        renderFiiTable();
      });
    });
    if ($("fii-page-size")) $("fii-page-size").addEventListener("change", (e) => {
      state.fiiPageSize = Number(e.target.value) || 50;
      state.fiiPage = 1;
      renderFiiTable();
    });
    if ($("btn-fii-prev")) $("btn-fii-prev").addEventListener("click", () => { if (state.fiiPage > 1) { state.fiiPage--; renderFiiTable(); } });
    if ($("btn-fii-next")) $("btn-fii-next").addEventListener("click", () => { state.fiiPage++; renderFiiTable(); });
    if ($("btn-export-fii")) $("btn-export-fii").addEventListener("click", exportFiiCsv);
    if ($("btn-reset-fii")) $("btn-reset-fii").addEventListener("click", () => {
      ["fii-search", "fii-chg3m-min", "fii-chg3m-max", "dii-chg3m-min", "dii-chg3m-max", "fii-hold-min", "dii-hold-min", "fii-price-min", "fii-price-max"].forEach((id) => { $(id).value = ""; });
      $("fii-flow-preset").value = "ALL";
      $("fii-exchange").value = "ALL";
      $("fii-sector").value = "ALL";
      $("fii-mcap").value = "ALL";
      state.fiiSortKey = "instChange3MPct";
      state.fiiSortDir = "desc";
      applyFiiFilters();
    });
    let plTimer = null;
    ["pl-search", "pl-pct-min", "pl-pct-max", "pl-prom-min", "pl-val-min", "pl-price-min", "pl-price-max"].forEach((id) => {
      if ($(id)) $(id).addEventListener("input", () => {
        clearTimeout(plTimer);
        plTimer = setTimeout(applyPledgeFilters, 150);
      });
    });
    ["pl-tier", "pl-exchange", "pl-sector", "pl-mcap"].forEach((id) => {
      if ($(id)) $(id).addEventListener("change", applyPledgeFilters);
    });
    ["pl-card-any", "pl-card-crit"].forEach((id) => {
      if ($(id)) $(id).addEventListener("click", () => {
        const target = $(id).getAttribute("data-pl-tier");
        $("pl-tier").value = $("pl-tier").value === target ? "ALL" : target;
        applyPledgeFilters();
      });
    });
    document.querySelectorAll("#pledge-table thead th[data-pl-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.getAttribute("data-pl-sort");
        if (state.pledgeSortKey === key) {
          state.pledgeSortDir = state.pledgeSortDir === "desc" ? "asc" : "desc";
        } else {
          state.pledgeSortKey = key;
          state.pledgeSortDir = key === "primarySymbol" || key === "exchange" ? "asc" : "desc";
        }
        sortPledge();
        state.pledgePage = 1;
        renderPledgeTable();
      });
    });
    if ($("pl-page-size")) $("pl-page-size").addEventListener("change", (e) => {
      state.pledgePageSize = Number(e.target.value) || 50;
      state.pledgePage = 1;
      renderPledgeTable();
    });
    if ($("btn-pl-prev")) $("btn-pl-prev").addEventListener("click", () => { if (state.pledgePage > 1) { state.pledgePage--; renderPledgeTable(); } });
    if ($("btn-pl-next")) $("btn-pl-next").addEventListener("click", () => { state.pledgePage++; renderPledgeTable(); });
    if ($("btn-export-pledge")) $("btn-export-pledge").addEventListener("click", exportPledgeCsv);
    if ($("btn-reset-pledge")) $("btn-reset-pledge").addEventListener("click", () => {
      ["pl-search", "pl-pct-min", "pl-pct-max", "pl-prom-min", "pl-val-min", "pl-price-min", "pl-price-max"].forEach((id) => { $(id).value = ""; });
      $("pl-tier").value = "ALL";
      $("pl-exchange").value = "ALL";
      $("pl-sector").value = "ALL";
      $("pl-mcap").value = "ALL";
      state.pledgeSortKey = "promoterPledgedOfHoldingPct";
      state.pledgeSortDir = "desc";
      applyPledgeFilters();
    });
    let unplTimer = null;
    ["unpl-search", "unpl-eq-min", "unpl-prom-min", "unpl-val-min", "unpl-de-max", "unpl-price-min", "unpl-price-max"].forEach((id) => {
      if ($(id)) $(id).addEventListener("input", () => {
        clearTimeout(unplTimer);
        unplTimer = setTimeout(applyUnpledgeFilters, 150);
      });
    });
    ["unpl-tier", "unpl-exchange", "unpl-sector", "unpl-mcap"].forEach((id) => {
      if ($(id)) $(id).addEventListener("change", applyUnpledgeFilters);
    });
    ["unpl-card-full", "unpl-card-50"].forEach((id) => {
      if ($(id)) $(id).addEventListener("click", () => {
        const target = $(id).getAttribute("data-unpl-tier");
        $("unpl-tier").value = $("unpl-tier").value === target ? "ALL" : target;
        applyUnpledgeFilters();
      });
    });
    document.querySelectorAll("#unpledge-table thead th[data-unpl-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.getAttribute("data-unpl-sort");
        if (state.unpledgeSortKey === key) {
          state.unpledgeSortDir = state.unpledgeSortDir === "desc" ? "asc" : "desc";
        } else {
          state.unpledgeSortKey = key;
          state.unpledgeSortDir = key === "primarySymbol" || key === "exchange" ? "asc" : "desc";
        }
        sortUnpledge();
        state.unpledgePage = 1;
        renderUnpledgeTable();
      });
    });
    if ($("unpl-page-size")) $("unpl-page-size").addEventListener("change", (e) => {
      state.unpledgePageSize = Number(e.target.value) || 50;
      state.unpledgePage = 1;
      renderUnpledgeTable();
    });
    if ($("btn-unpl-prev")) $("btn-unpl-prev").addEventListener("click", () => { if (state.unpledgePage > 1) { state.unpledgePage--; renderUnpledgeTable(); } });
    if ($("btn-unpl-next")) $("btn-unpl-next").addEventListener("click", () => { state.unpledgePage++; renderUnpledgeTable(); });
    if ($("btn-export-unpledge")) $("btn-export-unpledge").addEventListener("click", exportUnpledgeCsv);
    if ($("btn-reset-unpledge")) $("btn-reset-unpledge").addEventListener("click", () => {
      ["unpl-search", "unpl-eq-min", "unpl-prom-min", "unpl-val-min", "unpl-de-max", "unpl-price-min", "unpl-price-max"].forEach((id) => { $(id).value = ""; });
      $("unpl-tier").value = "ALL";
      $("unpl-exchange").value = "ALL";
      $("unpl-sector").value = "ALL";
      $("unpl-mcap").value = "ALL";
      state.unpledgeSortKey = "unpledgedPromoterPct";
      state.unpledgeSortDir = "desc";
      applyUnpledgeFilters();
    });
    if ($("news-subtab-domestic")) $("news-subtab-domestic").addEventListener("click", () => switchNewsRegion("domestic"));
    if ($("news-subtab-international")) $("news-subtab-international").addEventListener("click", () => switchNewsRegion("international"));
    if ($("news-side-dom")) $("news-side-dom").addEventListener("click", () => switchNewsRegion("domestic"));
    if ($("news-side-intl")) $("news-side-intl").addEventListener("click", () => switchNewsRegion("international"));
    if ($("btn-refresh-news")) $("btn-refresh-news").addEventListener("click", () => loadMarketNews(true));
    if ($("btn-refresh-news-main")) $("btn-refresh-news-main").addEventListener("click", () => loadMarketNews(true));
    let newsTimer = null;
    if ($("news-search")) $("news-search").addEventListener("input", () => {
      clearTimeout(newsTimer);
      newsTimer = setTimeout(renderNewsView, 150);
    });
    ["news-topic", "news-sentiment", "news-source"].forEach((id) => {
      if ($(id)) $(id).addEventListener("change", renderNewsView);
    });
    if ($("news-date-preset")) $("news-date-preset").addEventListener("change", applyNewsDatePreset);
    ["news-date-from", "news-date-to"].forEach((id) => {
      if ($(id)) $(id).addEventListener("change", () => {
        if ($("news-date-preset")) $("news-date-preset").value = "CUSTOM";
        renderNewsView();
      });
    });
    if ($("btn-reset-news")) $("btn-reset-news").addEventListener("click", () => {
      if ($("news-search")) $("news-search").value = "";
      if ($("news-topic")) $("news-topic").value = "ALL";
      if ($("news-sentiment")) $("news-sentiment").value = "ALL";
      if ($("news-source")) $("news-source").value = "ALL";
      if ($("news-date-preset")) $("news-date-preset").value = "ALL";
      if ($("news-date-from")) $("news-date-from").value = "";
      if ($("news-date-to")) $("news-date-to").value = "";
      renderNewsView();
    });

    // Corporate Events Controls
    if ($("btn-refresh-events")) $("btn-refresh-events").addEventListener("click", () => loadCorporateEvents(true));
    if ($("btn-refresh-events-main")) $("btn-refresh-events-main").addEventListener("click", () => loadCorporateEvents(true));
    if ($("btn-export-events")) $("btn-export-events").addEventListener("click", exportEventsCsv);
    let evTimer = null;
    if ($("ev-search")) $("ev-search").addEventListener("input", () => {
      clearTimeout(evTimer);
      evTimer = setTimeout(applyEventFilters, 150);
    });
    ["ev-type", "ev-exchange", "ev-mcap", "ev-sector"].forEach((id) => {
      if ($(id)) $(id).addEventListener("change", applyEventFilters);
    });
    if ($("ev-date-preset")) $("ev-date-preset").addEventListener("change", applyEventDatePreset);
    ["ev-date-from", "ev-date-to"].forEach((id) => {
      if ($(id)) $(id).addEventListener("change", () => {
        if ($("ev-date-preset")) $("ev-date-preset").value = "CUSTOM";
        applyEventFilters();
      });
    });
    if ($("btn-reset-events")) $("btn-reset-events").addEventListener("click", () => {
      if ($("ev-search")) $("ev-search").value = "";
      if ($("ev-type")) $("ev-type").value = "ALL";
      if ($("ev-exchange")) $("ev-exchange").value = "ALL";
      if ($("ev-mcap")) $("ev-mcap").value = "ALL";
      if ($("ev-sector")) $("ev-sector").value = "ALL";
      if ($("ev-date-preset")) $("ev-date-preset").value = "ALL";
      if ($("ev-date-from")) $("ev-date-from").value = "";
      if ($("ev-date-to")) $("ev-date-to").value = "";
      applyEventFilters();
    });
    document.querySelectorAll("#ev-quick-pills .preset-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pill = btn.getAttribute("data-ev-pill");
        if ($("ev-type")) $("ev-type").value = pill;
        applyEventFilters();
      });
    });
    ["ev-card-fin", "ev-card-split", "ev-card-buyback", "ev-card-upcoming"].forEach((cid) => {
      if ($(cid)) $(cid).addEventListener("click", () => {
        const mode = $(cid).getAttribute("data-ev-cat");
        if (mode === "UPCOMING") {
          if ($("ev-type")) $("ev-type").value = "ALL";
          if ($("ev-date-preset")) $("ev-date-preset").value = "UPCOMING";
          applyEventDatePreset();
        } else {
          if ($("ev-type")) $("ev-type").value = mode;
          applyEventFilters();
        }
      });
    });
    document.querySelectorAll("#events-table thead th[data-ev-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.getAttribute("data-ev-sort");
        if (state.evSortKey === key) state.evSortDir = state.evSortDir === "desc" ? "asc" : "desc";
        else {
          state.evSortKey = key;
          state.evSortDir = (key === "company" || key === "eventType" || key === "exchange") ? "asc" : "desc";
        }
        sortEvents();
        state.evPage = 1;
        renderEventsTable();
      });
    });
    if ($("ev-page-size")) $("ev-page-size").addEventListener("change", (e) => {
      state.evPageSize = Number(e.target.value) || 50;
      state.evPage = 1;
      renderEventsTable();
    });
    if ($("btn-ev-prev")) $("btn-ev-prev").addEventListener("click", () => { if (state.evPage > 1) { state.evPage--; renderEventsTable(); } });
    if ($("btn-ev-next")) $("btn-ev-next").addEventListener("click", () => { state.evPage++; renderEventsTable(); });

    if (window.location.hash === "#signals") {
      switchView("signals");
    } else if (window.location.hash === "#fii") {
      switchView("fii");
    } else if (window.location.hash === "#pledge") {
      switchView("pledge");
    } else if (window.location.hash === "#unpledge") {
      switchView("unpledge");
    } else if (window.location.hash === "#events") {
      switchView("events");
    } else if (window.location.hash === "#news") {
      switchView("news");
    } else if (window.location.hash === "#alerts") {
      switchView("alerts");
    }
  }

  wireEvents();
  loadDataset();
})();
