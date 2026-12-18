(() => {
  "use strict";

  const REGIMES = [
    { name: "Bullish", short: "Bullish", color: "#22C55E" },
    { name: "Bearish", short: "Bearish", color: "#EF4444" },
    { name: "Sideways", short: "Sideways", color: "#9CA3AF" },
    { name: "High Volatility", short: "High Vol", color: "#A78BFA" },
  ];

  const TAB_TITLES = {
    overview: "Overview",
    "market-analysis": "Market Analysis",
    "ai-intelligence": "AI Intelligence",
    "regime-history": "Regime History",
    "model-analytics": "Model Analytics",
    settings: "Settings",
  };

  const FEATURE_NAMES = {
    atr_compression: "ATR compression",
    opening_range_width: "Opening-range width",
    vwap_dispersion: "VWAP dispersion",
    variance_ratio: "Variance ratio",
    realized_vol_ratio: "Realized-vol ratio",
    price_efficiency: "Price efficiency",
    rsi_norm: "RSI (14) normalized",
    adx_norm: "ADX (14) trend strength",
    ema_trend_slope: "EMA 9/21 slope",
    bb_width: "Bollinger bandwidth",
    momentum_roc: "6-bar momentum ROC",
  };

  const INTERVAL_LABELS = {
    "1m": "1 MIN",
    "5m": "5 MIN",
    "15m": "15 MIN",
    "30m": "30 MIN",
    "1h": "1 HOUR",
    "1d": "1 DAY",
  };

  const CHART_TYPE_LABELS = {
    candlestick: "Candlestick",
    heikin_ashi: "Heikin-Ashi",
    ohlc: "OHLC Bars",
    area: "Line / Area",
  };

  const SYMBOL_CATALOG = {
    IN: [
      { key: "NIFTY 50", label: "NIFTY 50" },
      { key: "BANK NIFTY", label: "BANK NIFTY" },
      { key: "RELIANCE", label: "RELIANCE" },
      { key: "HDFC BANK", label: "HDFC BANK" },
      { key: "TCS", label: "TCS" },
      { key: "INFY", label: "INFY" },
      { key: "ICICI BANK", label: "ICICI BANK" },
    ],
    US: [
      { key: "S&P 500", label: "S&P 500" },
      { key: "NASDAQ 100", label: "NASDAQ 100" },
      { key: "SPY", label: "SPY (S&P 500 ETF)" },
      { key: "QQQ", label: "QQQ (NASDAQ 100 ETF)" },
      { key: "AAPL", label: "AAPL" },
      { key: "MSFT", label: "MSFT" },
      { key: "NVDA", label: "NVDA" },
    ],
  };

  const $ = (id) => document.getElementById(id);
  const elements = {
    marketFilter: $("marketFilter"),
    symbol: $("symbolSelect"),
    interval: $("intervalSelect"),
    chartType: $("chartTypeSelect"),
    refresh: $("refreshSelect"),
    refreshButton: $("refreshButton"),
    chart: $("priceChart"),
    chartWrap: $("chartWrap"),
    chartPlaceholder: $("chartPlaceholder"),
    tooltip: $("chartTooltip"),
    resetChart: $("resetChart"),
    equityChart: $("equityChart"),
  };

  let dashboard = null;
  let lastBacktest = null;
  let activeTab = "overview";
  let timer = null;
  let requestController = null;
  let ws = null;
  let wsReconnectTimer = null;
  let visibleCount = 100;
  let endOffset = 0;
  let pointerStart = null;
  let hoverIndex = -1;
  let currentChartType = "candlestick";
  const activeOverlays = new Set(["ema"]);

  function currentLocale() {
    return dashboard && dashboard.locale ? dashboard.locale : "en-IN";
  }

  function currentTz() {
    return dashboard && dashboard.timezone ? dashboard.timezone : "Asia/Kolkata";
  }

  function currencySymbol() {
    return dashboard && dashboard.currency === "USD" ? "$" : "₹";
  }

  function formatPrice(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return Number(value).toLocaleString(currentLocale(), {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }

  function formatVolume(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "0";
    return Number(value).toLocaleString(currentLocale(), { maximumFractionDigits: 0 });
  }

  function formatTimestamp(value, options = {}) {
    if (!value) return "—";
    return new Intl.DateTimeFormat(currentLocale(), {
      timeZone: currentTz(),
      month: options.date ? "short" : undefined,
      day: options.date ? "2-digit" : undefined,
      hour: "2-digit",
      minute: "2-digit",
      second: options.seconds ? "2-digit" : undefined,
      hour12: false,
    }).format(new Date(value));
  }

  function tzShortCode() {
    return currentTz() === "America/New_York" ? "ET" : "IST";
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    })[ch]);
  }

  function switchTab(tabId) {
    if (!TAB_TITLES[tabId]) return;
    activeTab = tabId;
    $("pageTitle").textContent = TAB_TITLES[tabId];

    document.querySelectorAll(".nav-item[data-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tabId);
    });
    document.querySelectorAll(".tab-panel[data-tab-panel]").forEach((panel) => {
      const isMatch = panel.dataset.tabPanel === tabId;
      panel.hidden = !isMatch;
      panel.classList.toggle("active", isMatch);
    });

    $("controlPanel").classList.remove("open");

    if (tabId === "overview") {
      requestAnimationFrame(drawChart);
    } else if (tabId === "model-analytics" && lastBacktest) {
      requestAnimationFrame(() => drawEquityCurve(lastBacktest.equity_curve));
    } else if (tabId === "settings") {
      fetchSystemStatus();
    }
  }

  function updateSymbolOptions() {
    const filter = elements.marketFilter.value;
    const prev = elements.symbol.value;
    let html = "";
    if (filter === "ALL" || filter === "IN") {
      html += `<optgroup label="India · NSE">${SYMBOL_CATALOG.IN.map((s) => `<option value="${escapeHtml(s.key)}">${escapeHtml(s.label)}</option>`).join("")}</optgroup>`;
    }
    if (filter === "ALL" || filter === "US") {
      html += `<optgroup label="United States · NYSE / NASDAQ">${SYMBOL_CATALOG.US.map((s) => `<option value="${escapeHtml(s.key)}">${escapeHtml(s.label)}</option>`).join("")}</optgroup>`;
    }
    elements.symbol.innerHTML = html;
    const available = [...elements.symbol.options].map((o) => o.value);
    if (available.includes(prev)) elements.symbol.value = prev;
    else if (available.length) elements.symbol.value = available[0];
  }

  function setDataStatusPill(status, providerName, isMarketOpen) {
    const pill = $("dataStatusPill");
    const dot = $("feedDot");
    const feedStatus = $("feedStatus");
    const normalized = (status || "unavailable").toLowerCase();
    pill.className = `data-status-pill ${normalized}`;
    const openLabel = isMarketOpen === true ? "OPEN" : (isMarketOpen === false ? "CLOSED" : "");
    pill.textContent = providerName
      ? `${normalized.toUpperCase()} · ${providerName.toUpperCase()}${openLabel ? ` · ${openLabel}` : ""}`
      : normalized.toUpperCase();

    if (normalized === "live") {
      dot.className = "status-dot";
      feedStatus.textContent = `${providerName} · Live`;
    } else if (normalized === "delayed") {
      dot.className = "status-dot status-dot-warn";
      feedStatus.textContent = `${providerName} · Delayed`;
    } else if (normalized === "stale") {
      dot.className = "status-dot status-dot-warn";
      feedStatus.textContent = `${providerName || "Cache"} · Stale`;
    } else {
      dot.className = "status-dot status-dot-error";
      feedStatus.textContent = "Unavailable";
    }
  }

  function showError(message) {
    setDataStatusPill("unavailable", "", null);
    const banner = $("stateBanner");
    banner.hidden = false;
    banner.classList.add("error");
    banner.textContent = `${message} Configure Upstox/Alpaca credentials or check provider connectivity, then refresh.`;
    if (!dashboard) {
      elements.chartPlaceholder.innerHTML = `
        <strong>Market feed unavailable</strong>
        <span>${escapeHtml(message)}</span>
        <button class="button button-subtle" id="retryButton" type="button">Try again</button>`;
      $("retryButton").addEventListener("click", () => refreshData(true));
    }
  }

  async function refreshData(forceRefresh = false) {
    if (requestController) requestController.abort();
    const controller = new AbortController();
    requestController = controller;
    const selectedSymbol = elements.symbol.value;
    const selectedInterval = elements.interval.value;

    $("headerSymbol").textContent = selectedSymbol;
    $("headerInterval").textContent = INTERVAL_LABELS[selectedInterval] || selectedInterval.toUpperCase();
    $("lastUpdate").textContent = dashboard ? "UPDATING DATA" : "WAITING FOR DATA";
    $("feedDot").className = "status-dot status-dot-neutral";
    $("feedStatus").textContent = "Refreshing…";
    elements.refreshButton.disabled = true;
    elements.refreshButton.innerHTML = '<span aria-hidden="true">↻</span> Loading…';

    try {
      const url = `/api/dashboard?symbol=${encodeURIComponent(selectedSymbol)}&interval=${encodeURIComponent(selectedInterval)}${forceRefresh ? "&force_refresh=true" : ""}`;
      const response = await fetch(url, { signal: controller.signal, cache: "no-store" });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || `Feed request failed (${response.status}).`);
      if (elements.symbol.value !== selectedSymbol || elements.interval.value !== selectedInterval) return;

      dashboard = payload;
      renderDashboard(payload);
    } catch (error) {
      if (error.name !== "AbortError") {
        if (dashboard) {
          setDataStatusPill("stale", dashboard.provider?.name || "cache", dashboard.provider?.is_market_open);
          $("lastUpdate").textContent = "UPDATE FAILED · SHOWING LAST DATA";
          const banner = $("stateBanner");
          banner.hidden = false;
          banner.classList.remove("error");
          banner.textContent = `${error.message} Showing last valid market snapshot.`;
        } else {
          showError(error.message);
        }
      }
    } finally {
      if (!controller.signal.aborted) {
        elements.refreshButton.disabled = false;
        elements.refreshButton.innerHTML = '<span aria-hidden="true">↻</span> Refresh data';
      }
    }
  }

  function renderDashboard(data) {
    $("headerSymbol").textContent = data.symbol;
    $("headerInterval").textContent = INTERVAL_LABELS[data.interval] || data.interval.toUpperCase();
    $("headerMarketBadge").textContent = `/ ${data.market === "IN" ? "INDIA" : "UNITED STATES"} · ${data.exchange}`;
    $("engineInterval").textContent = data.interval.toUpperCase();
    $("chartHeading").textContent = `${data.interval_label} ${CHART_TYPE_LABELS[currentChartType]}`;
    $("maSymbolMeta").textContent = `${data.symbol} · ${data.interval.toUpperCase()}`;

    if (data.price && data.price.last !== null) {
      $("headerPrice").textContent = `${currencySymbol()}${formatPrice(data.price.last)}`;
      const chg = data.price.change || 0;
      const pct = data.price.change_pct || 0;
      const sign = chg >= 0 ? "+" : "";
      const cls = chg > 0 ? "up" : (chg < 0 ? "down" : "");
      $("headerChange").textContent = `${sign}${formatPrice(chg)} (${sign}${pct.toFixed(2)}%)`;
      $("headerChange").className = `price-change ${cls}`;
    } else {
      $("headerPrice").textContent = "—";
      $("headerChange").textContent = "—";
      $("headerChange").className = "price-change";
    }

    const prov = data.provider || {};
    setDataStatusPill(prov.data_status, prov.name, prov.is_market_open);
    const banner = $("stateBanner");
    if (prov.data_status === "stale") {
      banner.hidden = false;
      banner.classList.remove("error");
      banner.textContent = prov.message || "Serving stale cached bars because live market feeds are unreachable.";
    } else if (!data.regime) {
      banner.hidden = false;
      banner.classList.remove("error");
      banner.textContent = `Feed connected (${prov.name}); classification unavailable: ${data.classification_error}`;
    } else {
      banner.hidden = true;
    }

    $("lastUpdate").textContent = `UPDATED ${formatTimestamp(data.generated_at, { seconds: true })} ${tzShortCode()}`;

    $("regimeName").textContent = data.regime ? data.regime.name : "Not classified";
    $("confidenceCaption").textContent = data.regime
      ? `${data.model.available ? "RANDOM FOREST" : "HEURISTIC"} CONFIDENCE · ${(data.regime.confidence * 100).toFixed(1)}%`
      : "Classification unavailable";
    const activeColor = data.regime ? REGIMES[data.regime.id].color : "#9CA3AF";
    $("regimeCard").style.setProperty("--regime-color", activeColor);

    renderProbabilities(data.regime ? data.regime.probabilities : null);

    const vol = data.volatility || {};
    $("atrValue").textContent = Number.isFinite(vol.atr_compression) ? `${vol.atr_compression.toFixed(2)}×` : "—";
    $("atrSubCaption").textContent = Number.isFinite(vol.realized_vol_ratio)
      ? `RV RATIO ${vol.realized_vol_ratio.toFixed(2)}× · 14/60 ATR`
      : "14-BAR / 60-BAR ATR";
    $("volatilityValue").textContent = Number.isFinite(vol.score) ? vol.score.toFixed(2) : "—";
    $("volatilityState").textContent = `STATE · ${(vol.state || "—").toUpperCase()}`;
    $("barTime").textContent = formatTimestamp(data.latest_timestamp, { date: true });
    $("barCount").textContent = `${data.bar_count} BARS · ${data.interval.toUpperCase()} (${tzShortCode()})`;

    $("modelConfidence").textContent = data.regime ? `${(data.regime.confidence * 100).toFixed(1)}%` : "—";
    $("modelDot").className = data.model.available ? "status-dot" : "status-dot status-dot-warn";
    $("modelStatus").textContent = data.model.available ? `${data.model.name} · online` : data.model.detail;
    $("footerModelState").textContent = data.model.available
      ? `${data.model.name.toUpperCase()} · ${data.interval.toUpperCase()}`
      : data.model.detail.toUpperCase();

    renderIndicators(data);
    renderMarketAnalysisDetails(data);
    renderInsights(data);
    renderFeatureVector(data.features || {});
    renderHistory(data.history || []);
    renderPredictionLog(data.recent_predictions || []);
    renderPerformance(data);

    elements.chartPlaceholder.hidden = true;
    elements.chartWrap.hidden = false;
    elements.resetChart.disabled = false;
    if (activeTab === "overview") {
      drawChart();
    }
  }

  function renderProbabilities(probabilities) {
    if (!probabilities) {
      $("probabilityList").innerHTML = '<div class="probability-empty">Classification unavailable for the current feed.</div>';
      return;
    }
    $("probabilityList").innerHTML = probabilities.map((value, index) => `
      <div class="probability-row">
        <span>${REGIMES[index].short}</span>
        <span class="probability-track"><span class="probability-fill" style="display:block;width:${Math.max(0, Math.min(100, value * 100))}%;background:${REGIMES[index].color}"></span></span>
        <span class="probability-percent">${(value * 100).toFixed(0)}%</span>
      </div>`).join("");
  }

  function renderIndicators(data) {
    const ind = data.indicators || {};
    const vol = data.volatility || {};

    if (Number.isFinite(ind.rsi)) {
      $("indRsi").textContent = ind.rsi.toFixed(1);
      $("indRsiState").textContent = ind.rsi >= 70 ? "Overbought (>70)" : (ind.rsi <= 30 ? "Oversold (<30)" : "Neutral zone");
    } else {
      $("indRsi").textContent = "—";
      $("indRsiState").textContent = "Unavailable";
    }

    if (Number.isFinite(ind.adx)) {
      $("indAdx").textContent = ind.adx.toFixed(1);
      const di = (Number.isFinite(ind.plus_di) && Number.isFinite(ind.minus_di))
        ? ` · +DI ${ind.plus_di.toFixed(0)} / -DI ${ind.minus_di.toFixed(0)}`
        : "";
      $("indAdxState").textContent = `${ind.adx >= 25 ? "Strong trend" : "Weak/chop"}${di}`;
    } else {
      $("indAdx").textContent = "—";
      $("indAdxState").textContent = "Unavailable";
    }

    if (Number.isFinite(ind.vwap)) {
      $("indVwap").textContent = `${currencySymbol()}${formatPrice(ind.vwap)}`;
      $("indVwapDisp").textContent = Number.isFinite(data.features?.vwap_dispersion)
        ? `Dispersion ${data.features.vwap_dispersion.toFixed(2)} ATR`
        : "Session anchored";
    } else {
      $("indVwap").textContent = "N/A (0 vol)";
      $("indVwapDisp").textContent = "Index volume unavailable";
    }

    if (Number.isFinite(ind.ema_9) && Number.isFinite(ind.ema_21)) {
      $("indEma").textContent = `${formatPrice(ind.ema_9)} / ${formatPrice(ind.ema_21)}`;
      $("indEmaState").textContent = ind.ema_9 > ind.ema_21 ? "Bullish stack (9 > 21)" : "Bearish stack (9 < 21)";
    } else {
      $("indEma").textContent = "—";
      $("indEmaState").textContent = "Unavailable";
    }

    if (Number.isFinite(ind.bb_upper) && Number.isFinite(ind.bb_lower)) {
      $("indBb").textContent = `${formatPrice(ind.bb_lower)} – ${formatPrice(ind.bb_upper)}`;
      $("indBbWidth").textContent = Number.isFinite(ind.bb_width)
        ? `Width ${(ind.bb_width * 100).toFixed(2)}% · %B ${Number.isFinite(ind.bb_percent_b) ? (ind.bb_percent_b * 100).toFixed(0) : "—"}%`
        : "Bollinger (20, 2)";
    } else {
      $("indBb").textContent = "—";
      $("indBbWidth").textContent = "Unavailable";
    }

    if (Number.isFinite(ind.atr)) {
      $("indAtr").textContent = `${formatPrice(ind.atr)} · ${Number.isFinite(vol.realized_vol_ratio) ? `${vol.realized_vol_ratio.toFixed(2)}×` : "—"}`;
      $("indRvRatio").textContent = `Vol state: ${vol.state || "—"}`;
    } else {
      $("indAtr").textContent = "—";
      $("indRvRatio").textContent = "Unavailable";
    }
  }

  function renderMarketAnalysisDetails(data) {
    const vol = data.volatility || {};
    const price = data.price || {};
    const bars = data.bars || [];

    $("volatilityDetailGrid").innerHTML = [
      ["VOLATILITY STATE", vol.state || "—"],
      ["VOLATILITY SCORE", Number.isFinite(vol.score) ? vol.score.toFixed(3) : "—"],
      ["ATR COMPRESSION", Number.isFinite(vol.atr_compression) ? `${vol.atr_compression.toFixed(3)}×` : "—"],
      ["REALIZED VOL RATIO", Number.isFinite(vol.realized_vol_ratio) ? `${vol.realized_vol_ratio.toFixed(3)}×` : "—"],
      ["RV SHORT / LONG", `${Number.isFinite(vol.realized_vol_short) ? (vol.realized_vol_short * 100).toFixed(2) + "%" : "—"} / ${Number.isFinite(vol.realized_vol_long) ? (vol.realized_vol_long * 100).toFixed(2) + "%" : "—"}`],
      ["BB BANDWIDTH", Number.isFinite(vol.bb_width) ? `${(vol.bb_width * 100).toFixed(2)}%` : "—"],
    ].map(([k, v]) => `<div class="kv-item"><span>${k}</span><strong>${escapeHtml(v)}</strong></div>`).join("");

    $("sessionStatsGrid").innerHTML = [
      ["LAST PRICE", price.last !== null ? `${currencySymbol()}${formatPrice(price.last)}` : "—"],
      ["PREVIOUS CLOSE", price.prev_close !== null ? `${currencySymbol()}${formatPrice(price.prev_close)}` : "—"],
      ["BAR HIGH", price.high !== null ? `${currencySymbol()}${formatPrice(price.high)}` : "—"],
      ["BAR LOW", price.low !== null ? `${currencySymbol()}${formatPrice(price.low)}` : "—"],
      ["BAR VOLUME", formatVolume(price.volume)],
      ["FEED LATENCY", data.provider?.latency_ms !== undefined ? `${data.provider.latency_ms} ms` : "—"],
    ].map(([k, v]) => `<div class="kv-item"><span>${k}</span><strong>${escapeHtml(v)}</strong></div>`).join("");

    $("candlesCountMeta").textContent = `${bars.length} BARS`;
    const recentBars = bars.slice(-40).reverse();
    if (!recentBars.length) {
      $("candlesTableBody").innerHTML = '<tr><td class="table-empty" colspan="8">No validated candles available.</td></tr>';
      return;
    }
    $("candlesTableBody").innerHTML = recentBars.map((b) => `
      <tr>
        <td>${formatTimestamp(b.time, { date: true })} ${tzShortCode()}</td>
        <td class="align-right">${formatPrice(b.open)}</td>
        <td class="align-right">${formatPrice(b.high)}</td>
        <td class="align-right">${formatPrice(b.low)}</td>
        <td class="align-right">${formatPrice(b.close)}</td>
        <td class="align-right">${formatVolume(b.volume)}</td>
        <td class="align-right">${Number.isFinite(b.rsi) ? b.rsi.toFixed(1) : "—"}</td>
        <td class="align-right">${Number.isFinite(b.adx) ? b.adx.toFixed(1) : "—"}</td>
      </tr>`).join("");
  }

  function renderInsights(data) {
    const host = $("insightContent");
    const overviewDrivers = $("overviewDrivers");
    if (!data.regime) {
      const msg = `<div class="insight-empty">${escapeHtml(data.classification_error || "No classification available.")}</div>`;
      host.innerHTML = msg;
      overviewDrivers.innerHTML = msg;
      return;
    }

    if (!data.feature_importance) {
      const drivers = data.regime.id === 0
        ? ["ema_trend_slope", "rsi_norm", "price_efficiency"]
        : data.regime.id === 1
          ? ["ema_trend_slope", "rsi_norm", "adx_norm"]
          : data.regime.id === 2
            ? ["variance_ratio", "atr_compression", "price_efficiency"]
            : ["realized_vol_ratio", "atr_compression", "bb_width"];

      const driversHtml = `<div class="drivers-list">${drivers.map((name, i) => `
        <div class="driver-item"><span class="driver-rank">${i + 1}</span>${FEATURE_NAMES[name] || name}</div>`).join("")}</div>`;

      overviewDrivers.className = "";
      overviewDrivers.innerHTML = driversHtml + `<div class="fallback-note">Heuristic mode active (${escapeHtml(data.model.name)}). Train a 4-regime Random Forest in AI Intelligence for TreeSHAP insights.</div>`;

      host.innerHTML = `
        <div class="insight-layout">
          <div>
            <div class="importance-heading">FEATURE IMPORTANCE</div>
            <div class="insight-empty">Trained 4-regime model not loaded; showing causal heuristic inputs. Click <strong>Train 4-Regime Model</strong> above to fit Random Forest + TreeSHAP.</div>
          </div>
          <div>
            <div class="drivers-heading">HEURISTIC DRIVERS</div>
            ${driversHtml}
          </div>
        </div>
        <div class="fallback-note">Heuristic mode: ${escapeHtml(data.model.detail)}</div>`;
      return;
    }

    const sortedImp = [...data.feature_importance].sort((a, b) => b.value - a.value).slice(0, 8);
    const maxImp = Math.max(...sortedImp.map((i) => i.value), 0.0001);

    let shapHtml = '<div class="insight-empty">SHAP breakdown unavailable.</div>';
    if (data.shap && Array.isArray(data.shap.contributions)) {
      const contribs = data.shap.contributions.slice(0, 8);
      const maxShap = Math.max(...contribs.map((c) => c.abs_shap), 0.0001);
      shapHtml = `
        <div class="shap-list">
          ${contribs.map((c) => {
            const pct = Math.min(100, (c.abs_shap / maxShap) * 100);
            const sign = c.shap_value >= 0 ? "+" : "";
            const cls = c.shap_value >= 0 ? "pos" : "neg";
            const barCls = c.shap_value >= 0 ? "shap-bar-pos" : "shap-bar-neg";
            return `
              <div class="shap-row">
                <span>${FEATURE_NAMES[c.feature] || escapeHtml(c.feature)}</span>
                <span class="shap-track"><span class="${barCls}" style="display:block;width:${pct}%"></span></span>
                <span class="shap-val ${cls}">${sign}${(c.shap_value * 100).toFixed(1)}%</span>
              </div>`;
          }).join("")}
        </div>
        <div style="margin-top:10px;color:#71717A;font-size:9px;font-family:var(--mono);">
          Base: ${(data.shap.base_value * 100).toFixed(1)}% → Pred: ${(data.shap.predicted_probability * 100).toFixed(1)}% (${escapeHtml(data.shap.predicted_regime_name)})
        </div>`;

      overviewDrivers.className = "";
      overviewDrivers.innerHTML = `
        <div class="drivers-list">
          ${contribs.slice(0, 3).map((c, i) => `
            <div class="driver-item">
              <span class="driver-rank">${i + 1}</span>
              <span style="flex:1">${FEATURE_NAMES[c.feature] || escapeHtml(c.feature)}</span>
              <span class="shap-val ${c.shap_value >= 0 ? "pos" : "neg"}">${c.shap_value >= 0 ? "+" : ""}${(c.shap_value * 100).toFixed(1)}%</span>
            </div>`).join("")}
        </div>`;
    }

    host.innerHTML = `
      <div class="insight-layout">
        <div>
          <div class="importance-heading">GLOBAL FEATURE IMPORTANCE</div>
          <div class="importance-list">${sortedImp.map((item) => `
            <div class="importance-row">
              <span>${FEATURE_NAMES[item.name] || escapeHtml(item.name)}</span>
              <span class="importance-track"><span class="importance-fill" style="display:block;width:${item.value / maxImp * 100}%"></span></span>
              <span class="importance-value">${(item.value * 100).toFixed(1)}%</span>
            </div>`).join("")}
          </div>
        </div>
        <div>
          <div class="drivers-heading">LOCAL TREESHAP EXPLANATION</div>
          ${shapHtml}
        </div>
      </div>`;
  }

  function renderFeatureVector(features) {
    const entries = Object.entries(features);
    if (!entries.length) {
      $("featureVectorGrid").innerHTML = '<div class="insight-empty">No features available.</div>';
      return;
    }
    $("featureVectorGrid").innerHTML = entries.map(([k, v]) => `
      <div class="kv-item">
        <span>${escapeHtml((FEATURE_NAMES[k] || k).toUpperCase())}</span>
        <strong>${Number.isFinite(v) ? v.toFixed(4) : "—"}</strong>
      </div>`).join("");
  }

  function renderHistory(history) {
    const fullBody = $("historyBody");
    const ovBody = $("overviewHistoryBody");
    if (!history.length) {
      fullBody.innerHTML = '<tr><td class="table-empty" colspan="5">No persisted regime transitions yet for this symbol.</td></tr>';
      ovBody.innerHTML = '<tr><td class="table-empty" colspan="4">No transitions available yet.</td></tr>';
      return;
    }

    const reversed = [...history].reverse();
    fullBody.innerHTML = reversed.map((entry) => {
      const reg = REGIMES[entry.regime_id] || REGIMES[2];
      const fromText = entry.from_regime_name ? `${escapeHtml(entry.from_regime_name)} → ` : "";
      const priceText = Number.isFinite(entry.price) ? `${currencySymbol()}${formatPrice(entry.price)}` : "—";
      return `
        <tr>
          <td>${formatTimestamp(entry.time, { date: true })}</td>
          <td><span class="history-regime"><i class="history-marker" style="background:${reg.color}"></i>${fromText}${escapeHtml(reg.short)}</span></td>
          <td>${entry.duration_minutes ? `${entry.duration_minutes}m` : "—"}</td>
          <td>${priceText}</td>
          <td class="align-right">${(entry.confidence * 100).toFixed(0)}%</td>
        </tr>`;
    }).join("");

    ovBody.innerHTML = reversed.slice(0, 5).map((entry) => {
      const reg = REGIMES[entry.regime_id] || REGIMES[2];
      const fromText = entry.from_regime_name ? `${escapeHtml(entry.from_regime_name)} → ` : "";
      return `
        <tr>
          <td>${formatTimestamp(entry.time, { date: true })}</td>
          <td><span class="history-regime"><i class="history-marker" style="background:${reg.color}"></i>${fromText}${escapeHtml(reg.short)}</span></td>
          <td>${entry.duration_minutes ? `${entry.duration_minutes}m` : "—"}</td>
          <td class="align-right">${(entry.confidence * 100).toFixed(0)}%</td>
        </tr>`;
    }).join("");
  }

  function renderPredictionLog(preds) {
    const body = $("predictionLogBody");
    $("predHistoryMeta").textContent = `LATEST ${preds.length}`;
    if (!preds.length) {
      body.innerHTML = '<tr><td class="table-empty" colspan="6">No persisted predictions yet.</td></tr>';
      return;
    }
    body.innerHTML = [...preds].reverse().map((p) => {
      const reg = REGIMES[p.regime_id] || REGIMES[2];
      const probs = p.probabilities || [0, 0, 0, 0];
      return `
        <tr>
          <td>${formatTimestamp(p.time, { date: true })}</td>
          <td><span class="history-regime"><i class="history-marker" style="background:${reg.color}"></i>${escapeHtml(reg.short)}</span></td>
          <td class="align-right">${(probs[0] * 100).toFixed(0)}%</td>
          <td class="align-right">${(probs[1] * 100).toFixed(0)}%</td>
          <td class="align-right">${(probs[2] * 100).toFixed(0)}%</td>
          <td class="align-right">${(probs[3] * 100).toFixed(0)}%</td>
        </tr>`;
    }).join("");
  }

  function renderPerformance(data) {
    const host = $("performanceContent");
    const perf = data.model_performance;
    const tagEl = $("modelVersionTag");
    if (!perf || !perf.metrics) {
      tagEl.textContent = "HEURISTIC / NO SAVED VERSION";
      host.innerHTML = `
        <div class="insight-empty">No 4-regime trained model metrics stored yet. Go to <strong>AI Intelligence</strong> and click <strong>Train 4-Regime Model</strong> (or run <code>python train.py</code>) to evaluate chronological holdout metrics.</div>
        <div class="provider-pills">
          <span class="provider-pill ok">Active Provider: ${escapeHtml((data.provider?.name || "—").toUpperCase())}</span>
          <span class="provider-pill">Status: ${escapeHtml((data.provider?.data_status || "—").toUpperCase())}</span>
          <span class="provider-pill">Latency: ${data.provider?.latency_ms ?? "—"} ms</span>
        </div>`;
      return;
    }

    const m = perf.metrics;
    tagEl.textContent = perf.version_tag || "ACTIVE MODEL";
    const cm = Array.isArray(m.confusion_matrix) ? m.confusion_matrix : null;
    const shortLabels = ["Bull", "Bear", "Side", "HiVol"];
    const cmHtml = cm ? `
      <div class="importance-heading" style="margin-top:8px;">HOLDOUT CONFUSION MATRIX (ROWS=ACTUAL, COLS=PRED)</div>
      <table class="cm-table">
        <thead><tr><th></th>${shortLabels.map((l) => `<th>${l}</th>`).join("")}</tr></thead>
        <tbody>
          ${cm.map((row, r) => `<tr><th>${shortLabels[r]}</th>${row.map((val, c) => `<td class="${r === c ? "diag" : ""}">${val}</td>`).join("")}</tr>`).join("")}
        </tbody>
      </table>` : "";

    host.innerHTML = `
      <div class="perf-grid">
        <div class="mini-stat"><span>ACCURACY</span><strong>${m.accuracy !== null ? `${(m.accuracy * 100).toFixed(1)}%` : "—"}</strong></div>
        <div class="mini-stat"><span>WEIGHTED F1</span><strong>${m.f1_weighted !== null ? `${(m.f1_weighted * 100).toFixed(1)}%` : "—"}</strong></div>
        <div class="mini-stat"><span>CV F1 MEAN</span><strong>${m.cv_f1_mean !== null && m.cv_f1_mean !== undefined ? `${(m.cv_f1_mean * 100).toFixed(1)}%` : "—"}</strong></div>
        <div class="mini-stat"><span>SPLIT (TR/TE)</span><strong>${m.train_rows ?? "—"} / ${m.test_rows ?? "—"}</strong></div>
      </div>
      ${cmHtml}
      <div class="provider-pills">
        <span class="provider-pill violet">Trained On: ${escapeHtml(perf.trained_symbol || "—")} (${escapeHtml(perf.interval || "—")})</span>
        <span class="provider-pill ok">Feed: ${escapeHtml((data.provider?.name || "—").toUpperCase())}</span>
        <span class="provider-pill">Latency: ${data.provider?.latency_ms ?? "—"} ms</span>
      </div>`;
  }

  function drawEquityCurve(curve) {
    if (!curve || !curve.length || !elements.equityChart) return;
    const canvas = elements.equityChart;
    const rect = canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const width = Math.max(1, rect.width);
    const height = Math.max(1, rect.height);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const vals = curve.flatMap((p) => [p.strategy, p.benchmark]);
    const minV = Math.min(...vals);
    const maxV = Math.max(...vals);
    const span = (maxV - minV) || 0.01;
    const pad = span * 0.1;
    const lo = minV - pad;
    const hi = maxV + pad;
    const left = 14;
    const right = 58;
    const top = 12;
    const bottom = height - 24;
    const plotW = Math.max(20, width - left - right);
    const plotH = bottom - top;
    const yOf = (v) => top + (hi - v) / (hi - lo) * plotH;

    ctx.fillStyle = "#1A1B1E";
    ctx.fillRect(0, 0, width, height);

    ctx.font = "9px 'DM Mono', monospace";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 3; i += 1) {
      const y = top + plotH * i / 3;
      const val = hi - (hi - lo) * i / 3;
      ctx.strokeStyle = "#26282e";
      ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(width - right + 4, y); ctx.stroke();
      ctx.fillStyle = "#71717A";
      ctx.fillText(val.toFixed(3), width - 6, y);
    }

    const drawSeries = (key, color) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      curve.forEach((pt, idx) => {
        const x = left + idx * (plotW / Math.max(1, curve.length - 1));
        const y = yOf(pt[key]);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    };

    drawSeries("benchmark", "#71717A");
    drawSeries("strategy", "#A78BFA");
  }

  async function runBacktestRequest() {
    const btn = $("runBacktestBtn");
    const host = $("backtestContent");
    const sym = elements.symbol.value;
    const interval = elements.interval.value;
    btn.disabled = true;
    btn.textContent = "Running…";
    host.innerHTML = '<div class="insight-empty">Running chronological walk-forward backtest…</div>';
    try {
      const resp = await fetch(`/api/backtest?symbol=${encodeURIComponent(sym)}&interval=${encodeURIComponent(interval)}`);
      const bt = await resp.json();
      if (!resp.ok) throw new Error(bt.detail || "Backtest failed.");
      lastBacktest = bt;
      const sCls = bt.strategy_return_pct >= 0 ? "up" : "down";
      const bCls = bt.benchmark_return_pct >= 0 ? "up" : "down";
      host.innerHTML = `
        <div class="backtest-grid">
          <div class="mini-stat"><span>STRATEGY RETURN</span><strong class="${sCls}">${bt.strategy_return_pct >= 0 ? "+" : ""}${bt.strategy_return_pct.toFixed(2)}%</strong></div>
          <div class="mini-stat"><span>BUY &amp; HOLD</span><strong class="${bCls}">${bt.benchmark_return_pct >= 0 ? "+" : ""}${bt.benchmark_return_pct.toFixed(2)}%</strong></div>
          <div class="mini-stat"><span>SHARPE RATIO</span><strong>${bt.strategy_sharpe.toFixed(2)}</strong></div>
          <div class="mini-stat"><span>MAX DRAWDOWN</span><strong class="down">-${bt.strategy_max_drawdown_pct.toFixed(2)}%</strong></div>
        </div>
        <div class="backtest-grid">
          <div class="mini-stat"><span>WIN RATE</span><strong>${bt.win_rate_pct.toFixed(1)}%</strong></div>
          <div class="mini-stat"><span>TRADES</span><strong>${bt.trade_count}</strong></div>
          <div class="mini-stat"><span>BARS TESTED</span><strong>${bt.bars_analyzed}</strong></div>
          <div class="mini-stat"><span>TARGET F1</span><strong>${bt.proxy_alignment_f1 !== null ? `${(bt.proxy_alignment_f1 * 100).toFixed(1)}%` : "—"}</strong></div>
        </div>
        <table class="cm-table">
          <thead><tr><th>REGIME</th><th>BARS</th><th>SHARE</th><th>AVG NEXT BAR (BPS)</th></tr></thead>
          <tbody>
            ${bt.regime_breakdown.map((r) => `
              <tr>
                <td>${escapeHtml(r.name)}</td>
                <td>${r.bar_count}</td>
                <td>${r.share_pct.toFixed(1)}%</td>
                <td>${r.avg_next_bar_return_bps >= 0 ? "+" : ""}${r.avg_next_bar_return_bps.toFixed(2)}</td>
              </tr>`).join("")}
          </tbody>
        </table>`;
      $("equityCurveCard").hidden = false;
      requestAnimationFrame(() => drawEquityCurve(bt.equity_curve));
    } catch (err) {
      host.innerHTML = `<div class="insight-empty">${escapeHtml(err.message)}</div>`;
    } finally {
      btn.disabled = false;
      btn.textContent = "Run backtest";
    }
  }

  async function trainModelRequest() {
    const btn = $("trainModelBtn");
    const sym = elements.symbol.value;
    const interval = elements.interval.value;
    btn.disabled = true;
    btn.textContent = "Training…";
    try {
      const resp = await fetch(`/api/model/train?symbol=${encodeURIComponent(sym)}&interval=${encodeURIComponent(interval)}`, {
        method: "POST",
      });
      const payload = await resp.json();
      if (!resp.ok) throw new Error(payload.detail || "Training failed.");
      await refreshData(true);
    } catch (err) {
      const banner = $("stateBanner");
      banner.hidden = false;
      banner.classList.add("error");
      banner.textContent = `Model training failed: ${err.message}`;
    } finally {
      btn.disabled = false;
      btn.textContent = "Train 4-Regime Model";
    }
  }

  async function fetchSystemStatus() {
    const host = $("systemStatusContent");
    const logsBody = $("providerLogsBody");
    try {
      const resp = await fetch("/api/status", { cache: "no-store" });
      const st = await resp.json();
      if (!resp.ok) throw new Error("Unable to fetch status.");

      const p = st.providers || {};
      const s = st.streams || {};
      host.innerHTML = `
        <div class="kv-grid" style="grid-template-columns: repeat(2, minmax(0, 1fr));">
          <div class="kv-item"><span>UPSTOX (INDIA)</span><strong>${p.upstox?.configured ? "Configured" : "Not configured"}</strong></div>
          <div class="kv-item"><span>ALPACA (US)</span><strong>${p.alpaca?.configured ? `Configured (${escapeHtml(p.alpaca.feed || "iex")})` : "Not configured"}</strong></div>
          <div class="kv-item"><span>YAHOO FALLBACK</span><strong>${p.yfinance?.configured ? "Enabled (Delayed)" : "Disabled"}</strong></div>
          <div class="kv-item"><span>WEBSOCKET CLIENTS</span><strong>${s.websocket_clients ?? 0} active</strong></div>
          <div class="kv-item"><span>MODEL LOADED</span><strong>${st.model?.loaded ? "4-Regime RF" : "Heuristic fallback"}</strong></div>
          <div class="kv-item"><span>ACTIVE VERSION</span><strong>${escapeHtml(st.model?.active_version || "None")}</strong></div>
        </div>`;

      const logs = st.recent_provider_logs || [];
      if (!logs.length) {
        logsBody.innerHTML = '<tr><td class="table-empty" colspan="8">No provider logs recorded yet.</td></tr>';
      } else {
        logsBody.innerHTML = logs.map((l) => `
          <tr>
            <td>${formatTimestamp(l.created_at, { date: true, seconds: true })}</td>
            <td>${escapeHtml(l.provider)}</td>
            <td>${escapeHtml(l.symbol)}</td>
            <td>${escapeHtml(l.interval)}</td>
            <td>${escapeHtml(l.status)}</td>
            <td class="align-right">${l.bar_count}</td>
            <td class="align-right">${l.latency_ms !== null ? `${l.latency_ms}ms` : "—"}</td>
            <td>${escapeHtml(l.message)}</td>
          </tr>`).join("");
      }
    } catch (err) {
      host.innerHTML = `<div class="insight-empty">${escapeHtml(err.message)}</div>`;
    }
  }

  function chartBounds() {
    const rect = elements.chart.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const width = Math.max(1, rect.width);
    const height = Math.max(1, rect.height);
    if (elements.chart.width !== Math.round(width * dpr) || elements.chart.height !== Math.round(height * dpr)) {
      elements.chart.width = Math.round(width * dpr);
      elements.chart.height = Math.round(height * dpr);
    }
    const ctx = elements.chart.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, width, height };
  }

  function barSeriesValue(bar, field) {
    if (currentChartType === "heikin_ashi") {
      const map = { open: bar.ha_open, high: bar.ha_high, low: bar.ha_low, close: bar.ha_close };
      return map[field] ?? bar[field];
    }
    return bar[field];
  }

  function drawLineSeries(ctx, visible, key, left, step, priceY, color, lineWidth = 1.25, dash = []) {
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = lineWidth;
    ctx.setLineDash(dash);
    ctx.beginPath();
    let started = false;
    visible.forEach((bar, i) => {
      const val = bar[key];
      if (!Number.isFinite(val)) {
        started = false;
        return;
      }
      const x = left + i * step + step / 2;
      const y = priceY(val);
      if (!started) {
        ctx.moveTo(x, y);
        started = true;
      } else {
        ctx.lineTo(x, y);
      }
    });
    ctx.stroke();
    ctx.restore();
  }

  function drawChart() {
    if (!dashboard || elements.chartWrap.hidden || activeTab !== "overview") return;
    const { ctx, width, height } = chartBounds();
    const bars = dashboard.bars || [];
    if (!bars.length) return;

    const count = Math.min(visibleCount, bars.length);
    const end = Math.max(1, bars.length - endOffset);
    const start = Math.max(0, end - count);
    const visible = bars.slice(start, end);
    if (!visible.length) return;

    const left = 13;
    const right = 74;
    const top = 14;
    const priceBottom = height * 0.72;
    const volumeTop = height * 0.79;
    const volumeBottom = height - 31;
    const plotWidth = Math.max(20, width - left - right);
    const plotHeight = priceBottom - top;

    const lows = [];
    const highs = [];
    visible.forEach((bar) => {
      lows.push(barSeriesValue(bar, "low"));
      highs.push(barSeriesValue(bar, "high"));
      if (activeOverlays.has("bb")) {
        if (Number.isFinite(bar.bb_lower)) lows.push(bar.bb_lower);
        if (Number.isFinite(bar.bb_upper)) highs.push(bar.bb_upper);
      }
    });

    const minPrice = Math.min(...lows);
    const maxPrice = Math.max(...highs);
    const range = maxPrice - minPrice || Math.abs(maxPrice) * 0.001 || 1;
    const padding = range * 0.08;
    const low = minPrice - padding;
    const high = maxPrice + padding;
    const priceY = (value) => top + (high - value) / (high - low) * plotHeight;
    const maxVolume = Math.max(...visible.map((bar) => bar.volume || 0), 1);
    const step = plotWidth / visible.length;
    const bodyWidth = Math.max(1.5, Math.min(10, step * 0.62));

    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = "#1A1B1E";
    ctx.fillRect(0, 0, width, height);

    ctx.font = "9px 'DM Mono', monospace";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let line = 0; line <= 4; line += 1) {
      const y = top + plotHeight * line / 4;
      const value = high - (high - low) * line / 4;
      ctx.strokeStyle = "#26282e";
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(width - right + 5, y); ctx.stroke();
      ctx.fillStyle = "#71717A";
      ctx.fillText(formatPrice(value), width - 8, y);
    }

    const maxVolumeHeight = volumeBottom - volumeTop;
    ctx.strokeStyle = "#303238";
    ctx.beginPath(); ctx.moveTo(left, volumeTop - 8); ctx.lineTo(width - right + 5, volumeTop - 8); ctx.stroke();

    if (activeOverlays.has("bb")) {
      drawLineSeries(ctx, visible, "bb_upper", left, step, priceY, "rgba(161, 161, 170, 0.45)", 1, [3, 3]);
      drawLineSeries(ctx, visible, "bb_middle", left, step, priceY, "rgba(161, 161, 170, 0.25)", 1);
      drawLineSeries(ctx, visible, "bb_lower", left, step, priceY, "rgba(161, 161, 170, 0.45)", 1, [3, 3]);
    }

    const transitions = new Map((dashboard.history || []).map((item) => [new Date(item.time).getTime(), item.regime_id]));

    if (currentChartType === "area") {
      ctx.save();
      ctx.beginPath();
      visible.forEach((bar, i) => {
        const x = left + i * step + step / 2;
        const y = priceY(bar.close);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#A78BFA";
      ctx.stroke();

      const lastX = left + (visible.length - 1) * step + step / 2;
      const firstX = left + step / 2;
      ctx.lineTo(lastX, priceBottom);
      ctx.lineTo(firstX, priceBottom);
      ctx.closePath();
      ctx.fillStyle = "rgba(167, 139, 250, 0.12)";
      ctx.fill();
      ctx.restore();
    }

    visible.forEach((bar, index) => {
      const x = left + index * step + step / 2;
      const o = barSeriesValue(bar, "open");
      const h = barSeriesValue(bar, "high");
      const l = barSeriesValue(bar, "low");
      const c = barSeriesValue(bar, "close");
      const up = c >= o;
      const color = up ? "#22C55E" : "#EF4444";
      const openY = priceY(o);
      const closeY = priceY(c);
      const highY = priceY(h);
      const lowY = priceY(l);

      ctx.strokeStyle = color;
      ctx.fillStyle = color;
      ctx.lineWidth = 1.1;

      if (currentChartType === "candlestick" || currentChartType === "heikin_ashi") {
        ctx.beginPath(); ctx.moveTo(x, highY); ctx.lineTo(x, lowY); ctx.stroke();
        const candleTop = Math.min(openY, closeY);
        const candleHeight = Math.max(1.2, Math.abs(openY - closeY));
        ctx.fillRect(x - bodyWidth / 2, candleTop, bodyWidth, candleHeight);
      } else if (currentChartType === "ohlc") {
        const tickW = Math.max(2, bodyWidth * 0.65);
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(x, highY);
        ctx.lineTo(x, lowY);
        ctx.moveTo(x - tickW, openY);
        ctx.lineTo(x, openY);
        ctx.moveTo(x, closeY);
        ctx.lineTo(x + tickW, closeY);
        ctx.stroke();
      }

      const volumeHeight = Math.max(1, (bar.volume || 0) / maxVolume * maxVolumeHeight);
      ctx.globalAlpha = 0.38;
      ctx.fillRect(x - bodyWidth / 2, volumeBottom - volumeHeight, bodyWidth, volumeHeight);
      ctx.globalAlpha = 1;

      const regime = transitions.get(new Date(bar.time).getTime());
      if (regime !== undefined && REGIMES[regime]) {
        ctx.save();
        ctx.setLineDash([2, 4]);
        ctx.strokeStyle = `${REGIMES[regime].color}b5`;
        ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, volumeBottom); ctx.stroke();
        ctx.restore();
      }
    });

    if (activeOverlays.has("ema")) {
      drawLineSeries(ctx, visible, "ema_9", left, step, priceY, "#A78BFA", 1.3);
      drawLineSeries(ctx, visible, "ema_21", left, step, priceY, "#9CA3AF", 1.2);
    }
    if (activeOverlays.has("vwap")) {
      drawLineSeries(ctx, visible, "vwap", left, step, priceY, "#F59E0B", 1.3, [4, 2]);
    }

    const labels = 5;
    ctx.fillStyle = "#71717A";
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let index = 0; index <= labels; index += 1) {
      const barIndex = Math.min(visible.length - 1, Math.floor(index * (visible.length - 1) / labels));
      const x = left + barIndex * step + step / 2;
      ctx.fillText(formatTimestamp(visible[barIndex].time, { date: true }), x, volumeBottom + 8);
    }
    ctx.fillStyle = "#71717A";
    ctx.textAlign = "left";
    ctx.fillText("VOL", left, volumeTop - 5);

    if (hoverIndex >= 0 && hoverIndex < visible.length) {
      const bar = visible[hoverIndex];
      const x = left + hoverIndex * step + step / 2;
      ctx.save();
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = "rgba(244, 244, 245, .45)";
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, volumeBottom); ctx.stroke();
      ctx.restore();
      showTooltip(bar, x, priceY(barSeriesValue(bar, "close")), width, height);
    } else {
      elements.tooltip.classList.remove("visible");
    }
    elements.resetChart.disabled = visibleCount >= bars.length && endOffset === 0;
  }

  function showTooltip(bar, x, y, width, height) {
    const tooltip = elements.tooltip;
    const o = barSeriesValue(bar, "open");
    const h = barSeriesValue(bar, "high");
    const l = barSeriesValue(bar, "low");
    const c = barSeriesValue(bar, "close");
    const rsiStr = Number.isFinite(bar.rsi) ? bar.rsi.toFixed(1) : "—";
    tooltip.innerHTML = `
      <div class="tooltip-time">${formatTimestamp(bar.time, { date: true })} ${tzShortCode()} · ${CHART_TYPE_LABELS[currentChartType]}</div>
      <div class="tooltip-grid">
        <span>O <b>${formatPrice(o)}</b></span><span>H <b>${formatPrice(h)}</b></span>
        <span>L <b>${formatPrice(l)}</b></span><span>C <b>${formatPrice(c)}</b></span>
        <span>VOL <b>${formatVolume(bar.volume)}</b></span><span>RSI <b>${rsiStr}</b></span>
      </div>`;
    tooltip.classList.add("visible");
    const tooltipWidth = tooltip.offsetWidth;
    const tooltipHeight = tooltip.offsetHeight;
    tooltip.style.left = `${Math.max(5, Math.min(width - tooltipWidth - 5, x + 12))}px`;
    tooltip.style.top = `${Math.max(5, Math.min(height - tooltipHeight - 5, y - tooltipHeight / 2))}px`;
  }

  function localPointer(event) {
    const rect = elements.chart.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top, width: rect.width };
  }

  function visibleBarCount() {
    if (!dashboard) return 0;
    return Math.min(visibleCount, dashboard.bars.length);
  }

  elements.chart.addEventListener("pointerdown", (event) => {
    if (!dashboard) return;
    const point = localPointer(event);
    pointerStart = { x: point.x, count: visibleBarCount(), offset: endOffset };
    elements.chart.setPointerCapture(event.pointerId);
  });
  elements.chart.addEventListener("pointermove", (event) => {
    if (!dashboard) return;
    const point = localPointer(event);
    if (pointerStart && (event.buttons & 1)) {
      const plotWidth = Math.max(1, point.width - 87);
      const shift = Math.round((pointerStart.x - point.x) / plotWidth * pointerStart.count);
      endOffset = Math.max(0, Math.min(dashboard.bars.length - 12, pointerStart.offset + shift));
      drawChart();
      return;
    }
    const plotLeft = 13;
    const plotWidth = Math.max(1, point.width - 87);
    const count = visibleBarCount();
    const localIndex = Math.floor((point.x - plotLeft) / plotWidth * count);
    hoverIndex = point.x >= plotLeft && point.x <= plotLeft + plotWidth
      ? Math.max(0, Math.min(count - 1, localIndex))
      : -1;
    drawChart();
  });
  elements.chart.addEventListener("pointerup", () => { pointerStart = null; });
  elements.chart.addEventListener("pointercancel", () => { pointerStart = null; });
  elements.chart.addEventListener("pointerleave", () => {
    if (!pointerStart) {
      hoverIndex = -1;
      drawChart();
    }
  });
  elements.chart.addEventListener("wheel", (event) => {
    if (!dashboard) return;
    event.preventDefault();
    visibleCount = Math.max(16, Math.min(dashboard.bars.length, Math.round(visibleCount * (event.deltaY > 0 ? 1.18 : 0.84))));
    endOffset = Math.min(endOffset, dashboard.bars.length - visibleCount);
    hoverIndex = -1;
    drawChart();
  }, { passive: false });

  elements.resetChart.addEventListener("click", () => {
    if (!dashboard) return;
    visibleCount = Math.min(100, dashboard.bars.length);
    endOffset = 0;
    hoverIndex = -1;
    drawChart();
  });

  function setChartType(nextType) {
    currentChartType = nextType;
    elements.chartType.value = nextType;
    document.querySelectorAll("#chartTypePills .seg-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.chartType === nextType);
    });
    if (dashboard) {
      $("chartHeading").textContent = `${dashboard.interval_label} ${CHART_TYPE_LABELS[currentChartType]}`;
      drawChart();
    }
  }

  document.querySelectorAll("#chartTypePills .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setChartType(btn.dataset.chartType));
  });
  elements.chartType.addEventListener("change", () => setChartType(elements.chartType.value));

  document.querySelectorAll(".overlay-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.overlay;
      if (activeOverlays.has(key)) activeOverlays.delete(key);
      else activeOverlays.add(key);
      btn.classList.toggle("active", activeOverlays.has(key));
      drawChart();
    });
  });

  document.querySelectorAll(".nav-item[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.querySelectorAll(".jump-tab[data-jump-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.jumpTab));
  });

  function connectWebSocket() {
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      return;
    }
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const sym = encodeURIComponent(elements.symbol.value);
    const interval = encodeURIComponent(elements.interval.value);
    const url = `${proto}//${window.location.host}/ws/dashboard?symbol=${sym}&interval=${interval}`;
    $("wsDot").className = "status-dot status-dot-neutral";
    $("wsStatus").textContent = "Connecting…";

    try {
      ws = new WebSocket(url);
    } catch (_err) {
      $("wsDot").className = "status-dot status-dot-error";
      $("wsStatus").textContent = "Unavailable";
      return;
    }

    ws.onopen = () => {
      $("wsDot").className = "status-dot";
      $("wsStatus").textContent = "Live stream active";
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "dashboard_update" && msg.data) {
          if (msg.data.symbol === elements.symbol.value && msg.data.interval === elements.interval.value) {
            dashboard = msg.data;
            renderDashboard(msg.data);
          }
        } else if (msg.type === "live_tick" && msg.tick && dashboard && msg.symbol === dashboard.symbol) {
          const tick = msg.tick;
          if (Number.isFinite(Number(tick.close)) && dashboard.bars.length) {
            const last = dashboard.bars[dashboard.bars.length - 1];
            last.close = Number(tick.close);
            last.high = Math.max(last.high, last.close);
            last.low = Math.min(last.low, last.close);
            if (dashboard.price) {
              dashboard.price.last = last.close;
              $("headerPrice").textContent = `${currencySymbol()}${formatPrice(last.close)}`;
            }
            drawChart();
          }
        }
      } catch (_err) {
        // Ignore malformed frame
      }
    };

    ws.onclose = () => {
      $("wsDot").className = "status-dot status-dot-warn";
      $("wsStatus").textContent = "Reconnecting…";
      if (wsReconnectTimer) clearTimeout(wsReconnectTimer);
      wsReconnectTimer = setTimeout(connectWebSocket, 5000);
    };

    ws.onerror = () => {
      $("wsDot").className = "status-dot status-dot-error";
      $("wsStatus").textContent = "Stream error";
    };
  }

  function pushWsSubscription(force = false) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({
        action: force ? "refresh" : "subscribe",
        symbol: elements.symbol.value,
        interval: elements.interval.value,
      }));
    }
  }

  function scheduleRefresh() {
    if (timer) clearInterval(timer);
    const seconds = Number(elements.refresh.value);
    if (seconds > 0) timer = setInterval(() => refreshData(false), seconds * 1000);
  }

  function resetChartAndLoad() {
    dashboard = null;
    visibleCount = 100;
    endOffset = 0;
    elements.chartWrap.hidden = true;
    elements.chartPlaceholder.hidden = false;
    elements.chartPlaceholder.innerHTML = `
      <div class="chart-skeleton" aria-hidden="true"></div>
      <strong>Loading ${escapeHtml(elements.symbol.value)} (${escapeHtml(elements.interval.value)})</strong>
      <span>Fetching validated OHLCV candles and regime classification.</span>`;
    pushWsSubscription(true);
    refreshData(true);
  }

  elements.marketFilter.addEventListener("change", () => {
    updateSymbolOptions();
    resetChartAndLoad();
  });
  elements.symbol.addEventListener("change", resetChartAndLoad);
  elements.interval.addEventListener("change", resetChartAndLoad);
  elements.refresh.addEventListener("change", scheduleRefresh);
  elements.refreshButton.addEventListener("click", () => refreshData(true));
  $("headerRefreshButton").addEventListener("click", () => refreshData(true));
  $("runBacktestBtn").addEventListener("click", runBacktestRequest);
  $("trainModelBtn").addEventListener("click", trainModelRequest);
  $("refreshStatusBtn").addEventListener("click", fetchSystemStatus);

  $("menuButton").addEventListener("click", () => $("controlPanel").classList.toggle("open"));
  document.addEventListener("pointerdown", (event) => {
    const panel = $("controlPanel");
    if (panel.classList.contains("open") && !panel.contains(event.target) && event.target !== $("menuButton")) {
      panel.classList.remove("open");
    }
  });

  window.addEventListener("resize", () => {
    requestAnimationFrame(drawChart);
    if (activeTab === "model-analytics" && lastBacktest) {
      requestAnimationFrame(() => drawEquityCurve(lastBacktest.equity_curve));
    }
  });
  if ("ResizeObserver" in window) {
    new ResizeObserver(() => requestAnimationFrame(drawChart)).observe(elements.chart);
  }

  const updateClock = () => {
    $("localTime").textContent = new Intl.DateTimeFormat(currentLocale(), {
      timeZone: currentTz(), hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
    }).format(new Date());
  };
  window.setInterval(updateClock, 1000);
  updateClock();
  scheduleRefresh();
  refreshData(false);
  connectWebSocket();
})();
