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
    learnLevel: "history",
    learnDone: [],
    sectorMedians: {},
    marketMedians: {},
    predictAll: [],
    predictFiltered: [],
    predSelectedId: null,
    predSortKey: "predScore",
    predSortDir: "desc",
    predPage: 1,
    predPageSize: 50,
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
    ["f-sector", "s-sector", "fii-sector", "pl-sector", "unpl-sector", "pred-sector"].forEach((id) => {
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
    if ($("view-learn")) $("view-learn").classList.toggle("hidden", view !== "learn");
    if ($("view-predict")) $("view-predict").classList.toggle("hidden", view !== "predict");
    if ($("view-alerts")) $("view-alerts").classList.toggle("hidden", view !== "alerts");
    $("sidebar-screener").classList.toggle("hidden", view !== "screener");
    $("sidebar-signals").classList.toggle("hidden", view !== "signals");
    if ($("sidebar-fii")) $("sidebar-fii").classList.toggle("hidden", view !== "fii");
    if ($("sidebar-pledge")) $("sidebar-pledge").classList.toggle("hidden", view !== "pledge");
    if ($("sidebar-unpledge")) $("sidebar-unpledge").classList.toggle("hidden", view !== "unpledge");
    if ($("sidebar-events")) $("sidebar-events").classList.toggle("hidden", view !== "events");
    if ($("sidebar-news")) $("sidebar-news").classList.toggle("hidden", view !== "news");
    if ($("sidebar-learn")) $("sidebar-learn").classList.toggle("hidden", view !== "learn");
    if ($("sidebar-predict")) $("sidebar-predict").classList.toggle("hidden", view !== "predict");
    if ($("sidebar-alerts")) $("sidebar-alerts").classList.toggle("hidden", view !== "alerts");
    $("nav-tab-screener").classList.toggle("active", view === "screener");
    $("nav-tab-signals").classList.toggle("active", view === "signals");
    if ($("nav-tab-fii")) $("nav-tab-fii").classList.toggle("active", view === "fii");
    if ($("nav-tab-pledge")) $("nav-tab-pledge").classList.toggle("active", view === "pledge");
    if ($("nav-tab-unpledge")) $("nav-tab-unpledge").classList.toggle("active", view === "unpledge");
    if ($("nav-tab-events")) $("nav-tab-events").classList.toggle("active", view === "events");
    if ($("nav-tab-news")) $("nav-tab-news").classList.toggle("active", view === "news");
    if ($("nav-tab-learn")) $("nav-tab-learn").classList.toggle("active", view === "learn");
    if ($("nav-tab-predict")) $("nav-tab-predict").classList.toggle("active", view === "predict");
    if ($("nav-tab-alerts")) $("nav-tab-alerts").classList.toggle("active", view === "alerts");
    if (view === "events" && !state.eventsLoaded) loadCorporateEvents(false);
    if (view === "news" && !state.newsLoaded) loadMarketNews(false);
    if (view === "learn") renderLearnView();
    if (view === "predict") renderPredictComparison();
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
      computeAllPredictions();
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
      badge.textContent = triggered.length > 0 ? String(triggered.length) : String(state.alerts.length);
      badge.title = triggered.length > 0 ? `${triggered.length} Triggered Alerts` : `${state.alerts.length} Watchlist Alerts`;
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

    document.querySelectorAll(".preset-chip[data-preset]").forEach((btn) => {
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
    if ($("nav-tab-signals")) $("nav-tab-signals").addEventListener("click", () => switchView("signals"));
    if ($("nav-tab-predict")) $("nav-tab-predict").addEventListener("click", () => switchView("predict"));
    if ($("nav-tab-fii")) $("nav-tab-fii").addEventListener("click", () => switchView("fii"));
    if ($("nav-tab-pledge")) $("nav-tab-pledge").addEventListener("click", () => switchView("pledge"));
    if ($("nav-tab-unpledge")) $("nav-tab-unpledge").addEventListener("click", () => switchView("unpledge"));
    if ($("nav-tab-events")) $("nav-tab-events").addEventListener("click", () => switchView("events"));
    if ($("nav-tab-news")) $("nav-tab-news").addEventListener("click", () => switchView("news"));
    if ($("nav-tab-learn")) $("nav-tab-learn").addEventListener("click", () => switchView("learn"));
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

    // Study Hub Controls
    ["history", "glossary", "beginner", "intermediate", "advanced", "pro"].forEach((lvl) => {
      const subBtn = $(`learn-subtab-${lvl}`);
      const sideBtn = $(`learn-side-${lvl}`);
      if (subBtn) subBtn.addEventListener("click", () => switchLearnLevel(lvl));
      if (sideBtn) sideBtn.addEventListener("click", () => switchLearnLevel(lvl));
    });
    if ($("learn-next-track-btn")) $("learn-next-track-btn").addEventListener("click", () => {
      const order = ["history", "glossary", "beginner", "intermediate", "advanced", "pro"];
      const nxt = order[(order.indexOf(state.learnLevel) + 1) % order.length];
      switchLearnLevel(nxt);
    });
    let learnTimer = null;
    if ($("learn-search")) $("learn-search").addEventListener("input", () => {
      clearTimeout(learnTimer);
      learnTimer = setTimeout(renderLearnView, 140);
    });
    if ($("learn-focus")) $("learn-focus").addEventListener("change", renderLearnView);
    if ($("learn-hide-done")) $("learn-hide-done").addEventListener("change", renderLearnView);
    if ($("btn-reset-learn")) $("btn-reset-learn").addEventListener("click", () => {
      if ($("learn-search")) $("learn-search").value = "";
      if ($("learn-focus")) $("learn-focus").value = "ALL";
      if ($("learn-hide-done")) $("learn-hide-done").checked = false;
      renderLearnView();
    });
    if ($("btn-clear-learn-progress")) $("btn-clear-learn-progress").addEventListener("click", () => {
      state.learnDone = [];
      saveLearnProgress();
      renderLearnView();
    });
    if ($("btn-practice-quality")) $("btn-practice-quality").addEventListener("click", () => {
      switchView("screener");
      applyPreset("quality");
    });
    if ($("btn-practice-value")) $("btn-practice-value").addEventListener("click", () => {
      switchView("screener");
      applyPreset("value");
    });
    if ($("btn-practice-pledge")) $("btn-practice-pledge").addEventListener("click", () => {
      switchView("unpledge");
    });

    // Comparative Buy/Sell Stock Prediction Controls
    let predTimer = null;
    if ($("pred-search")) $("pred-search").addEventListener("input", () => {
      clearTimeout(predTimer);
      predTimer = setTimeout(applyPredictFilters, 150);
    });
    if ($("pred-compare-b")) $("pred-compare-b").addEventListener("input", () => {
      clearTimeout(predTimer);
      predTimer = setTimeout(renderPredictComparison, 150);
    });
    ["pred-action", "pred-exchange", "pred-sector", "pred-mcap"].forEach((id) => {
      if ($(id)) $(id).addEventListener("change", applyPredictFilters);
    });
    ["pred-min-beats", "pred-max-pledge", "pred-min-inst", "pred-min-roce", "pred-price-min", "pred-price-max"].forEach((id) => {
      if ($(id)) $(id).addEventListener("input", () => {
        clearTimeout(predTimer);
        predTimer = setTimeout(applyPredictFilters, 150);
      });
    });
    ["pred-card-buy", "pred-card-hold", "pred-card-sell"].forEach((cid) => {
      if ($(cid)) $(cid).addEventListener("click", () => {
        const act = $(cid).getAttribute("data-pred-act");
        if ($("pred-action")) $("pred-action").value = $("pred-action").value === act ? "ALL" : act;
        applyPredictFilters();
      });
    });
    if ($("pred-btn-topbuy")) $("pred-btn-topbuy").addEventListener("click", () => {
      const topB = state.predictFiltered.find((x) => x.predAction === "STRONG BUY" || x.predAction === "BUY") || state.predictFiltered[0];
      if (topB) {
        state.predSelectedId = topB.id;
        renderPredictComparison();
      }
    });
    if ($("pred-btn-topsell")) $("pred-btn-topsell").addEventListener("click", () => {
      const sells = state.predictFiltered.filter((x) => x.predAction === "STRONG SELL" || x.predAction === "SELL").sort((a, b) => a.predScore - b.predScore);
      const topS = sells[0] || state.predictFiltered[state.predictFiltered.length - 1];
      if (topS) {
        state.predSelectedId = topS.id;
        renderPredictComparison();
      }
    });
    if ($("pred-btn-drawer")) $("pred-btn-drawer").addEventListener("click", () => {
      const co = state.all.find((x) => x.id === state.predSelectedId);
      if (co) openCompanyDrawer(co);
    });
    if ($("btn-reset-predict")) $("btn-reset-predict").addEventListener("click", () => {
      if ($("pred-search")) $("pred-search").value = "";
      if ($("pred-compare-b")) $("pred-compare-b").value = "";
      if ($("pred-action")) $("pred-action").value = "ALL";
      if ($("pred-exchange")) $("pred-exchange").value = "ALL";
      if ($("pred-sector")) $("pred-sector").value = "ALL";
      if ($("pred-mcap")) $("pred-mcap").value = "GT500";
      ["pred-min-beats", "pred-max-pledge", "pred-min-inst", "pred-min-roce", "pred-price-min", "pred-price-max"].forEach((id) => {
        if ($(id)) $(id).value = "";
      });
      state.predSortKey = "predScore";
      state.predSortDir = "desc";
      applyPredictFilters();
    });
    if ($("btn-export-predict")) $("btn-export-predict").addEventListener("click", exportPredictionsCsv);
    document.querySelectorAll("#predict-table thead th[data-pred-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.getAttribute("data-pred-sort");
        if (state.predSortKey === key) state.predSortDir = state.predSortDir === "desc" ? "asc" : "desc";
        else {
          state.predSortKey = key;
          state.predSortDir = (key === "primarySymbol" || key === "predAction" || key === "debtToEquity" || key === "peRatio" || key === "promoterPledgedOfHoldingPct") ? "asc" : "desc";
        }
        sortPredictions();
        state.predPage = 1;
        renderPredictTable();
      });
    });
    if ($("pred-page-size")) $("pred-page-size").addEventListener("change", (e) => {
      state.predPageSize = Number(e.target.value) || 50;
      state.predPage = 1;
      renderPredictTable();
    });
    if ($("btn-pred-prev")) $("btn-pred-prev").addEventListener("click", () => { if (state.predPage > 1) { state.predPage--; renderPredictTable(); } });
    if ($("btn-pred-next")) $("btn-pred-next").addEventListener("click", () => { state.predPage++; renderPredictTable(); });

    if (window.location.hash === "#signals") {
      switchView("signals");
    } else if (window.location.hash === "#predict") {
      switchView("predict");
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
    } else if (window.location.hash === "#learn") {
      switchView("learn");
    } else if (window.location.hash === "#alerts") {
      switchView("alerts");
    }
  }

  // =========================================================================
  // FUNDAMENTAL STUDY MATERIAL (BEGINNER -> INTERMEDIATE -> ADVANCED -> PRO)
  // =========================================================================
  const LEARN_TRACK_META = {
    history: {
      label: "History & Indices",
      short: "Origin of stock markets (1602/1875) & Index calculation",
      bannerTitle: "Track 0A: History of Share Markets & How Benchmark Indices Work",
      bannerDesc: "Trace equity markets from 1602 Amsterdam & 1875 Bombay (banyan tree Dalal Street) through SEBI/NSE electronic trading & T+1 settlement, plus Sensex/Nifty 50 free-float calculation.",
      nextLabel: "Next: Basic Terminology (20 Terms) →"
    },
    glossary: {
      label: "Basic Terminology",
      short: "20 essential stock market terms with definitions & examples",
      bannerTitle: "Track 0B: Essential Stock Market Terminology (Definitions & Examples)",
      bannerDesc: "Clear plain-English definitions and real ₹ NSE/BSE examples covering Shares, IPOs, Demat, Bull/Bear, Order types, Face Value, Dividends, Ex-Date, Splits, Buybacks, P/E, ROE, and SEBI.",
      nextLabel: "Next Level: 1. Beginner (Statements) →"
    },
    beginner: {
      label: "1. Beginner",
      short: "Financial statements & market foundations",
      bannerTitle: "Track 1: Beginner — Indian Stock Market Structure & Financial Statements",
      bannerDesc: "Build rock-solid fundamentals: NSE/BSE mechanics, Market Cap classification, P&L vs Balance Sheet vs Cash Flow, EPS, and governance basics.",
      nextLabel: "Next Level: 2. Intermediate (Ratios) →"
    },
    intermediate: {
      label: "2. Intermediate",
      short: "Profitability, solvency & valuation multiples",
      bannerTitle: "Track 2: Intermediate — Core Fundamental Ratios & Valuation Multiples",
      bannerDesc: "Learn to separate elite businesses from traps using ROE vs ROCE, OPM, Debt-to-Equity, P/E, P/B, and PEG ratios with Indian sector benchmarks.",
      nextLabel: "Next Level: 3. Advanced (Cash & Moats) →"
    },
    advanced: {
      label: "3. Advanced",
      short: "Cash conversion, moats, FII/DII & corporate actions",
      bannerTitle: "Track 3: Advanced — Forensics, Free Cash Flow, Economic Moats & Smart Money",
      bannerDesc: "Go deeper into CFO/EBITDA quality, promoter pledge/unpledge mechanics, FII/DII accumulation patterns, Splits, Bonus, Rights, and Buybacks.",
      nextLabel: "Next Level: 4. Pro (Valuation & Checklists) →"
    },
    pro: {
      label: "4. Pro",
      short: "DCF intrinsic value, sector models & entry/exit gates",
      bannerTitle: "Track 4: Pro — Intrinsic DCF Modeling, Sector Frameworks & Pre-Buy Checklists",
      bannerDesc: "Master multi-stage DCF valuation, sector-specific valuation playbooks (Banks vs IT vs Capex), 5-pillar scoring weights, and disciplined sell rules.",
      nextLabel: "Restart: History & Indices →"
    }
  };

  const LEARN_CURRICULUM = [
    // SECTION 0A: SHARE MARKET HISTORY & INDICES
    {
      id: "hist-1", level: "history", focus: "INDIA", tag: "Global & India History (1602–1875)",
      title: "0.1 Birth of Share Markets: Amsterdam 1602 to Bombay Banyan Tree (1875)",
      concept: "Modern equity markets began in 1602 when the Dutch East India Company (VOC) issued public shares on the Amsterdam Stock Exchange to fund ocean voyages. In India, cotton & company brokers began trading shares under a banyan tree at Horniman Circle (Dalal Street, Mumbai) in the 1850s.",
      formula: "Timeline: 1602 (Amsterdam VOC) → 1792 (NYSE Buttonwood) → 1855 (Bombay Banyan Tree) → 9 July 1875 (BSE founded as Native Share & Stock Brokers' Association).",
      example: "BSE (Bombay Stock Exchange) is Asia's oldest stock exchange. Its flagship BSE Sensex (30 bluechip companies, base year 1978–79 = 100) was introduced in 1986 and crossed 80,000+ within 45 years—over 800x wealth compounding before dividends.",
      watchout: "Before 1992, Indian trading ran via loud physical 'open-outcry' rings with paper share certificates prone to delays, theft, and fake signatures.",
      practice: { label: "Explore 5,200+ BSE Stocks", view: "screener", preset: "all" }
    },
    {
      id: "hist-2", level: "history", focus: "INDIA", tag: "Modern Reforms (1992–1996)",
      title: "0.2 1991 Liberalization, SEBI Powers (1992), NSE & Demat Revolution",
      concept: "India's 1991 economic opening triggered rapid capital market growth alongside the 1992 Harshad Mehta securities scam. To protect retail investors and eliminate floor manipulation, Parliament empowered SEBI (1992) and established NSE (1994).",
      formula: "Key Reforms: SEBI Act (1992 Regulator) → NSE Electronic Screen Trading (1994) → NSDL Dematerialization (1996) → NIFTY 50 Index (Base Nov 1995 = 1,000).",
      example: "Electronic matching made price discovery instant and anonymous across every Indian city, while Demat converted risky paper share certificates into safe digital balances held with NSDL/CDSL.",
      watchout: "Even with strict SEBI rules today, always inspect Promoter Pledging and corporate disclosures rather than relying on unverified social tips.",
      practice: { label: "Check NSE Listed Leaders", view: "screener", preset: "quality" }
    },
    {
      id: "hist-3", level: "history", focus: "INDIA", tag: "Modern Digital Era (2000–2026)",
      title: "0.3 Market Cycles (2000, 2008, 2020), Mutual Fund SIPs & T+1 Settlement",
      concept: "Every decade tests equity discipline: the 2000 Dot-Com bubble, 2008 Global Financial Crisis (~60% crash), and March 2020 COVID shock (~38% drop). Yet long-term Indian GDP and corporate profits lifted Sensex & Nifty to new highs after every downturn.",
      formula: "Modern Milestones: T+2 → T+1 Settlement (2023, fastest major market globally) · UPI ASBA IPOs · 15+ Cr Demat Accounts · Record Domestic SIP flows.",
      example: "During 2020–2025, steady monthly domestic SIPs (DIIs) frequently absorbed heavy foreign (FII) selling, stabilizing market breadth.",
      watchout: "Panicking and selling quality shares at market bottoms turns temporary unrealized volatility into permanent capital loss.",
      practice: { label: "Track Live FII vs DII Flows", view: "fii" }
    },
    {
      id: "hist-4", level: "history", focus: "FORMULA", tag: "Index Mechanics",
      title: "0.4 What Is a Stock Market Index & How Is It Calculated?",
      concept: "A stock market index is a statistical thermometer measuring the combined price movement of a curated basket of leading companies so investors can gauge overall market direction at a glance.",
      formula: "Index Level = (Current Sum of Free-Float MCap of Constituents / Base Period Free-Float MCap) × Base Value (e.g., Nifty Base = 1,000; Sensex Base = 100).",
      example: "India uses Free-Float Market Cap Weighting: if TCS has ₹10L Cr total MCap with 72% locked by promoters, only its ~28% publicly tradable shares (₹2.8L Cr) count toward its Nifty 50 weight!",
      watchout: "Heavyweight stocks (HDFC Bank, Reliance, ICICI Bank, Infosys, TCS) strongly move Nifty/Sensex points even when smaller stocks diverge.",
      practice: { label: "Sort Largest MCap Heavyweights", view: "screener", preset: "all" }
    },
    {
      id: "hist-5", level: "history", focus: "INDIA", tag: "Indian & Global Indices",
      title: "0.5 Benchmark Indices Guide: Sensex, Nifty 50, Sectoral & Global Peers",
      concept: "Different indices track distinct slices of the economy—large bluechips, mid-growth firms, banking, IT, volatility, or international US/European economies.",
      formula: "Core India: Sensex (30) · Nifty 50 (50) · Nifty Next 50 · Midcap 150 · Smallcap 250 · Bank Nifty · India VIX | Global: S&P 500 · Nasdaq 100 · Dow Jones · FTSE 100.",
      example: "India VIX measures expected 30-day market volatility (Fear Gauge): VIX < 13 indicates calm complacency; VIX > 22 indicates heightened fear or event uncertainty.",
      watchout: "Midcap & Smallcap indices typically fall 1.5x–2x deeper than Nifty 50 during corrections—align allocation to your holding horizon.",
      practice: { label: "Compare Domestic & Global Market News", view: "news" }
    },
    {
      id: "hist-6", level: "history", focus: "CHECKLIST", tag: "Index Rebalancing & ETFs",
      title: "0.6 Semi-Annual Index Rebalancing, ETFs & Hurdle Benchmark",
      concept: "Indices stay self-cleansing: every March and September, NSE/BSE remove declining firms and induct fast-growing high-MCap leaders. Index Funds & ETFs (e.g., NiftyBees) replicate this automatically.",
      formula: "Active Alpha = Your Portfolio CAGR − Nifty 50 TRI CAGR (Total Return Index including reinvested dividends).",
      example: "Over 20+ years, Nifty 50 TRI has delivered ~12%–14% CAGR. Active stock picking only adds value if your fundamentally researched companies outperform the index after taxes and effort.",
      watchout: "When judging returns, always compare against Nifty 50 TRI (Total Return), not just price-only returns.",
      practice: { label: "Run 5-Pillar Buy/Sell Signals", view: "signals" }
    },

    // SECTION 0B: BASIC TERMINOLOGY (20 ESSENTIAL TERMS: DEFINITION + EXAMPLE)
    {
      id: "term-1", level: "glossary", focus: "INDIA", tag: "Ownership Basics",
      title: "Term 01: Share / Equity",
      concept: "Definition: A unit representing fractional legal ownership in a corporation, granting rights to residual profits (dividends), capital appreciation, and AGM voting.",
      formula: "Your Ownership % = (Shares You Hold / Total Diluted Company Shares) × 100.",
      example: "Example: Buying 100 shares of ITC at ₹480 (₹48,000 invested) makes you a co-owner eligible for dividends and AGM votes proportional to your shares.",
      watchout: "Shareholders rank last in liquidation behind bondholders and banks—always verify balance sheet safety.",
      practice: { label: "Inspect Top Equity Stocks", view: "screener", preset: "all" }
    },
    {
      id: "term-2", level: "glossary", focus: "INDIA", tag: "Primary Market",
      title: "Term 02: IPO (Initial Public Offering) & FPO",
      concept: "Definition: An IPO is the first sale of a private company's shares to public investors to list on NSE/BSE and raise capital. An FPO (Follow-on Public Offer) issues fresh shares after already being listed.",
      formula: "Issue Size = Fresh Issue (cash goes into company growth/debt repayment) + Offer For Sale / OFS (cash goes to exiting promoters/PE funds).",
      example: "Example: In a ₹1,000 Cr IPO with ₹700 Cr OFS and ₹300 Cr Fresh Issue, only ₹300 Cr funds future business expansion while ₹700 Cr pays early investors.",
      watchout: "Never bid blindly for 'grey market listing gain'—check P/E valuation and profit quality against listed peers first.",
      practice: { label: "Track IPO Listings in News", view: "news" }
    },
    {
      id: "term-3", level: "glossary", focus: "FORMULA", tag: "Company Size",
      title: "Term 03: Market Capitalization (MCap)",
      concept: "Definition: Total market value of a listed company's equity at the current share price—used to classify Large, Mid, Small, and Micro caps regardless of stock price per share.",
      formula: "Market Cap = Live Share Price × Total Shares Outstanding.",
      example: "Example: A ₹200 stock with 500 Cr shares (₹1,00,000 Cr MCap) is a giant Large Cap, whereas a ₹4,000 stock with 50 Lakh shares (₹2,000 Cr MCap) is a Small Cap!",
      watchout: "Never confuse a 'low share price' (₹25) with a 'cheap company'—always check MCap and P/E.",
      practice: { label: "Filter by MCap Tier", view: "screener", preset: "all" }
    },
    {
      id: "term-4", level: "glossary", focus: "INDIA", tag: "Infrastructure",
      title: "Term 04: Demat Account, Trading Account & Depositories (NSDL/CDSL)",
      concept: "Definition: A Demat (Dematerialized) account securely stores your shares in electronic form at NSDL or CDSL; a Trading account executes buy/sell orders through your broker.",
      formula: "3-in-1 Equity Flow: Bank Account (Money) ⇄ Broker Trading Account (Orders) ⇄ NSDL/CDSL Demat (Shares).",
      example: "Example: When you buy 10 shares of TCS today on NSE, shares arrive safely in your NSDL/CDSL Demat account on the next business day (T+1 settlement).",
      watchout: "Verify holding statements directly via CDSL Easi / NSDL CAS and ensure shares are not wrongly pledged.",
      practice: { label: "Inspect Exchange Coverage", view: "screener", preset: "all" }
    },
    {
      id: "term-5", level: "glossary", focus: "INDIA", tag: "Market Cycles",
      title: "Term 05: Bull Market vs Bear Market & Correction",
      concept: "Definition: A Bull Market is a sustained ≥20% advance powered by rising earnings and confidence. A Correction is a 10%–19% pullback; a Bear Market is a ≥20% decline from recent peaks.",
      formula: "Drawdown % = (Current Level − Peak Level) / Peak Level × 100.",
      example: "Example: Nifty's fall from ~12,400 to ~7,511 (-39%) in March 2020 was a sharp Bear phase, followed by a multi-year Bull market surpassing 24,000+.",
      watchout: "In euphoric Bull markets, poor-quality cyclical stocks surge too—stay anchored to ROCE and FCF.",
      practice: { label: "Screen Quality Compounders", view: "screener", preset: "quality" }
    },
    {
      id: "term-6", level: "glossary", focus: "FORMULA", tag: "Order Book & Liquidity",
      title: "Term 06: Bid Price, Ask Price & Bid-Ask Spread",
      concept: "Definition: Bid is the highest price buyers currently offer; Ask (Offer) is the lowest price sellers demand. The gap between them is the Spread, measuring trading liquidity.",
      formula: "Spread % = (Best Ask − Best Bid) / Mid Price × 100 (Tight < 0.1% is liquid).",
      example: "Example: On Reliance, Bid ₹1,350.00 / Ask ₹1,350.10 gives a tiny ₹0.10 spread. On a thinly traded micro-cap, Bid ₹98 / Ask ₹104 costs you 6% immediately if using a Market Order!",
      watchout: "Always check Volume & Spread before buying Small/Micro-caps; use Limit Orders to prevent slippage.",
      practice: { label: "Explore Liquid Stocks (>₹500 Cr)", view: "signals" }
    },
    {
      id: "term-7", level: "glossary", focus: "CHECKLIST", tag: "Order Execution",
      title: "Term 07: Market Order, Limit Order & Stop-Loss (SL)",
      concept: "Definition: A Market Order buys/sells immediately at best available price. A Limit Order executes ONLY at your exact chosen price or better. A Stop-Loss triggers an exit if price falls to a downside threshold.",
      formula: "Buy Limit ≤ Target Price | Sell Stop-Loss triggers if Live Price ≤ SL Trigger.",
      example: "Example: Stock trades at ₹510, you set a Buy Limit at ₹495 to enter on a dip, and set an Alert or Stop-Loss review if thesis metrics break.",
      watchout: "Never place Market Orders right at 09:15 AM opening minutes on illiquid stocks—wide opening spreads can fill at shocking prices.",
      practice: { label: "Set Price Watchlist Alerts", view: "alerts" }
    },
    {
      id: "term-8", level: "glossary", focus: "INDIA", tag: "Price Context",
      title: "Term 08: 52-Week High, 52-Week Low & Volume",
      concept: "Definition: The highest and lowest share prices traded over the past 1 year (52 weeks), paired with Volume (total shares traded in a day/period confirming conviction).",
      formula: "Delivery % = (Shares Moved to Demat / Total Traded Shares) × 100.",
      example: "Example: When a strong fundamental stock hits a 52W High on 3x average volume after great Q3 results, institutional accumulation is often underway.",
      watchout: "Buying a stock just because it is 'near 52W Low' without checking falling profits or rising debt can trap you in a sinking ship.",
      practice: { label: "Sync Live Intraday Prices", view: "screener", preset: "all" }
    },
    {
      id: "term-9", level: "glossary", focus: "REDFLAG", tag: "Risk Guardrails",
      title: "Term 09: Upper Circuit, Lower Circuit & ASM / GSM Lists",
      concept: "Definition: Exchanges enforce daily price bands (2%, 5%, 10%, or 20%) on non-F&O shares to curb panic or artificial spikes. SEBI/Exchanges place suspicious stocks under ASM/GSM surveillance.",
      formula: "Circuit Hit: Buyers only / zero sellers (Upper Circuit) OR Sellers only / zero buyers (Lower Circuit).",
      example: "Example: If a ₹100 stock has a 5% band, trading locks at ₹105 (Upper) or ₹95 (Lower)—during Lower Circuits, you cannot exit even if you place a sell order!",
      watchout: "Avoid chasing penny stocks locked in consecutive 5% Upper Circuits—operators often trap retail buyers when circuits reverse to Lower Circuits.",
      practice: { label: "Check Pledge Risk Signals", view: "pledge" }
    },
    {
      id: "term-10", level: "glossary", focus: "FORMULA", tag: "Share Structure",
      title: "Term 10: Face Value (Par Value) vs Market Price",
      concept: "Definition: Face Value is the nominal accounting value per share printed in a company's Memorandum (typically ₹10, ₹5, ₹2, or ₹1 in India). Market Price is what buyers pay today.",
      formula: "Authorized/Paid-up Share Capital = Total Shares × Face Value | Dividend % (e.g. 200%) is declared on Face Value!",
      example: "Example: If a stock has Face Value ₹2 and Live Price ₹1,000, a '200% dividend' means 200% × ₹2 = ₹4 per share (0.4% yield)—NOT ₹2,000!",
      watchout: "Beginners often mistake '500% dividend' for 5x return—always compute Dividend Yield = DPS / Live Market Price.",
      practice: { label: "Track Dividend Declarations", view: "events" }
    },
    {
      id: "term-11", level: "glossary", focus: "FORMULA", tag: "Shareholder Payouts",
      title: "Term 11: Dividend & Dividend Yield (%)",
      concept: "Definition: A Dividend is cash profit distributed directly to shareholders (Interim = mid-year; Final = post-AGM). Dividend Yield measures annual cash income per ₹100 invested.",
      formula: "Dividend Yield (%) = (Annual Dividend Per Share / Current Share Price) × 100.",
      example: "Example: Coal India paying ₹25/share annual dividend at a ₹400 share price gives a 6.25% Dividend Yield—competitive with bank FD post-tax returns plus growth potential.",
      watchout: "Ultra-high yields (>10%) can drop next year if driven by a one-off special dividend or falling cyclical commodity prices.",
      practice: { label: "View Upcoming Dividend Actions", view: "events" }
    },
    {
      id: "term-12", level: "glossary", focus: "INDIA", tag: "Corporate Action Dates",
      title: "Term 12: Ex-Date, Record Date & Book Closure",
      concept: "Definition: Record Date is when the company checks shareholder lists for Dividends/Splits/Bonus. Under India's T+1 cycle, Ex-Date is typically the same day or 1 day prior—shares bought ON or AFTER Ex-Date do NOT receive the benefit.",
      formula: "Eligibility Rule: Buy BEFORE the Ex-Date (on or before T−1) so shares settle into your Demat by Record Date.",
      example: "Example: If GAIL sets Ex-Date = 22-Dec-2026 for a ₹5 Interim Dividend, buying on 21-Dec qualifies; buying on 22-Dec trades 'Ex-Dividend' (price adjusts down by ~₹5).",
      watchout: "Use the 📅 Events tab to spot upcoming Ex-Dates well in advance.",
      practice: { label: "Check Upcoming Ex-Dates", view: "events" }
    },
    {
      id: "term-13", level: "glossary", focus: "FORMULA", tag: "Corporate Actions",
      title: "Term 13: Stock Split vs Bonus Shares",
      concept: "Definition: A Stock Split cuts Face Value to multiply shares (making price affordable). A Bonus Issue distributes free extra shares from accumulated Reserves without changing Face Value.",
      formula: "1:5 Split (FV ₹10 → ₹2): 1 share @ ₹2,500 → 5 shares @ ₹500 | 1:1 Bonus: 1 share @ ₹1,000 → 2 shares @ ₹500 (Total value unchanged).",
      example: "Example: Cutting a ₹20,000 share via a 1:5 Stock Split brings price near ₹4,000, improving retail participation and bid-ask liquidity.",
      watchout: "Neither Split nor Bonus prints free cash—long-term gains still depend entirely on growing EPS & ROCE.",
      practice: { label: "See Live Splits & Bonus Filings", view: "events" }
    },
    {
      id: "term-14", level: "glossary", focus: "FORMULA", tag: "Capital Return",
      title: "Term 14: Share Buyback & Rights Issue",
      concept: "Definition: In a Buyback, the company spends surplus cash to repurchase and cancel its own shares (boosting EPS for remaining holders). In a Rights Issue, existing owners are offered fresh shares at a discount to raise capital.",
      formula: "Buyback Impact: Lower Share Count → Higher EPS = PAT / Fewer Shares | Rights Ratio e.g. 1:5 @ Discounted Price.",
      example: "Example: When TCS or Infosys launches a Tender Buyback at a premium, it efficiently returns excess cash and lifts ROE.",
      watchout: "Repeated Rights Issues by a loss-making debt-heavy firm often signal cash starvation—be extra cautious.",
      practice: { label: "Track Buybacks & Rights Tab", view: "events" }
    },
    {
      id: "term-15", level: "glossary", focus: "INDIA", tag: "Shareholding Pattern",
      title: "Term 15: Promoter, FII & DII Shareholding",
      concept: "Definition: Promoters are founding families/parent entities running control; FIIs (Foreign Institutional Investors) are overseas global funds; DIIs (Domestic Institutional Investors) are Indian Mutual Funds, LIC, and Banks.",
      formula: "Total Equity (100%) = Promoter % + FII % + DII % + Public/Retail %.",
      example: "Example: If Promoter holds 52%, FII 22% (up +1.8% in 3M), DII 16% (up +1.2% in 3M), and Public 10%, strong institutional ownership is absorbing floating supply.",
      watchout: "Monitor quarterly FII/DII shifts in the 🏦 FII / DII tab—sudden promoter selling + rising retail % is often a distribution warning.",
      practice: { label: "Inspect 3M/6M FII & DII Shifts", view: "fii" }
    },
    {
      id: "term-16", level: "glossary", focus: "REDFLAG", tag: "Governance Risk",
      title: "Term 16: Promoter Pledging & Unpledging",
      concept: "Definition: Promoters sometimes mortgage ('pledge') their personal company shares with banks/NBFCs to raise loans. Unpledging ('revocation') releases those mortgaged shares once loans are repaid.",
      formula: "Pledged of Promoter % = (Pledged Shares / Total Promoter Shares) × 100.",
      example: "Example: If a promoter holds 60% equity and pledges half of it (50% of Promoter stake = 30% of company), a 35% stock crash can force lenders to dump pledged shares automatically.",
      watchout: "Check 🔒 Pledge & 🔓 Unpledge tabs: prefer 0%–5% pledge companies or monitor rapid unpledging turnarounds.",
      practice: { label: "Inspect High Pledge Risks", view: "pledge" }
    },
    {
      id: "term-17", level: "glossary", focus: "FORMULA", tag: "Valuation Metrics",
      title: "Term 17: EPS & P/E Ratio (Price-to-Earnings)",
      concept: "Definition: EPS (Earnings Per Share) is profit earned for each share over the trailing 12 months (TTM). P/E Ratio divides live Share Price by EPS to show how expensive the earnings stream is.",
      formula: "P/E = Share Price / EPS (TTM) | Earnings Yield = 1 / P/E = EPS / Price × 100.",
      example: "Example: Stock Price ₹1,200 with EPS ₹60 trades at 20x P/E (5.0% earnings yield). If EPS grows to ₹90 while P/E stays 20x, price compounds cleanly to ₹1,800.",
      watchout: "Never rely on P/E alone—compare against industry median P/E and expected profit growth (PEG).",
      practice: { label: "Filter Fair Value P/E Stocks", view: "screener", preset: "value" }
    },
    {
      id: "term-18", level: "glossary", focus: "FORMULA", tag: "Quality Metrics",
      title: "Term 18: Book Value, P/B Ratio, ROE & ROCE",
      concept: "Definition: Book Value is Net Worth (Assets − Liabilities) belonging to shareholders; P/B = Price / Book Value. ROE measures profit on Equity; ROCE measures profit on Equity + Debt combined.",
      formula: "P/B = Price / Book Value | ROE = PAT / Equity | ROCE = EBIT / (Equity + Debt).",
      example: "Example: An Indian Bank with Book Value ₹300, ROE 17%, and clean loans trading at ₹600 (2.0x P/B) compounds steadily as Book Value grows.",
      watchout: "ROE ≥ 15% + ROCE ≥ 18% with Low Debt separates real compounders from leveraged illusions.",
      practice: { label: "Screen Quality Compounders", view: "screener", preset: "quality" }
    },
    {
      id: "term-19", level: "glossary", focus: "INDIA", tag: "Stock Types",
      title: "Term 19: Bluechip, Cyclical vs Defensive & Penny Stocks",
      concept: "Definition: Bluechips are resilient market leaders (TCS, HDFC Bank). Defensives (FMCG, Pharma) hold steady demand in recessions; Cyclicals (Metals, Auto, Cement) surge in booms and drop in slowdowns. Penny stocks are ultra-tiny low-price microcaps.",
      formula: "Risk Spectrum: Bluechip Defensives (Lower Volatility) → Midcap Compounders → Cyclicals → Speculative Penny Microcaps (Highest Risk).",
      example: "Example: Metals trade at deceptively low P/E (6x) right at cycle profit peaks and high P/E right at cycle bottoms—buy cyclicals cautiously during downturns, not peak margins!",
      watchout: "Beginners frequently over-allocate to '₹10 penny tips' and lose 80%—start your core portfolio in liquid Bluechips/Midcaps.",
      practice: { label: "Browse Zero-Debt Leaders", view: "screener", preset: "zerodebt" }
    },
    {
      id: "term-20", level: "glossary", focus: "INDIA", tag: "Regulation & Strategy",
      title: "Term 20: SEBI, Mutual Funds / Index ETFs & Diversification",
      concept: "Definition: SEBI (Securities & Exchange Board of India) regulates exchanges, brokers, mutual funds, and listed disclosures. ETFs let you buy an entire index like Nifty 50 in 1 unit. Diversification spreads capital across sectors.",
      formula: "Ideal Retail Portfolio: Core Nifty 50 / Flexi-Cap + 12–20 Fundamentally Vetted Stocks across 5+ Sectors (Max 5%–8% per stock).",
      example: "Example: Combining 15 high-ROCE stocks across IT, Banking, Healthcare, FMCG, and Capital Goods ensures one sector slowdown cannot derail your wealth.",
      watchout: "Owning 50+ random stocks causes over-diversification; owning only 2–3 stocks creates dangerous concentration risk.",
      practice: { label: "Verify Signals Across Sectors", view: "signals" }
    },

    // LEVEL 1: BEGINNER (6 Detailed Modules with Practical Real-Life Analogies)
    {
      id: "beg-1", level: "beginner", focus: "INDIA", tag: "Market Foundations",
      title: "1.1 Equity Ownership, NSE/BSE & Market Cap Tiers",
      concept: "Buying even 1 share makes you a fractional owner entitled to future profits, dividends, and net worth—not just a ticker price moving on a screen. In India, SEBI classifies companies into Large, Mid, and Small caps by total business size.",
      formula: "Market Cap = Share Price × Total Shares | Enterprise Value (EV) = Market Cap + Total Debt − Cash & Bank Balance.",
      realLife: "Imagine you and 19 neighbors pool ₹50,000 each (Total ₹10 Lakh) to start a popular neighborhood dairy & tiffin center. You own 5% of the business! Large Cap is like a national 1,000-store supermarket chain (DMart/Reliance); Mid Cap is a fast-growing 25-outlet regional chain; Small Cap is a single high-potential local outlet.",
      example: "SEBI Tiers: Large Cap (> ₹20,000 Cr · Top 100 stocks like TCS/HDFC Bank), Mid Cap (₹5,000–20,000 Cr · Ranks 101–250), Small Cap (< ₹5,000 Cr · Ranks 251+). Dual-listed firms trade on both NSE & BSE.",
      watchout: "Micro-caps (< ₹500 Cr) carry thin liquidity, wide bid-ask spreads, and 5% circuit locks where you can get trapped unable to exit.",
      practice: { label: "Browse Screener by Cap Tier", view: "screener", preset: "all" }
    },
    {
      id: "beg-2", level: "beginner", focus: "FORMULA", tag: "Financial Statements",
      title: "1.2 Income Statement (P&L): Revenue to Net Profit (PAT)",
      concept: "The Profit & Loss (P&L) statement tracks sales, raw material & staff costs, depreciation, interest, and taxes over a quarter (3M) or fiscal year (Apr–Mar) to arrive at true bottom-line shareholder earnings.",
      formula: "Revenue − Operating Costs = EBITDA | EBITDA − Depreciation = EBIT | EBIT − Interest − Tax = PAT (Net Profit)",
      realLife: "Take a neighborhood Udupi Restaurant: Monthly customer bills = Revenue (₹5,00,000). Subtract groceries, chef salaries, rent & electricity (₹4,00,000) → Operating Profit / EBITDA = ₹1,00,000 (20% OPM). Subtract kitchen equipment wear (Depreciation ₹15k), bank loan interest (₹10k), and tax (₹20k) → Take-home PAT = ₹55,000.",
      example: "Look for consistent YoY Revenue Growth ≥ 10–12% paired with PAT Growth ≥ Revenue Growth. Always inspect Consolidated statements (parent + subsidiaries) over Standalone.",
      watchout: "If the restaurant sells its old delivery van once for ₹80,000 ('Other Income'), monthly profit spikes artificially once—never value a stock on one-time Other Income!",
      practice: { label: "Screen Profitable Growers", view: "screener", preset: "growth" }
    },
    {
      id: "beg-3", level: "beginner", focus: "FORMULA", tag: "Financial Statements",
      title: "1.3 Balance Sheet & Cash Flow Statement (Paper Profit vs Cash)",
      concept: "The P&L measures profit on paper; the Balance Sheet records what a business owns (Assets) vs owes (Debt/Payables) on 31 March; the Cash Flow statement proves whether customers actually paid cash into the bank.",
      formula: "Assets = Shareholders' Equity + Total Debt | Free Cash Flow (FCF) = Cash Flow from Operations (CFO) − Capex",
      realLife: "Your household Net Worth: Flat worth ₹60L + Fixed Deposit ₹5L minus Home Loan ₹25L = Equity ₹40L. Now imagine a wholesale saree shop shows ₹2,00,000 P&L profit in March because it billed ₹5L of sarees on credit—yet zero cash arrived in the bank ('Receivables jumped') while supplier bills were paid. Paper profit exists, bank cash fell (Negative CFO)!",
      example: "In Screener Deep Dive tables, prioritize Indian companies with rising Reserves, D/E ≤ 0.5, and cumulative CFO ≥ cumulative PAT over 5–10 years.",
      watchout: "Companies reporting 20% PAT growth every year while CFO stays zero/negative and Debt keeps rising are often cooking sales on fake credit.",
      practice: { label: "Try Zero-Debt Cash Screener", view: "screener", preset: "zerodebt" }
    },
    {
      id: "beg-4", level: "beginner", focus: "INDIA", tag: "Shareholder Basics",
      title: "1.4 EPS, Book Value, Promoter Skin & Equity Dilution",
      concept: "Per-share numbers translate massive ₹ Crore company figures to a single share so you can compare earnings and net worth directly against the live market price, while tracking promoter commitment.",
      formula: "EPS (TTM) = Net Profit / Shares | Book Value/Share = Net Worth / Shares | Ownership Safety = Promoter % & Unpledged %",
      realLife: "You & 3 partners form a Medical Diagnostics Lab divided into 10,000 shares. Promoters keep 7,000 shares (70% skin in the game); public gets 3,000 shares. Annual PAT = ₹2,00,000 → EPS = ₹20/share. If the lab issues 10,000 extra cheap shares to insiders ('dilution'), your profit per share halves from ₹20 to ₹10 overnight!",
      example: "High Indian promoter skin (45%–75%) aligns owner wealth with minority investors. Watch quarterly Promoter Holding changes & verify pledging stays near 0%.",
      watchout: "If Promoter Holding drops sharply quarter after quarter OR >25% of promoter shares are pledged, investigate why owners are cashing out or borrowing against shares.",
      practice: { label: "Check High Promoter Skin", view: "screener", preset: "promoter" }
    },
    {
      id: "beg-5", level: "beginner", focus: "FORMULA", tag: "Compounding & Inflation",
      title: "1.5 Time Value of Money, Inflation & Power of Compounding",
      concept: "Money loses purchasing power each year due to inflation (~6% in India). Fundamental investing aims to compound capital significantly faster than inflation & FD rates (~7%) over 5–20+ years.",
      formula: "Future Value = Principal × (1 + CAGR)^Years | Rule of 72: Years to Double Money ≈ 72 / Annual Return %",
      realLife: "In 1995, a cutting chai cost ₹2 and a monthly family grocery basket cost ₹2,500; today that same chai is ₹15–₹20 and groceries cost ₹15,000+. Keeping ₹1,00,000 idle in a 3.5% savings account actually shrinks real purchasing power every year! At 15% CAGR (doubling every 4.8 years), ₹1 Lakh compounds to ~₹4.0L in 10 yrs, ~₹16.4L in 20 yrs, and ~₹66.2L in 30 yrs.",
      example: "In Indian equities, companies sustaining 18%+ ROCE and reinvesting profits naturally compound share prices in step with long-term EPS growth.",
      watchout: "Checking stock prices 10 times a day causes premature selling at +20% gains, killing the biggest multi-year compounding leg (years 8 to 20).",
      practice: { label: "Explore Top Fundamental Signals", view: "signals" }
    },
    {
      id: "beg-6", level: "beginner", focus: "INDIA", tag: "Taxes & Annual Reports",
      title: "1.6 How to Read an Annual Report + Indian Tax Rules (STCG/LTCG)",
      concept: "Every listed Indian company publishes an Annual Report before its AGM. Alongside financial ratios, smart investors know holding-period tax impact and which Annual Report sections reveal honest management.",
      formula: "India Equity Capital Gains: STCG (< 12 months) = 20% | LTCG (> 12 months) = 12.5% above ₹1.25 Lakh annual exemption.",
      realLife: "Just as you inspect building structure, property papers, and society audit before buying an apartment rather than judging only the paint color, read 3 core sections before holding a stock for years: (1) Management Discussion & Analysis (MD&A), (2) Independent Auditor's Report, and (3) Balance Sheet footnotes!",
      example: "Holding fundamentally sound compounders >12 months slashes tax drag vs frequent churn, while letting LTCG ₹1.25L yearly tax-free harvest compound.",
      watchout: "Warning signs in Auditor Reports: 'Qualified Opinion', 'Emphasis of Matter', sudden resignation of statutory auditor mid-year, or delayed financial filings.",
      practice: { label: "Track Latest Corporate Filings", view: "events" }
    },

    // LEVEL 2: INTERMEDIATE (6 Detailed Modules with Practical Real-Life Analogies)
    {
      id: "int-1", level: "intermediate", focus: "FORMULA", tag: "Capital Efficiency",
      title: "2.1 ROE vs ROCE — Exposing Debt-Driven Returns",
      concept: "ROE measures return earned on Shareholders' Equity alone; ROCE measures return on Total Capital Employed (Equity + Debt). Comparing both exposes whether profits come from genuine business superiority or dangerous borrowing.",
      formula: "ROE = PAT / Equity | ROCE = EBIT / (Equity + Total Debt). Target: Non-financial Compounders ROCE ≥ 18%, ROE ≥ 15%.",
      realLife: "Two transport operators buy identical ₹10 Lakh trucks. Ramesh puts ₹10L own cash (Zero Debt) and earns ₹2.5L profit → ROE = 25%, ROCE = 25%. Suresh puts only ₹2L own cash + borrows ₹8L at 10% (₹80k EMI interest), earning ₹2.2L before interest → ₹1.4L PAT. Suresh boasts '70% ROE!' (₹1.4L/₹2L), yet his real business efficiency (ROCE = 22%) is LOWER and a 3-month freight slowdown lets bank EMIs crush him!",
      example: "FMCG, IT, and Specialty Leaders (TCS, Nestle, Pidilite) sustain >25% ROCE with minimal debt; high ROE (>20%) paired with low ROCE (<11%) warns of heavy debt leverage.",
      watchout: "Be wary of companies expanding Sales while ROCE keeps dropping every year—growth at below-cost-of-capital destroys shareholder value.",
      practice: { label: "Filter ROCE ≥ 20% Compounders", view: "screener", preset: "quality" }
    },
    {
      id: "int-2", level: "intermediate", focus: "FORMULA", tag: "Margins & Pricing Power",
      title: "2.2 OPM (EBITDA %), Net Margin & Operating Leverage",
      concept: "Operating Profit Margin (OPM) shows operating efficiency before financing & taxes. Operating Leverage occurs when fixed costs stay steady while sales climb, causing profits to grow exponentially faster than revenue.",
      formula: "OPM (%) = Operating Profit / Revenue × 100 | Operating Leverage = % Change in EBIT / % Change in Revenue",
      realLife: "Think of a Cinema Multiplex or Software Product: Screening a movie for 40 people or 200 people costs the exact same hall rent, AC, and projector electricity (Fixed Cost). Up to 80 seats, the hall barely breaks even; once fixed costs are covered, almost every extra ₹300 ticket drops straight to Operating Profit—tripling profit on a 40% jump in attendance!",
      example: "Compare OPM only within peers: Software/Pharma APIs typically run 20%–30% OPM; Supermarkets/Auto dealers run 5%–9% OPM (high volume compensates).",
      watchout: "Operating Leverage cuts BOTH ways! When fixed-cost factories suffer a 20% drop in orders, OPM collapses swiftly into losses.",
      practice: { label: "Analyze High-Margin Leaders", view: "signals" }
    },
    {
      id: "int-3", level: "intermediate", focus: "REDFLAG", tag: "Balance Sheet & Working Capital",
      title: "2.3 Debt-to-Equity, Interest Coverage & Cash Conversion Cycle",
      concept: "Debt safety requires checking Debt-to-Equity (stock of debt), Interest Coverage (ability to pay yearly interest), and Working Capital Days (how long cash sits locked in inventory and unpaid customer credit).",
      formula: "D/E = Debt / Equity (Target ≤ 0.5) | Interest Coverage = EBIT / Interest (Safe ≥ 3.0x) | CCC Days = Inventory + Receivable − Payable Days",
      realLife: "Suppose you manufacture cotton garments: Suppliers force you to pay for fabric in 15 days (Payables), cloth sits in factory & warehouse for 60 days (Inventory), and retail chains pay your invoice after 90 days (Receivables). Cash stays trapped for 135 days! The faster your factory grows, the MORE bank overdraft you need just to survive. Conversely, a dairy/FMCG brand collects cash daily (0 Receivable Days) while paying suppliers in 45 days—negative working capital funds growth FREE!",
      example: "Non-financial target: D/E ≤ 0.5, Interest Coverage ≥ 4x. Note: Banks & NBFCs borrow money as raw material so D/E does not apply to Financials.",
      watchout: "Rising Inventory Days + rising Receivable Days faster than Sales growth is the #1 early symptom of demand slowdown or dealer channel stuffing.",
      practice: { label: "Filter Low-Debt Value Stocks", view: "screener", preset: "value" }
    },
    {
      id: "int-4", level: "intermediate", focus: "FORMULA", tag: "Valuation Multiples",
      title: "2.4 P/E, P/B, EV/EBITDA, Earnings Yield & PEG Ratio",
      concept: "Valuation tells you whether a wonderful business is priced sensibly or already baking in 10 years of perfection. Combine Earnings Multiples (P/E), Growth-adjusted Multiples (PEG), and Debt-inclusive Multiples (EV/EBITDA).",
      formula: "P/E = Price / EPS | PEG = P/E ÷ Annual Profit Growth % (Target ≤ 1.0–1.2) | EV/EBITDA = (MCap + Debt − Cash) / EBITDA",
      realLife: "Suppose your friend offers to sell his thriving Medical Pharmacy earning ₹10 Lakh/year net profit. At ₹1.5 Crore (15x P/E), you recover your money in 15 years—or just ~7 years if profits grow 20% yearly (PEG = 15 ÷ 20 = 0.75, attractive!). If he demands ₹8 Crore (80x P/E), even an amazing pharmacy needs 80 years of flat earnings to repay your cost—any growth hiccup slashes valuation sharply!",
      example: "Compare live P/E vs 5Y Historical Median P/E. Use P/B primarily for Banks/NBFCs/Insurance; use EV/EBITDA for capital-heavy Cement, Steel, Telecom, and Hotels.",
      watchout: "Cheap P/E (< 8x) on peak cyclical earnings (steel/sugar/chemicals at top margin) quickly becomes 30x when commodity prices normalize downward!",
      practice: { label: "Run Deep Value + FCF Screen", view: "screener", preset: "value" }
    },
    {
      id: "int-5", level: "intermediate", focus: "FORMULA", tag: "Capital Allocation",
      title: "2.5 Dividend Policy, Retained Earnings & Equity Dilution Check",
      concept: "Every ₹100 of annual PAT has 4 uses: reinvest into growth Capex, pay down Debt, distribute Dividends, or Buyback shares. Great managers reinvest only when incremental ROCE exceeds ~15–18%.",
      formula: "Retention Ratio = 1 − Dividend Payout % | Sustainable Growth Rate = ROE × Retention Ratio",
      realLife: "If your profitable bakery opens new outlets earning 30% annual return on invested capital, keeping 80% of profits inside the business compounds wealth wildly faster than paying it out as taxable dividends. Once all neighborhoods are saturated and new expansion earns only 7% (FD rate), the smart owner pays surplus profits back to you via Dividends or Buybacks!",
      example: "Check Equity Capital history in Screener Deep Dive: stable share count over 5–10 years + steady dividends/buybacks beats companies constantly issuing fresh QIP/preferential shares.",
      watchout: "Suspicious red flag: paying large dividends while simultaneously borrowing fresh high-interest debt to fund routine operations.",
      practice: { label: "Check Long-Term Financial Statements", view: "screener", preset: "quality" }
    },
    {
      id: "int-6", level: "intermediate", focus: "INDIA", tag: "Peer & Cycle Analysis",
      title: "2.6 Apples-to-Apples Peer Comparison & Sector Cyclicality",
      concept: "No company exists in a vacuum—its margins, growth, and P/E are shaped by sector structure, commodity input prices, and economic tailwinds. Always compare companies directly against 3–5 same-sector peers.",
      formula: "Relative Strength Test: Compare Company's (Rev Growth, OPM %, ROCE %, D/E, P/E) vs Top 3 Same-Sector Competitors.",
      realLife: "Imagine an umbrella shop's sales jump 300% during July monsoon while a soft-drink stall slows down—neither owner suddenly became a genius or a failure overnight, the season shifted! Similarly, Cement, Steel, Shipping, and Hotels expand margins during housing/infra upcycles and contract during gluts. Comparing an airline's OPM directly to an IT firm makes zero sense; compare IndiGo vs SpiceJet!",
      example: "In our Screener, pick one Sector dropdown (e.g., Capital Goods or Healthcare) and sort by ROCE % or Signal Score to spot the genuine category champion.",
      watchout: "Extrapolating a 2-year boom in cyclical commodities (sugar, paper, shipping, metals) as permanent '25% growth forever' causes massive cyclical losses.",
      practice: { label: "Filter by Single Sector Leaders", view: "screener", preset: "all" }
    },

    // LEVEL 3: ADVANCED (6 Detailed Modules with Practical Real-Life Forensics)
    {
      id: "adv-1", level: "advanced", focus: "REDFLAG", tag: "Cash Forensics",
      title: "3.1 Cash Conversion Forensics: CFO/EBITDA & Capex Reality",
      concept: "Profits can be smoothed via accounting estimates, depreciation periods, or aggressive billing; Operating Cash Flow is hard bank truth. Check cumulative 5Y CFO/EBITDA and whether Maintenance Capex eats away reported profits.",
      formula: "Cash Conversion = Cumulative 5Y CFO / Cumulative 5Y EBITDA (Target ≥ 70–75%) | FCF Yield = Free Cash Flow / Market Cap",
      realLife: "Suppose a highway contractor wins huge projects and reports ₹100 Cr P&L profit this year, yet clients withhold payment over disputes so Receivables swell by ₹160 Cr and bank CFO is -₹40 Cr! Worse, the contractor spends ₹70 Cr yearly just replacing worn excavators ('Maintenance Capex')—real cash left for owners is zero. Compare that to an FMCG or Exchange (CDSL/DMart) collecting cash upfront every day with CFO > 90% of EBITDA!",
      example: "Verify Cash Flow from Operations (CFO) vs Net Profit annually inside the Deep Dive drawer: persistent CFO << PAT for 3+ years demands extra skepticism.",
      watchout: "Capitalizing routine repair/salary costs as 'Intangible Assets / CWIP' hides real expenses off the P&L to fake higher profits—watch unexplained surges in Intangible Assets!",
      practice: { label: "Explore Zero-Debt Cash Cows", view: "screener", preset: "zerodebt" }
    },
    {
      id: "adv-2", level: "advanced", focus: "INDIA", tag: "Competitive Advantage",
      title: "3.2 Economic Moats, Pricing Power & Reinvestment Runway",
      concept: "High profits attract fierce competition until returns drop to average—UNLESS an Economic Moat protects market share & pricing power, paired with a massive runway to reinvest profits at high ROCE.",
      formula: "Intrinsic Compounding Power ≈ Reinvestment Rate × Incremental ROCE (ROIC on new capital deployed)",
      realLife: "Contrast two businesses: (A) A generic roadside tea stall earns great 40% margins, so 5 new stalls open on the exact same corner next month, slashing prices and profits ('Zero Moat'). (B) A regulated Express Highway Toll Bridge or iconic household brand like Fevicol / Asian Paints dealer-tinting network acts like a Toll Booth—competitors cannot easily replicate 70,000+ dealer relationships, allowing steady price hikes during inflation!",
      example: "5 Indian Moats: Scale Cost Leadership (DMart), Network Effects (CDSL/NSE/Naukri), Switching Costs (TCS/Tally), Deep Brand Distribution (ITC/Asian Paints), Patents/Licences (Defense/Railways/Ports).",
      watchout: "When market share falls for 4 consecutive quarters despite heavy ad discounts, the moat is eroding—don't mistake historical brand glory for present strength.",
      practice: { label: "Inspect Top Ranked Buy Signals", view: "signals" }
    },
    {
      id: "adv-3", level: "advanced", focus: "REDFLAG", tag: "Institutional & Pledge Flows",
      title: "3.3 FII / DII Accumulation & Promoter Pledge / Unpledge Dynamics",
      concept: "Quarterly institutional shareholding trends (3M/6M Δ) highlight where Mutual Funds & Foreign Funds allocate multi-year research, while Promoter Pledging vs Unpledging exposes hidden promoter liquidity stress.",
      formula: "Unpledged Promoter Stake = Promoter % × (1 − Pledged % / 100) | Total Institutional Flow = FII 3M Δ + DII 3M Δ",
      realLife: "Suppose a builder puts his personal gold & home deeds as bank collateral to fund outside land speculation ('Pledge'). If property dips temporarily, the lender panics and auctions his mortgaged shares on NSE/BSE at any price—crashing the share price even if the core company runs fine! Conversely, when promoters repay debt and release shares back ('Unpledge', tracked in 🔓 Unpledge) while Mutual Funds steadily buy (+2% DII Δ), institutional re-rating often follows.",
      example: "Combine 🏦 FII / DII (positive FII+DII 3M change) with 🔓 Unpledge (0% pledged, High Promoter Skin) for high-conviction governance filters.",
      watchout: "Avoid high pledging (> 25% of promoter holding) during volatile mid/small-cap corrections—forced lender invocation hits lower circuits rapidly.",
      practice: { label: "Open FII / DII Accumulation Tab", view: "fii" }
    },
    {
      id: "adv-4", level: "advanced", focus: "INDIA", tag: "Corporate Actions",
      title: "3.4 Splits, Bonus, Buybacks & Value-Unlocking Demergers",
      concept: "Major corporate events reshape equity value in different ways: Splits/Bonus increase liquidity neutrally; Tender Buybacks concentrate ownership accretively; Spin-off Demergers eliminate conglomerate discounts.",
      formula: "Demerger Value Unlock = Separate Valuation of Division A + Division B > Bundled Conglomerate Price",
      realLife: "Imagine owning a Hotel whose ground floor houses a fast-growing Specialty Bakery earning 35% margins, yet buyers value the whole building like a slow 8% hotel ('Conglomerate Discount'). Splitting the Bakery into its own independent listed company ('Demerger', like ITC Hotels / Jio Financial) gives you shares in BOTH companies so investors re-price the high-growth wing fairly!",
      example: "Check 📅 Events daily for Face Value Splits, 1:1 Bonus announcements, Tender Buybacks by cash-rich IT/PSU firms, and Q1–Q4 Result dates.",
      watchout: "Dilutive Preferential Warrants to unknown entities at cheap prices OR endless Debt-funded Acquisitions rarely benefit minority shareholders.",
      practice: { label: "Track Live Corporate Events Tab", view: "events" }
    },
    {
      id: "adv-5", level: "advanced", focus: "REDFLAG", tag: "Forensic Governance",
      title: "3.5 Forensic Red Flags: Related Party Transactions & Contingent Risk",
      concept: "Before trusting multi-year ratios, read the Footnotes on Related Party Transactions (RPTs), Contingent Liabilities (unrecognized legal/tax claims), Loans Given to Promoter Entities, and Key Managerial Personnel (KMP) churn.",
      formula: "Red Flag Ratio: (Related Party Loans + Unrelated Advances) / Net Worth — Keep near 0%!",
      realLife: "Suppose your profitable manufacturing company pays ₹25 Cr every year as 'brand royalty / office rent' to a private LLP owned 100% by the promoter's family, OR gives an interest-free ₹100 Cr loan to a struggling promoter real-estate venture while the listed company itself pays 11% bank interest! That is textbook minority shareholder tunneling.",
      example: "Check SEBI LODR filings in 📅 Events for sudden Independent Director/CFO resignations citing 'personal reasons' right before quarterly results.",
      watchout: "Contingent Liabilities (disputed tax/guarantees) exceeding 30%–40% of Net Worth can wipe out years of book equity if legal rulings go adverse.",
      practice: { label: "Review Live Disclosure Filings", view: "events" }
    },
    {
      id: "adv-6", level: "advanced", focus: "CHECKLIST", tag: "Turnarounds & Capex Cycles",
      title: "3.6 Spotting Authentic Fundamental Turnarounds (CWIP + De-Leveraging)",
      concept: "Turnarounds pay massive returns ONLY when operational cash improves structurally—never bet on hope alone. Look for Capital Work-in-Progress (CWIP) commissioning into new revenue alongside rapid Debt paydown.",
      formula: "De-Leveraging Signal: CWIP ↓ + Gross Block ↑ + Interest Expense ↓ + OPM Expansion (2–3 Consecutive Quarters).",
      realLife: "A hotel chain borrows ₹400 Cr to build 3 new resorts for 3 years. During construction, profits look terrible because Debt Interest hurts P&L while new rooms earn ₹0! The moment construction finishes (CWIP becomes operating rooms), occupancy ramps up, Depreciation slows growth, Operating Cash Flow pays down ₹100 Cr debt yearly, and PAT explodes—catching this shift on Q2/Q3 inflection unlocks major re-rating!",
      example: "Monitor quarterly Gross Block / CWIP disclosures and 3-quarter rising OPM + falling D/E before jumping into a 'recovery story'.",
      watchout: "9 out of 10 'cheap turnaround tips' never turn around—wait for hard proof of 2 consecutive quarters of margin expansion & falling debt!",
      practice: { label: "Screen Momentum & Quality Signals", view: "signals" }
    },

    // LEVEL 4: PRO
    {
      id: "pro-1", level: "pro", focus: "CHECKLIST", tag: "Intrinsic Valuation",
      title: "4.1 Discounted Cash Flow (DCF) & Reverse DCF Walkthrough",
      concept: "Intrinsic value equals the present value of all future Free Cash Flows a business can generate over its lifetime, discounted for risk and time.",
      formula: "EV = Σ [FCFF_t / (1 + WACC)^t] + Terminal Value / (1 + WACC)^n | Terminal Value = FCFF_n×(1+g) / (WACC − g)",
      example: "In India: WACC typically ranges 11%–13.5%, Terminal Growth 'g' capped at 4%–5% (below nominal GDP). Always demand a 25%–30% Margin of Safety below fair value.",
      watchout: "Instead of forcing exact 10Y forecasts, try 'Reverse DCF': solve what growth rate the current market price already bakes in—if >25% CAGR for 10 years, margin of safety is razor-thin!",
      practice: { label: "Open Signals Valuation Pillars", view: "signals" }
    },
    {
      id: "pro-2", level: "pro", focus: "CHECKLIST", tag: "Sector Playbooks",
      title: "4.2 Sector Frameworks: Banks/NBFCs vs Manufacturing vs IT/Pharma",
      concept: "No single ratio fits every sector. Professional analysts switch metric toolkits immediately depending on whether the business sells money, hours, software, or factory capacity.",
      formula: "Banks/NBFC: Price/Book + RoA (≥1.5%) + ROE (≥15%) + GNPA/NNPA + NIM | Manufacturing: EV/EBITDA + ROCE + Asset Turnover + Working Capital Days",
      example: "IT/Healthcare: Check FCF/PAT ≥ 80%, Dollar revenue growth, R&D spend, and USFDA/client concentration. Infra/Defence/Capex: Track Order Book-to-TTM Revenue (≥2.5x) & Execution pace.",
      watchout: "Never screen Banks using Debt-to-Equity or Free Cash Flow—deposits are a bank's funding engine, so P/B + RoA + Asset Quality dominate.",
      practice: { label: "Compare Sector Valuations", view: "screener", preset: "all" }
    },
    {
      id: "pro-3", level: "pro", focus: "FORMULA", tag: "Systematic Scoring",
      title: "4.3 Mastering This Dashboard's 5-Pillar Fundamental Engine",
      concept: "Our Buy/Sell Signal Engine systematically combines 5 orthogonal fundamental dimensions out of 100 points so no single flashy metric distorts investment conviction.",
      formula: "Total Score (100) = Efficiency (25%) + Growth (20%) + Margins & FCF (20%) + Balance & Pledge Safety (20%) + Valuation (15%)",
      example: "Switch Signal Styles in 🎯 Signals: Balanced (all-rounder), Quality (heavy Efficiency + Safety), Growth (Rev & PAT focus), and Value (heavy Valuation + FCF focus).",
      watchout: "A 'STRONG BUY' score (>=75) is a shortlist starting point—always open the Deep Dive drawer to read quarterly P&L trends and latest Corporate Events before acting.",
      practice: { label: "Inspect Top 5-Pillar Signals", view: "signals" }
    },
    {
      id: "pro-4", level: "pro", focus: "CHECKLIST", tag: "Portfolio Discipline",
      title: "4.4 Pre-Buy Green Flag Gate & Thesis-Break Sell Checklist",
      concept: "Consistent compounding comes equally from avoiding permanent capital loss before buying and knowing objectively when an investment thesis has broken after buying.",
      formula: "Position Sizing: Core High-Conviction 5%–8% max/stock | Diversify across 12–20 uncorrelated quality businesses",
      example: "Pre-Buy 7-Point Gate: (1) ROCE≥18%, (2) D/E≤0.5, (3) Positive 5Y CFO/FCF, (4) Zero/Low Pledge (<10%), (5) Rev/PAT growth ≥12%, (6) Clean governance, (7) Reasonable PEG/P/E.",
      watchout: "Trigger SELL Review if: ROCE structural collapse (<10%), Promoter pledge spike, persistent CFO-to-PAT divergence, regulatory fraud, or extreme bubble valuation (P/E > 2.5x historical median with slowing growth).",
      practice: { label: "Set Price & Fundamental Alerts", view: "alerts" }
    }
  ];

  function loadLearnProgress() {
    try {
      const raw = localStorage.getItem("ims_learn_done_v1");
      if (raw) {
        const arr = JSON.parse(raw);
        if (Array.isArray(arr)) state.learnDone = arr;
      }
    } catch { state.learnDone = []; }
  }

  function saveLearnProgress() {
    try {
      localStorage.setItem("ims_learn_done_v1", JSON.stringify(state.learnDone));
    } catch { }
  }

  function switchLearnLevel(level) {
    state.learnLevel = level || "history";
    ["history", "glossary", "beginner", "intermediate", "advanced", "pro"].forEach((lvl) => {
      if ($(`learn-subtab-${lvl}`)) $(`learn-subtab-${lvl}`).classList.toggle("active", lvl === state.learnLevel);
      if ($(`learn-side-${lvl}`)) {
        $(`learn-side-${lvl}`).classList.toggle("btn-primary", lvl === state.learnLevel);
        $(`learn-side-${lvl}`).classList.toggle("btn-secondary", lvl !== state.learnLevel);
      }
    });
    renderLearnView();
  }

  function renderLearnView() {
    const grid = $("learn-modules-grid");
    if (!grid) return;
    const lvl = state.learnLevel || "history";
    const meta = LEARN_TRACK_META[lvl] || LEARN_TRACK_META.history;
    const q = ($("learn-search") ? $("learn-search").value : "").trim().toLowerCase();
    const focus = $("learn-focus") ? $("learn-focus").value : "ALL";
    const hideDone = $("learn-hide-done") ? $("learn-hide-done").checked : false;
    const doneSet = new Set(state.learnDone || []);

    // Update badge counts per sub-tab matching current search/focus filters
    ["history", "glossary", "beginner", "intermediate", "advanced", "pro"].forEach((lv) => {
      const cnt = LEARN_CURRICULUM.filter((m) => {
        if (m.level !== lv) return false;
        if (focus !== "ALL" && m.focus !== focus) return false;
        if (hideDone && doneSet.has(m.id)) return false;
        if (q && !`${m.title} ${m.tag} ${m.concept} ${m.formula} ${m.realLife || ""} ${m.example} ${m.watchout}`.toLowerCase().includes(q)) return false;
        return true;
      }).length;
      if ($(`learn-cnt-${lv}`)) $(`learn-cnt-${lv}`).textContent = String(cnt);
    });

    const items = LEARN_CURRICULUM.filter((m) => {
      // If user typed a search query, search across ALL levels or within active level?
      // Searching within active level keeps sub-tab separation strict while badge counts show hits across levels!
      if (m.level !== lvl) return false;
      if (focus !== "ALL" && m.focus !== focus) return false;
      if (hideDone && doneSet.has(m.id)) return false;
      if (q && !`${m.title} ${m.tag} ${m.concept} ${m.formula} ${m.realLife || ""} ${m.example} ${m.watchout}`.toLowerCase().includes(q)) return false;
      return true;
    });

    const doneCount = doneSet.size;
    const totalMods = LEARN_CURRICULUM.length;
    const pct = Math.round((doneCount / totalMods) * 100);
    if ($("learn-kpi-level")) $("learn-kpi-level").textContent = meta.label;
    if ($("learn-kpi-sub")) $("learn-kpi-sub").textContent = meta.short;
    if ($("learn-kpi-shown")) $("learn-kpi-shown").textContent = String(items.length);
    if ($("learn-kpi-filter-note")) $("learn-kpi-filter-note").textContent = `Out of ${totalMods} complete modules`;
    if ($("learn-kpi-progress")) $("learn-kpi-progress").textContent = `${doneCount} / ${totalMods}`;
    if ($("learn-kpi-pct")) $("learn-kpi-pct").textContent = `${pct}% curriculum completed`;
    if ($("learn-kpi-lab") && state.all.length) $("learn-kpi-lab").textContent = fmtInt(state.all.length);
    if ($("learn-track-badge")) $("learn-track-badge").textContent = `${meta.label} · ${doneCount}/${totalMods} Studied`;
    if ($("learn-banner-title")) $("learn-banner-title").textContent = meta.bannerTitle;
    if ($("learn-banner-desc")) $("learn-banner-desc").textContent = meta.bannerDesc;
    if ($("learn-next-track-btn")) $("learn-next-track-btn").textContent = meta.nextLabel;

    if (!items.length) {
      grid.innerHTML = '<div class="panel muted">No study modules match your current filter in this level. Check the badge counts on other sub-tabs or click Reset.</div>';
      return;
    }

    grid.innerHTML = items.map((m) => {
      const isDone = doneSet.has(m.id);
      return `
        <article class="learn-card ${isDone ? "studied" : ""}">
          <div class="learn-card-head">
            <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <span class="badge badge-dual">${escapeHtml(meta.label)}</span>
              <span class="badge badge-nse">${escapeHtml(m.tag)}</span>
            </div>
            ${isDone ? '<span class="sig-pill sig-pill-strong-buy">✓ Studied</span>' : '<span class="muted" style="font-size:11px;">Module</span>'}
          </div>
          <h4 class="learn-title">${escapeHtml(m.title)}</h4>
          <p class="learn-concept">${escapeHtml(m.concept)}</p>
          <div class="learn-box learn-good"><strong>📐 Formula / Rule:</strong> ${escapeHtml(m.formula)}</div>
          ${m.realLife ? `<div class="learn-box learn-life"><strong>🏡 Real-Life Practical Example:</strong> ${escapeHtml(m.realLife)}</div>` : ""}
          <div class="learn-box"><strong>🇮🇳 India Benchmark &amp; Example:</strong> ${escapeHtml(m.example)}</div>
          <div class="learn-box learn-warn"><strong>⚠️ Red Flag / Watchout:</strong> ${escapeHtml(m.watchout)}</div>
          <div class="learn-card-foot">
            <button type="button" class="btn ${isDone ? "btn-secondary" : "btn-primary"} btn-sm" data-learn-toggle="${escapeHtml(m.id)}">
              ${isDone ? "✓ Completed (Undo)" : "✓ Mark as Studied"}
            </button>
            <button type="button" class="btn btn-secondary btn-sm" data-learn-practice="${escapeHtml(m.id)}">
              🔍 ${escapeHtml(m.practice.label)} →
            </button>
          </div>
        </article>`;
    }).join("");

    grid.querySelectorAll("button[data-learn-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.getAttribute("data-learn-toggle");
        const set = new Set(state.learnDone || []);
        if (set.has(id)) set.delete(id);
        else set.add(id);
        state.learnDone = Array.from(set);
        saveLearnProgress();
        renderLearnView();
      });
    });

    grid.querySelectorAll("button[data-learn-practice]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mod = LEARN_CURRICULUM.find((x) => x.id === btn.getAttribute("data-learn-practice"));
        if (!mod || !mod.practice) return;
        switchView(mod.practice.view);
        if (mod.practice.view === "screener" && mod.practice.preset) {
          applyPreset(mod.practice.preset);
        }
      });
    });
  }

  // =========================================================================
  // ALL-INDICATOR COMPARATIVE STOCK PREDICTION ENGINE (WHY BUY / WHY SELL)
  // =========================================================================
  const numOrNull = (id) => readNumericInput(id);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  function matchExchangeFilter(c, ex) {
    if (!ex || ex === "ALL") return true;
    if (ex === "NSE_ANY") return Boolean(c.nseSymbol);
    if (ex === "BSE_ANY") return Boolean(c.bseCode || c.bseSymbol);
    if (ex === "DUAL") return c.exchange === "NSE & BSE";
    return c.exchange === ex;
  }
  function matchMcapFilter(c, tier) {
    if (!tier || tier === "ALL") return true;
    const mc = c.marketCapCr;
    if (mc == null) return false;
    if (tier === "GT500") return mc >= 500;
    if (tier === "LARGE") return mc > 20000;
    if (tier === "MID") return mc >= 5000 && mc <= 20000;
    if (tier === "SMALL") return mc >= 500 && mc < 5000;
    return true;
  }

  function calcMedian(arr) {
    if (!arr || !arr.length) return null;
    const s = [...arr].sort((a, b) => a - b);
    const mid = Math.floor(s.length / 2);
    return s.length % 2 !== 0 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
  }

  const PRED_METRIC_KEYS = [
    "roce", "roe", "revenueGrowth1Y", "netProfitGrowth1Y", "opmEbitdaPct",
    "freeCashFlowCr", "peRatio", "pbRatio", "debtToEquity",
    "promoterHoldingPct", "promoterPledgedOfHoldingPct", "unpledgedPromoterPct",
    "fiiHoldingPct", "diiHoldingPct", "instChange3MPct", "eps", "signalScore"
  ];

  function computeSectorMedians() {
    const bySec = {};
    const allBuckets = {};
    PRED_METRIC_KEYS.forEach((k) => { allBuckets[k] = []; });

    for (const c of state.all) {
      const sec = c.sector || "Other";
      if (!bySec[sec]) {
        bySec[sec] = {};
        PRED_METRIC_KEYS.forEach((k) => { bySec[sec][k] = []; });
      }
      for (const k of PRED_METRIC_KEYS) {
        const v = c[k];
        if (v == null || !isFinite(v)) continue;
        if ((k === "peRatio" || k === "pbRatio") && v <= 0) continue;
        bySec[sec][k].push(v);
        allBuckets[k].push(v);
      }
    }

    const secMed = {};
    Object.keys(bySec).forEach((sec) => {
      secMed[sec] = {};
      PRED_METRIC_KEYS.forEach((k) => {
        secMed[sec][k] = bySec[sec][k].length >= 3 ? calcMedian(bySec[sec][k]) : calcMedian(allBuckets[k]);
      });
    });
    const mktMed = {};
    PRED_METRIC_KEYS.forEach((k) => { mktMed[k] = calcMedian(allBuckets[k]); });
    state.sectorMedians = secMed;
    state.marketMedians = mktMed;
  }

  function buildCompanyComparison(c) {
    const secMed = state.sectorMedians[c.sector || "Other"] || state.marketMedians || {};
    const isFin = /financ|bank|insurance|nbfc/i.test(c.sector || "");
    const checks = [];

    const addCheck = (key, label, val, med, fmtVal, benchText, higherBetter, targetOk, targetBad, buyNote, sellNote, sectorBeatCompare = true) => {
      if (val == null || !isFinite(val)) {
        checks.push({ key, label, val: null, med, valTxt: "—", medTxt: med != null ? fmtVal(med) : "—", benchText, status: "NA", beatsSector: false, note: "Metric not reported for this company." });
        return;
      }
      let beats = false;
      if (sectorBeatCompare && med != null && isFinite(med)) {
        beats = higherBetter ? val > med : val < med;
      }
      let status = "WARN";
      if (higherBetter) {
        if (val >= targetOk || (sectorBeatCompare && med != null && val >= med && val > 0)) status = "PASS";
        if (targetBad != null && val <= targetBad) status = "FAIL";
        else if (status !== "PASS" && sectorBeatCompare && med != null && val < med * 0.75) status = "FAIL";
      } else {
        if (val <= targetOk && (med == null || !sectorBeatCompare || val <= med * 1.15)) status = "PASS";
        if (targetBad != null && val >= targetBad) status = "FAIL";
        else if (status !== "PASS" && sectorBeatCompare && med != null && val > med * 1.55) status = "FAIL";
      }
      const note = status === "PASS" ? buyNote(val, med) : (status === "FAIL" ? sellNote(val, med) : `Near sector median (${med != null ? fmtVal(med) : "N/A"}) — monitor trend.`);
      checks.push({
        key, label, val, med,
        valTxt: fmtVal(val),
        medTxt: med != null ? fmtVal(med) : "—",
        benchText,
        status,
        beatsSector: beats,
        note
      });
    };

    const pct1 = (v) => `${v >= 0 ? "+" : ""}${fmtNum(v, 1)}%`;
    const pctPlain = (v) => `${fmtNum(v, 1)}%`;
    const x1 = (v) => `${fmtNum(v, 1)}x`;
    const num2 = (v) => fmtNum(v, 2);
    const inr2 = (v) => `₹${fmtNum(v, 2)}`;

    addCheck("roce", "ROCE % (Capital Efficiency)", c.roce, secMed.roce, pctPlain, "≥ 18% & > Sec Med", true, 18, 8,
      (v, m) => `High capital efficiency (${pctPlain(v)}) outperforms sector median (${m != null ? pctPlain(m) : "—"}).`,
      (v, m) => `Weak return on capital (${pctPlain(v)}) trails sector median (${m != null ? pctPlain(m) : "—"}) — value destruction risk.`
    );
    addCheck("roe", "ROE % (Shareholder Return)", c.roe, secMed.roe, pctPlain, "≥ 15% & > Sec Med", true, 15, 6,
      (v, m) => `Strong equity compounding at ${pctPlain(v)} vs sector median ${m != null ? pctPlain(m) : "—"}.`,
      (v, m) => `Sub-par ROE (${pctPlain(v)}) lags sector benchmark (${m != null ? pctPlain(m) : "—"}) and FD yields.`
    );
    addCheck("revenueGrowth1Y", "Revenue Growth 1Y", c.revenueGrowth1Y, secMed.revenueGrowth1Y, pct1, "≥ 12% & > Sec Med", true, 12, -2,
      (v, m) => `Healthy top-line expansion (${pct1(v)}) beating peers (${m != null ? pct1(m) : "—"}).`,
      (v, m) => `Shrinking/stagnant sales (${pct1(v)}) vs sector (${m != null ? pct1(m) : "—"}) signals demand pressure.`
    );
    addCheck("netProfitGrowth1Y", "Net Profit (PAT) Growth 1Y", c.netProfitGrowth1Y, secMed.netProfitGrowth1Y, pct1, "≥ 15% & > Sec Med", true, 15, -5,
      (v, m) => `Strong bottom-line momentum (${pct1(v)}) ahead of peers (${m != null ? pct1(m) : "—"}).`,
      (v, m) => `Profit contraction (${pct1(v)}) weakens earnings visibility vs sector (${m != null ? pct1(m) : "—"}).`
    );
    addCheck("opmEbitdaPct", "OPM / EBITDA Margin %", c.opmEbitdaPct, secMed.opmEbitdaPct, pctPlain, "≥ 15% & > Sec Med", true, 15, 4,
      (v, m) => `Superior pricing power (${pctPlain(v)}) beats sector margin (${m != null ? pctPlain(m) : "—"}).`,
      (v, m) => `Thin/negative operating margin (${pctPlain(v)}) leaves little buffer against cost inflation.`
    );
    addCheck("freeCashFlowCr", "Free Cash Flow (FCF Cr)", c.freeCashFlowCr, secMed.freeCashFlowCr, fmtCr, "> ₹0 & > Sec Med", true, 50, -50,
      (v, m) => `Generates real cash surplus (${fmtCr(v)}) vs sector median ${m != null ? fmtCr(m) : "—"}.`,
      (v) => `Negative FCF (${fmtCr(v)}) means business burns cash beyond operating inflows.`
    );

    // P/E check (special guard for negative/unprofitable EPS)
    if (c.eps != null && c.eps <= 0) {
      checks.push({
        key: "peRatio", label: "P/E Valuation Ratio", val: c.peRatio, med: secMed.peRatio,
        valTxt: c.peRatio != null ? x1(c.peRatio) : "Loss", medTxt: secMed.peRatio != null ? x1(secMed.peRatio) : "—",
        benchText: "Positive & ≤ Sec Med", status: "FAIL", beatsSector: false,
        note: `Loss-making TTM EPS (${inr2(c.eps)}) prevents valuation support — speculative risk.`
      });
    } else {
      addCheck("peRatio", "P/E Valuation Ratio", c.peRatio, secMed.peRatio, x1, "≤ 28x & ≤ Sec Med", false, 28, 60,
        (v, m) => `Reasonable valuation (${x1(v)}) vs sector median (${m != null ? x1(m) : "—"}) offers margin of safety.`,
        (v, m) => `Expensive P/E (${x1(v)}) trades steeply above sector median (${m != null ? x1(m) : "—"}) — de-rating risk.`
      );
    }

    addCheck("pbRatio", "P/B Valuation Ratio", c.pbRatio, secMed.pbRatio, x1, "≤ 4.5x & ≤ Sec Med", false, 4.5, 11,
      (v, m) => `Reasonable Price-to-Book (${x1(v)}) relative to peers (${m != null ? x1(m) : "—"}).`,
      (v, m) => `Stretched Book multiple (${x1(v)}) compared with sector (${m != null ? x1(m) : "—"}).`
    );

    if (isFin) {
      checks.push({
        key: "debtToEquity", label: "Debt-to-Equity (D/E)", val: c.debtToEquity, med: secMed.debtToEquity,
        valTxt: c.debtToEquity != null ? num2(c.debtToEquity) : "—", medTxt: secMed.debtToEquity != null ? num2(secMed.debtToEquity) : "—",
        benchText: "Bank/NBFC (Leverage Exempt)", status: "PASS", beatsSector: false,
        note: "Financials use deposits/borrowings as raw material; evaluate ROE & P/B instead."
      });
    } else {
      addCheck("debtToEquity", "Debt-to-Equity (D/E)", c.debtToEquity, secMed.debtToEquity, num2, "≤ 0.50 (Low Debt)", false, 0.5, 1.35,
        (v) => `Conservative balance sheet (D/E ${num2(v)}) protects downside in high-rate cycles.`,
        (v) => `Elevated debt burden (D/E ${num2(v)}) strains interest coverage and equity upside.`
      );
    }

    addCheck("eps", "EPS (TTM ₹)", c.eps, secMed.eps, inr2, "> ₹0 & > Sec Med", true, 5, 0,
      (v) => `Positive earning power per share (${inr2(v)}) backs intrinsic value.`,
      (v) => `Negative/zero EPS (${inr2(v)}) undermines equity value.`
    );
    addCheck("promoterHoldingPct", "Promoter Skin (%)", c.promoterHoldingPct, secMed.promoterHoldingPct, pctPlain, "≥ 45% Aligned", true, 45, 20,
      (v) => `High promoter ownership (${pctPlain(v)}) aligns insiders with minority investors.`,
      (v) => `Low promoter holding (${pctPlain(v)}) limits insider alignment.`
    );
    addCheck("promoterPledgedOfHoldingPct", "Promoter Pledged %", c.promoterPledgedOfHoldingPct, secMed.promoterPledgedOfHoldingPct, pctPlain, "≤ 5% Clean (0% Ideal)", false, 5, 25,
      (v) => `Minimal/zero promoter pledge (${pctPlain(v)}) eliminates forced margin-call risk.`,
      (v) => `Heavy promoter pledging (${pctPlain(v)}) exposes shareholders to forced lender liquidation.`,
      false
    );
    addCheck("unpledgedPromoterPct", "Unpledged Equity (%)", c.unpledgedPromoterPct, secMed.unpledgedPromoterPct, pctPlain, "≥ 40% Clean Skin", true, 40, 15,
      (v) => `Strong unencumbered promoter stake (${pctPlain(v)} of company equity).`,
      (v) => `Low clean unpledged promoter equity (${pctPlain(v)}).`
    );
    addCheck("instChange3MPct", "FII + DII 3M Flow Δ", c.instChange3MPct, secMed.instChange3MPct, pct1, "> 0% Accumulation", true, 0.15, -1.5,
      (v) => `Institutional smart money accumulating (${pct1(v)} in 3M; FII ${fmtNum(c.fiiHoldingPct, 1)}% + DII ${fmtNum(c.diiHoldingPct, 1)}%).`,
      (v) => `Institutional distribution (${pct1(v)} 3M reduction by FII+DII) signals waning conviction.`
    );
    addCheck("signalScore", "5-Pillar Fundamental Score", c.signalScore, secMed.signalScore, (v) => `${Math.round(v)}/100`, "≥ 65 Strong | < 42 Weak", true, 65, 40,
      (v, m) => `High multi-pillar score (${Math.round(v)}/100) outperforms sector median (${m != null ? Math.round(m) : "—"}).`,
      (v, m) => `Weak composite pillar score (${Math.round(v)}/100) reflects multi-factor fundamental lag.`
    );

    const validChecks = checks.filter((x) => x.status !== "NA");
    const passCount = validChecks.filter((x) => x.status === "PASS").length;
    const warnCount = validChecks.filter((x) => x.status === "WARN").length;
    const failCount = validChecks.filter((x) => x.status === "FAIL").length;
    const secEval = validChecks.filter((x) => x.med != null && x.key !== "promoterPledgedOfHoldingPct");
    const secBeats = secEval.filter((x) => x.beatsSector).length;
    const sectorBeatPct = secEval.length ? Math.round((secBeats / secEval.length) * 100) : 0;

    // Composite All-Indicator Prediction Score (0-100)
    const sigNorm = c.signalScore != null ? c.signalScore : 50;
    const passNorm = validChecks.length ? (passCount / validChecks.length) * 100 : 50;
    const failPenalty = failCount * 3.5;
    let flowBonus = 0;
    if (c.instChange3MPct != null) flowBonus += clamp(c.instChange3MPct * 2.5, -6, 6);
    if (c.promoterPledgedOfHoldingPct != null && c.promoterPledgedOfHoldingPct >= 25) flowBonus -= 7;
    if (c.promoterPledgedOfHoldingPct != null && c.promoterPledgedOfHoldingPct === 0 && (c.unpledgedPromoterPct || 0) >= 40) flowBonus += 3;

    const rawScore = 0.50 * sigNorm + 0.30 * passNorm + 0.20 * sectorBeatPct + flowBonus - failPenalty;
    const predScore = Math.round(clamp(rawScore, 0, 100));

    let predAction = "INSUFFICIENT DATA";
    if (validChecks.length >= 6) {
      if (predScore >= 73 && failCount <= 2) predAction = "STRONG BUY";
      else if (predScore >= 59 && failCount <= 4) predAction = "BUY";
      else if (predScore >= 44) predAction = "HOLD";
      else if (predScore >= 31) predAction = "SELL";
      else predAction = "STRONG SELL";
    }

    const buyReasons = validChecks.filter((x) => x.status === "PASS").map((x) => x.note);
    const sellReasons = validChecks.filter((x) => x.status === "FAIL").map((x) => x.note);
    if (!sellReasons.length && warnCount > 0) {
      sellReasons.push(...validChecks.filter((x) => x.status === "WARN").slice(0, 2).map((x) => `${x.label}: ${x.note}`));
    }
    if (!buyReasons.length) {
      buyReasons.push("Limited fundamental strengths detected relative to sector median and target benchmarks.");
    }
    if (!sellReasons.length) {
      sellReasons.push("No major fundamental or governance red flags flagged across tracked indicators.");
    }

    const summaryText = (predAction === "STRONG BUY" || predAction === "BUY")
      ? `BUY Edge (${secBeats}/${secEval.length} beat sec): ${buyReasons.slice(0, 2).join(" ")}`
      : ((predAction === "SELL" || predAction === "STRONG SELL")
        ? `SELL Risk (${failCount} fails): ${sellReasons.slice(0, 2).join(" ")}`
        : `Balanced (${passCount} pass / ${failCount} fail): Watch triggers vs sector.`);

    return {
      ...c,
      predScore,
      predAction,
      passCount,
      warnCount,
      failCount,
      secBeats,
      secTotal: secEval.length,
      sectorBeatPct,
      checks,
      buyReasons,
      sellReasons,
      summaryText,
      sectorRank: 0,
      sectorCount: 0
    };
  }

  function computeAllPredictions() {
    computeSectorMedians();
    const list = state.all.map(buildCompanyComparison);
    // Assign intra-sector rank by predScore
    const bySec = {};
    list.forEach((x) => {
      const s = x.sector || "Other";
      if (!bySec[s]) bySec[s] = [];
      bySec[s].push(x);
    });
    Object.values(bySec).forEach((arr) => {
      arr.sort((a, b) => b.predScore - a.predScore);
      arr.forEach((item, idx) => {
        item.sectorRank = idx + 1;
        item.sectorCount = arr.length;
      });
    });
    state.predictAll = list;
    applyPredictFilters();
  }

  function applyPredictFilters() {
    if (!state.predictAll.length) return;
    const q = ($("pred-search") ? $("pred-search").value : "").trim().toLowerCase();
    const act = $("pred-action") ? $("pred-action").value : "ALL";
    const ex = $("pred-exchange") ? $("pred-exchange").value : "ALL";
    const sec = $("pred-sector") ? $("pred-sector").value : "ALL";
    const mcap = $("pred-mcap") ? $("pred-mcap").value : "GT500";
    const minBeats = numOrNull("pred-min-beats");
    const maxPledge = numOrNull("pred-max-pledge");
    const minInst = numOrNull("pred-min-inst");
    const minRoce = numOrNull("pred-min-roce");
    const pMin = numOrNull("pred-price-min");
    const pMax = numOrNull("pred-price-max");

    state.predictFiltered = state.predictAll.filter((c) => {
      if (act === "BUY_ALL" && c.predAction !== "STRONG BUY" && c.predAction !== "BUY") return false;
      else if (act === "SELL_ALL" && c.predAction !== "STRONG SELL" && c.predAction !== "SELL") return false;
      else if (act !== "ALL" && act !== "BUY_ALL" && act !== "SELL_ALL" && c.predAction !== act) return false;
      if (!matchExchangeFilter(c, ex)) return false;
      if (sec !== "ALL" && c.sector !== sec) return false;
      if (!matchMcapFilter(c, mcap)) return false;
      if (minBeats != null && c.secBeats < minBeats) return false;
      if (maxPledge != null && (c.promoterPledgedOfHoldingPct == null || c.promoterPledgedOfHoldingPct > maxPledge)) return false;
      if (minInst != null && (c.instChange3MPct == null || c.instChange3MPct < minInst)) return false;
      if (minRoce != null && (c.roce == null || c.roce < minRoce)) return false;
      if (pMin != null && (c.price == null || c.price < pMin)) return false;
      if (pMax != null && (c.price == null || c.price > pMax)) return false;
      if (q) {
        const hay = `${c.primarySymbol} ${c.nseSymbol} ${c.bseSymbol} ${c.name} ${c.sector} ${c.predAction}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const buyCnt = state.predictFiltered.filter((x) => x.predAction === "STRONG BUY" || x.predAction === "BUY").length;
    const holdCnt = state.predictFiltered.filter((x) => x.predAction === "HOLD").length;
    const sellCnt = state.predictFiltered.filter((x) => x.predAction === "SELL" || x.predAction === "STRONG SELL").length;
    const beatList = state.predictFiltered.filter((x) => x.secTotal > 0);
    const avgBeat = beatList.length ? Math.round(beatList.reduce((a, b) => a + b.sectorBeatPct, 0) / beatList.length) : 0;

    if ($("pred-kpi-total")) $("pred-kpi-total").textContent = fmtInt(state.predictFiltered.length);
    if ($("pred-kpi-buy")) $("pred-kpi-buy").textContent = fmtInt(buyCnt);
    if ($("pred-kpi-hold")) $("pred-kpi-hold").textContent = fmtInt(holdCnt);
    if ($("pred-kpi-sell")) $("pred-kpi-sell").textContent = fmtInt(sellCnt);
    if ($("pred-kpi-beat")) $("pred-kpi-beat").textContent = `${avgBeat}%`;

    sortPredictions();
    if (!state.predSelectedId || !state.predictFiltered.some((x) => x.id === state.predSelectedId)) {
      const def = state.predictFiltered.find((x) => x.predAction === "STRONG BUY" || x.predAction === "BUY") || state.predictFiltered[0];
      state.predSelectedId = def ? def.id : null;
    }
    state.predPage = 1;
    renderPredictSpotlights();
    renderPredictComparison();
    renderPredictTable();
  }

  function sortPredictions() {
    const key = state.predSortKey;
    const dir = state.predSortDir === "asc" ? 1 : -1;
    state.predictFiltered.sort((a, b) => {
      const va = a[key];
      const vb = b[key];
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir;
      return String(va).localeCompare(String(vb)) * dir;
    });
  }

  function predBadgeClass(act) {
    if (act === "STRONG BUY") return "sig-pill-strong-buy";
    if (act === "BUY") return "sig-pill-buy";
    if (act === "HOLD") return "sig-pill-hold";
    if (act === "SELL") return "sig-pill-reduce";
    if (act === "STRONG SELL") return "sig-pill-strong-sell";
    return "sig-pill-na";
  }

  function renderPredictSpotlights() {
    const buyEl = $("pred-top-buys");
    const sellEl = $("pred-top-sells");
    if (!buyEl || !sellEl) return;

    const topBuys = [...state.predictFiltered]
      .filter((x) => x.predAction === "STRONG BUY" || x.predAction === "BUY")
      .sort((a, b) => b.predScore - a.predScore || b.sectorBeatPct - a.sectorBeatPct)
      .slice(0, 5);
    const topSells = [...state.predictFiltered]
      .filter((x) => x.predAction === "STRONG SELL" || x.predAction === "SELL")
      .sort((a, b) => a.predScore - b.predScore || b.failCount - a.failCount)
      .slice(0, 5);

    const mkCard = (c, isBuy) => `
      <div class="conv-item ${isBuy ? "conv-buy" : "conv-sell"}" data-pred-pick="${escapeHtml(c.id)}">
        <div>
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <strong>${escapeHtml(c.primarySymbol)}</strong>
            <span class="muted">${escapeHtml(c.name)}</span>
            <span class="badge badge-nse">#${c.sectorRank} ${escapeHtml(c.sector || "")}</span>
          </div>
          <div class="muted" style="margin-top:2px;">
            ${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"} · Beat ${c.secBeats}/${c.secTotal} sec · Pass ${c.passCount} / Fail ${c.failCount} · ${escapeHtml((isBuy ? c.buyReasons[0] : c.sellReasons[0]) || "")}
          </div>
        </div>
        <div style="text-align:right;white-space:nowrap;">
          <div class="sig-pill ${predBadgeClass(c.predAction)}">${escapeHtml(c.predAction)}</div>
          <div style="font-size:11px;font-weight:700;margin-top:3px;">${c.predScore}/100</div>
        </div>
      </div>`;

    buyEl.innerHTML = topBuys.length ? topBuys.map((c) => mkCard(c, true)).join("") : '<div class="muted">No Buy predictions match current filters.</div>';
    sellEl.innerHTML = topSells.length ? topSells.map((c) => mkCard(c, false)).join("") : '<div class="muted">No Sell alerts match current filters.</div>';

    [buyEl, sellEl].forEach((wrap) => {
      wrap.querySelectorAll("[data-pred-pick]").forEach((el) => {
        el.addEventListener("click", () => {
          state.predSelectedId = el.getAttribute("data-pred-pick");
          renderPredictComparison();
          $("pred-compare-panel")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        });
      });
    });
  }

  function renderPredictComparison() {
    if (!state.predictAll.length || !$("pred-matrix-body")) return;
    const stockA = state.predictAll.find((x) => x.id === state.predSelectedId)
      || state.predictFiltered[0]
      || state.predictAll[0];
    if (!stockA) return;
    state.predSelectedId = stockA.id;

    // Resolve optional Peer Stock B (user typed symbol or Auto: #1 leader in same sector, or #2 if A is #1)
    const peerQ = ($("pred-compare-b") ? $("pred-compare-b").value : "").trim().toUpperCase();
    let stockB = null;
    if (peerQ) {
      stockB = state.predictAll.find((x) => x.primarySymbol.toUpperCase() === peerQ || (x.nseSymbol && x.nseSymbol.toUpperCase() === peerQ) || (x.bseCode && String(x.bseCode) === peerQ))
        || state.predictAll.find((x) => x.name.toUpperCase().includes(peerQ));
    }
    if (!stockB || stockB.id === stockA.id) {
      const peers = state.predictAll.filter((x) => x.sector === stockA.sector && x.id !== stockA.id && (x.marketCapCr || 0) >= 500).sort((a, b) => b.predScore - a.predScore);
      stockB = peers[0] || state.predictAll.find((x) => x.id !== stockA.id);
    }

    $("pred-focus-title").textContent = `${stockA.primarySymbol} — ${stockA.name}`;
    $("pred-focus-badge").textContent = `${stockA.predAction} (${stockA.predScore}/100)`;
    $("pred-focus-badge").className = `sig-pill ${predBadgeClass(stockA.predAction)}`;
    $("pred-focus-rank").textContent = `#${stockA.sectorRank} of ${stockA.sectorCount} in ${stockA.sector || "Sector"} · Beats ${stockA.secBeats}/${stockA.secTotal} Sec Medians`;
    $("pred-focus-meta").textContent = `Price: ${stockA.price != null ? "₹" + fmtNum(stockA.price, 2) : "—"} (${stockA.changePct != null ? (stockA.changePct >= 0 ? "+" : "") + fmtNum(stockA.changePct, 2) + "%" : "—"}) · MCap: ${fmtCr(stockA.marketCapCr)} · Pass ${stockA.passCount} / Warn ${stockA.warnCount} / Fail ${stockA.failCount}`;

    $("pred-why-buy").innerHTML = stockA.buyReasons.slice(0, 5).map((r) => `<li>${escapeHtml(r)}</li>`).join("");
    $("pred-why-sell").innerHTML = stockA.sellReasons.slice(0, 5).map((r) => `<li>${escapeHtml(r)}</li>`).join("");

    $("pred-col-stocka").textContent = `${stockA.primarySymbol} (Stock A)`;
    $("pred-col-stockb").textContent = stockB ? `${stockB.primarySymbol} (${peerQ ? "Compare B" : "Sector Top Peer"})` : "Peer Stock B";

    const bMap = new Map();
    if (stockB) stockB.checks.forEach((chk) => bMap.set(chk.key, chk));

    const headerRows = [
      {
        label: "Live Price & 1D Move",
        aVal: stockA.price != null ? `₹${fmtNum(stockA.price, 2)} (${stockA.changePct != null ? (stockA.changePct >= 0 ? "+" : "") + fmtNum(stockA.changePct, 2) + "%" : "—"})` : "—",
        bVal: stockB && stockB.price != null ? `₹${fmtNum(stockB.price, 2)}` : "—",
        medTxt: "—", bench: "Liquidity & Trend", status: "WARN", statusLbl: "MARKET", note: "Current traded NSE/BSE price anchor for valuation multiples."
      },
      {
        label: "Market Cap Tier",
        aVal: fmtCr(stockA.marketCapCr),
        bVal: stockB ? fmtCr(stockB.marketCapCr) : "—",
        medTxt: "≥ ₹500 Cr", bench: "≥ ₹500 Cr Liquid",
        status: (stockA.marketCapCr || 0) >= 500 ? "PASS" : "WARN",
        statusLbl: (stockA.marketCapCr || 0) >= 20000 ? "LARGE CAP" : ((stockA.marketCapCr || 0) >= 5000 ? "MID CAP" : ((stockA.marketCapCr || 0) >= 500 ? "SMALL CAP" : "MICRO CAP")),
        note: (stockA.marketCapCr || 0) >= 500 ? "Institutional liquidity tier supports clean entry/exit." : "Small/Micro-cap size requires strict liquidity caution."
      }
    ];

    const hHtml = headerRows.map((hr) => `
      <tr>
        <td><strong>${escapeHtml(hr.label)}</strong></td>
        <td class="num"><strong>${escapeHtml(hr.aVal)}</strong></td>
        <td class="num muted">${escapeHtml(hr.bVal)}</td>
        <td class="num muted">${escapeHtml(hr.medTxt)}</td>
        <td class="num muted">${escapeHtml(hr.bench)}</td>
        <td><span class="${hr.status === "PASS" ? "pred-status-pass" : "pred-status-warn"}">${escapeHtml(hr.statusLbl)}</span></td>
        <td style="white-space:normal;min-width:220px;line-height:1.35;" class="muted">${escapeHtml(hr.note)}</td>
      </tr>`).join("");

    const cHtml = stockA.checks.map((chk) => {
      const bChk = bMap.get(chk.key);
      const cls = chk.status === "PASS" ? "pred-status-pass" : (chk.status === "FAIL" ? "pred-status-fail" : "pred-status-warn");
      const stLabel = chk.status === "PASS" ? (chk.beatsSector ? "PASS · BEATS SEC" : "PASS") : (chk.status === "FAIL" ? "FAIL / SELL RISK" : (chk.status === "NA" ? "N/A" : "NEUTRAL / WATCH"));
      return `
        <tr>
          <td><strong>${escapeHtml(chk.label)}</strong></td>
          <td class="num"><strong>${escapeHtml(chk.valTxt)}</strong></td>
          <td class="num">${bChk ? escapeHtml(bChk.valTxt) : "—"}</td>
          <td class="num muted">${escapeHtml(chk.medTxt)}</td>
          <td class="num muted">${escapeHtml(chk.benchText)}</td>
          <td><span class="${cls}">${escapeHtml(stLabel)}</span></td>
          <td style="white-space:normal;min-width:240px;line-height:1.35;">${escapeHtml(chk.note)}</td>
        </tr>`;
    }).join("");

    $("pred-matrix-body").innerHTML = hHtml + cHtml;
  }

  function renderPredictTable() {
    const body = $("predict-table-body");
    if (!body) return;
    const total = state.predictFiltered.length;
    const totalPages = Math.max(1, Math.ceil(total / state.predPageSize));
    if (state.predPage > totalPages) state.predPage = totalPages;
    const start = (state.predPage - 1) * state.predPageSize;
    const slice = state.predictFiltered.slice(start, start + state.predPageSize);

    $("pred-range-info").textContent = total ? `Showing ${start + 1}–${start + slice.length} of ${fmtInt(total)} evaluated companies` : "No stocks match filters";
    $("pred-page-indicator").textContent = `Page ${state.predPage} / ${totalPages}`;
    $("btn-pred-prev").disabled = state.predPage <= 1;
    $("btn-pred-next").disabled = state.predPage >= totalPages;

    document.querySelectorAll("#predict-table thead th[data-pred-sort]").forEach((th) => {
      th.classList.remove("sorted-asc", "sorted-desc");
      if (th.getAttribute("data-pred-sort") === state.predSortKey) {
        th.classList.add(state.predSortDir === "asc" ? "sorted-asc" : "sorted-desc");
      }
    });

    if (!slice.length) {
      body.innerHTML = '<tr><td colspan="12" class="muted" style="text-align:center;padding:24px;">No predictions match current filters.</td></tr>';
      return;
    }

    body.innerHTML = slice.map((c) => {
      const secMed = state.sectorMedians[c.sector || "Other"] || {};
      const peMedTxt = secMed.peRatio != null ? fmtNum(secMed.peRatio, 1) + "x" : "—";
      const peTxt = c.peRatio != null ? `${fmtNum(c.peRatio, 1)}x (${peMedTxt})` : "—";
      const instCls = c.instChange3MPct > 0 ? "pos" : (c.instChange3MPct < 0 ? "neg" : "");
      const pledCls = (c.promoterPledgedOfHoldingPct || 0) >= 25 ? "neg" : ((c.promoterPledgedOfHoldingPct || 0) === 0 ? "pos" : "");
      return `
        <tr data-pred-row="${escapeHtml(c.id)}" class="${c.id === state.predSelectedId ? "row-selected" : ""}">
          <td class="sticky-col">
            <div class="co-sym">${escapeHtml(c.primarySymbol)}</div>
            <div class="co-name">${escapeHtml(c.name)} · ${escapeHtml(c.sector || "")}</div>
          </td>
          <td><span class="sig-pill ${predBadgeClass(c.predAction)}">${escapeHtml(c.predAction)}</span></td>
          <td class="num"><strong>${c.predScore}</strong>/100</td>
          <td class="num">${c.secBeats}/${c.secTotal} (${c.sectorBeatPct}%)</td>
          <td class="num"><span class="pos">${c.passCount}</span> / <span class="neg">${c.failCount}</span></td>
          <td class="num">${c.price != null ? "₹" + fmtNum(c.price, 2) : "—"}</td>
          <td class="num">${c.roce != null ? fmtNum(c.roce, 1) + "%" : "—"}</td>
          <td class="num">${escapeHtml(peTxt)}</td>
          <td class="num">${c.debtToEquity != null ? fmtNum(c.debtToEquity, 2) : "—"}</td>
          <td class="num ${instCls}">${c.instChange3MPct != null ? (c.instChange3MPct >= 0 ? "+" : "") + fmtNum(c.instChange3MPct, 2) + "%" : "—"}</td>
          <td class="num ${pledCls}">${c.promoterPledgedOfHoldingPct != null ? fmtNum(c.promoterPledgedOfHoldingPct, 1) + "%" : "—"}</td>
          <td style="white-space:normal;min-width:250px;max-width:340px;font-size:11.5px;line-height:1.3;">${escapeHtml(c.summaryText)}</td>
        </tr>`;
    }).join("");

    body.querySelectorAll("tr[data-pred-row]").forEach((tr) => {
      tr.addEventListener("click", () => {
        state.predSelectedId = tr.getAttribute("data-pred-row");
        renderPredictComparison();
        renderPredictTable();
        $("pred-compare-panel")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    });
  }

  function exportPredictionsCsv() {
    const headers = ["Symbol", "Company", "Sector", "Prediction", "PredScore", "SectorRank", "SecBeats", "SecBeatPct", "PassCount", "FailCount", "Price", "MCapCr", "ROCE", "ROE", "PE", "PB", "DebtToEquity", "Inst3MDelta", "PledgePct", "Summary"];
    const esc = (v) => {
      const s = v == null ? "" : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const rows = [headers.join(",")];
    for (const c of state.predictFiltered) {
      rows.push([
        c.primarySymbol, c.name, c.sector, c.predAction, c.predScore, c.sectorRank, c.secBeats, c.sectorBeatPct,
        c.passCount, c.failCount, c.price, c.marketCapCr, c.roce, c.roe, c.peRatio, c.pbRatio, c.debtToEquity,
        c.instChange3MPct, c.promoterPledgedOfHoldingPct, c.summaryText
      ].map(esc).join(","));
    }
    const blob = new Blob([rows.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `india_comparative_predictions_${state.predictFiltered.length}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  loadLearnProgress();
  wireEvents();
  loadDataset();
})();
