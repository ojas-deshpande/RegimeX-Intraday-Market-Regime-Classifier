(() => {
  "use strict";

  const REGIMES = [
    { name: "Bullish", short: "Bullish", color: "#4bd4a2" },
    { name: "Bearish", short: "Bearish", color: "#f06f7c" },
    { name: "Sideways", short: "Sideways", color: "#f5b942" },
    { name: "High Volatility", short: "High Vol", color: "#fb4ca2" },
  ];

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
  };

  let dashboard = null;
  let timer = null;
  let requestController = null;
  let ws = null;
  let wsReconnectTimer = null;
  let visibleCount = 100;
  let endOffset = 0;
  let pointerStart = null;
  let hoverIndex = -1;
  let lastRegime = null;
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
    if (available.includes(prev)) {
      elements.symbol.value = prev;
    } else if (available.length) {
      elements.symbol.value = available[0];
    }
  }

  function setDataStatusPill(status, providerName, isMarketOpen) {
    const pill = $("dataStatusPill");
    const dot = $("feedDot");
    const feedStatus = $("feedStatus");
    const normalized = (status || "unavailable").toLowerCase();
    pill.className = `data-status-pill ${normalized}`;
    const openLabel = isMarketOpen === true ? "OPEN" : (isMarketOpen === false ? "CLOSED" : "");
    const statusLabel = normalized.toUpperCase();
    pill.textContent = providerName ? `${statusLabel} · ${providerName.toUpperCase()}${openLabel ? ` · ${openLabel}` : ""}` : statusLabel;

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

    // Header price & change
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

    // Data status & banner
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

    // Regime card
    $("regimeName").textContent = data.regime ? data.regime.name : "Not classified";
    $("confidenceCaption").textContent = data.regime
      ? `${data.model.available ? "RANDOM FOREST" : "HEURISTIC"} CONFIDENCE · ${(data.regime.confidence * 100).toFixed(1)}%`
      : "Classification unavailable";
    const activeColor = data.regime ? REGIMES[data.regime.id].color : "#8290a4";
    $("regimeCard").style.setProperty("--regime-color", activeColor);
    if (data.regime && lastRegime !== null && lastRegime !== data.regime.id) {
      const card = $("regimeCard");
      card.classList.remove("changed");
      requestAnimationFrame(() => card.classList.add("changed"));
    }
    lastRegime = data.regime ? data.regime.id : null;

    renderProbabilities(data.regime ? data.regime.probabilities : null);

    // Metric cards
    const vol = data.volatility || {};
    $("atrValue").textContent = Number.isFinite(vol.atr_compression) ? `${vol.atr_compression.toFixed(2)}×` : "—";
    $("atrSubCaption").textContent = Number.isFinite(vol.realized_vol_ratio)
      ? `RV RATIO ${vol.realized_vol_ratio.toFixed(2)}× · 14/60 ATR`
      : "14-BAR / 60-BAR ATR";
    $("volatilityValue").textContent = Number.isFinite(vol.score) ? vol.score.toFixed(2) : "—";
    $("volatilityState").textContent = `STATE · ${(vol.state || "—").toUpperCase()}`;
    $("barTime").textContent = formatTimestamp(data.latest_timestamp, { date: true });
    $("barCount").textContent = `${data.bar_count} BARS · ${data.interval.toUpperCase()} (${tzShortCode()})`;

    // Model status
    $("modelConfidence").textContent = data.regime ? `${(data.regime.confidence * 100).toFixed(1)}%` : "—";
    $("modelDot").className = data.model.available ? "status-dot" : "status-dot status-dot-warn";
    $("modelStatus").textContent = data.model.available ? `${data.model.name} · online` : data.model.detail;
    $("footerModelState").textContent = data.model.available
      ? `${data.model.name.toUpperCase()} · ${data.interval.toUpperCase()}`
      : data.model.detail.toUpperCase();

    renderIndicators(data);
    renderInsights(data);
    renderHistory(data.history || []);
    renderPerformance(data);

    elements.chartPlaceholder.hidden = true;
    elements.chartWrap.hidden = false;
    elements.resetChart.disabled = false;
    drawChart();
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

  function renderInsights(data) {
    const host = $("insightContent");
    if (!data.regime) {
      host.innerHTML = `<div class="insight-empty">${escapeHtml(data.classification_error || "No classification available.")}</div>`;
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

      host.innerHTML = `
        <div class="insight-layout">
          <div>
            <div class="importance-heading">FEATURE IMPORTANCE</div>
            <div class="insight-empty">Trained 4-regime model not loaded; showing heuristic inputs. Click "Train model" to fit Random Forest + TreeSHAP.</div>
          </div>
          <div>
            <div class="drivers-heading">HEURISTIC DRIVERS</div>
            <div class="drivers-list">${drivers.map((name, i) => `
              <div class="driver-item"><span class="driver-rank">${i + 1}</span>${FEATURE_NAMES[name] || name}</div>`).join("")}
            </div>
          </div>
        </div>
        <div class="fallback-note">Heuristic mode: ${escapeHtml(data.model.detail)}</div>`;
      return;
    }

    const sortedImp = [...data.feature_importance].sort((a, b) => b.value - a.value).slice(0, 7);
    const maxImp = Math.max(...sortedImp.map((i) => i.value), 0.0001);

    let shapHtml = '<div class="insight-empty">SHAP breakdown unavailable.</div>';
    if (data.shap && Array.isArray(data.shap.contributions)) {
      const contribs = data.shap.contributions.slice(0, 7);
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
        <div style="margin-top:8px;color:#6e7e94;font-size:8px;font-family:var(--mono);">
          Base: ${(data.shap.base_value * 100).toFixed(1)}% → Pred: ${(data.shap.predicted_probability * 100).toFixed(1)}% (${escapeHtml(data.shap.predicted_regime_name)})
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

  function renderHistory(history) {
    const body = $("historyBody");
    if (!history.length) {
      body.innerHTML = '<tr><td class="table-empty" colspan="5">No persisted regime transitions yet for this symbol.</td></tr>';
      return;
    }
    body.innerHTML = [...history].reverse().map((entry) => {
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
  }

  function renderPerformance(data) {
    const host = $("performanceContent");
    const perf = data.model_performance;
    const tagEl = $("modelVersionTag");
    if (!perf || !perf.metrics) {
      tagEl.textContent = "HEURISTIC / NO SAVED VERSION";
      host.innerHTML = `
        <div class="insight-empty">No 4-regime trained model metrics stored yet. Click <strong>Train model</strong> above (or run <code>python train.py</code>) to evaluate chronological holdout metrics and log a model version in SQLite.</div>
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
        <span class="provider-pill ok">Trained On: ${escapeHtml(perf.trained_symbol || "—")} (${escapeHtml(perf.interval || "—")})</span>
        <span class="provider-pill">Feed: ${escapeHtml((data.provider?.name || "—").toUpperCase())}</span>
        <span class="provider-pill">Latency: ${data.provider?.latency_ms ?? "—"} ms</span>
      </div>`;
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
      btn.textContent = "Train model";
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
    if (!dashboard || elements.chartWrap.hidden) return;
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
    ctx.fillStyle = "#0e131b";
    ctx.fillRect(0, 0, width, height);

    const activeColor = dashboard.regime ? REGIMES[dashboard.regime.id].color : "#8290a4";
    ctx.fillStyle = `${activeColor}08`;
    ctx.fillRect(left, top, plotWidth, priceBottom - top);

    ctx.font = "9px 'DM Mono', monospace";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let line = 0; line <= 4; line += 1) {
      const y = top + plotHeight * line / 4;
      const value = high - (high - low) * line / 4;
      ctx.strokeStyle = "rgba(151, 165, 185, .09)";
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(width - right + 5, y); ctx.stroke();
      ctx.fillStyle = "#8290a4";
      ctx.fillText(formatPrice(value), width - 8, y);
    }

    const maxVolumeHeight = volumeBottom - volumeTop;
    ctx.strokeStyle = "rgba(151, 165, 185, .11)";
    ctx.beginPath(); ctx.moveTo(left, volumeTop - 8); ctx.lineTo(width - right + 5, volumeTop - 8); ctx.stroke();

    // Bollinger Bands fill + lines (behind bars)
    if (activeOverlays.has("bb")) {
      drawLineSeries(ctx, visible, "bb_upper", left, step, priceY, "rgba(148, 163, 184, 0.45)", 1, [3, 3]);
      drawLineSeries(ctx, visible, "bb_middle", left, step, priceY, "rgba(148, 163, 184, 0.3)", 1);
      drawLineSeries(ctx, visible, "bb_lower", left, step, priceY, "rgba(148, 163, 184, 0.45)", 1, [3, 3]);
    }

    const transitions = new Map((dashboard.history || []).map((item) => [new Date(item.time).getTime(), item.regime_id]));

    // Area chart mode
    if (currentChartType === "area") {
      ctx.save();
      const grad = ctx.createLinearGradient(0, top, 0, priceBottom);
      grad.addColorStop(0, `${activeColor}45`);
      grad.addColorStop(1, `${activeColor}02`);
      ctx.beginPath();
      visible.forEach((bar, i) => {
        const x = left + i * step + step / 2;
        const y = priceY(bar.close);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.lineWidth = 2;
      ctx.strokeStyle = activeColor;
      ctx.stroke();

      const lastX = left + (visible.length - 1) * step + step / 2;
      const firstX = left + step / 2;
      ctx.lineTo(lastX, priceBottom);
      ctx.lineTo(firstX, priceBottom);
      ctx.closePath();
      ctx.fillStyle = grad;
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
      const color = up ? "#42cfa4" : "#f06f7c";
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

      // Volume bars
      const volumeHeight = Math.max(1, (bar.volume || 0) / maxVolume * maxVolumeHeight);
      ctx.globalAlpha = 0.45;
      ctx.fillRect(x - bodyWidth / 2, volumeBottom - volumeHeight, bodyWidth, volumeHeight);
      ctx.globalAlpha = 1;

      // Transition markers
      const regime = transitions.get(new Date(bar.time).getTime());
      if (regime !== undefined && REGIMES[regime]) {
        ctx.save();
        ctx.setLineDash([2, 4]);
        ctx.strokeStyle = `${REGIMES[regime].color}b0`;
        ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, volumeBottom); ctx.stroke();
        ctx.restore();
      }
    });

    if (activeOverlays.has("ema")) {
      drawLineSeries(ctx, visible, "ema_9", left, step, priceY, "#22d3ee", 1.25);
      drawLineSeries(ctx, visible, "ema_21", left, step, priceY, "#f5b942", 1.25);
    }
    if (activeOverlays.has("vwap")) {
      drawLineSeries(ctx, visible, "vwap", left, step, priceY, "#fb4ca2", 1.3, [4, 2]);
    }

    const labels = 5;
    ctx.fillStyle = "#69778b";
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let index = 0; index <= labels; index += 1) {
      const barIndex = Math.min(visible.length - 1, Math.floor(index * (visible.length - 1) / labels));
      const x = left + barIndex * step + step / 2;
      ctx.fillText(formatTimestamp(visible[barIndex].time, { date: true }), x, volumeBottom + 8);
    }
    ctx.fillStyle = "#748297";
    ctx.textAlign = "left";
    ctx.fillText("VOL", left, volumeTop - 5);

    if (hoverIndex >= 0 && hoverIndex < visible.length) {
      const bar = visible[hoverIndex];
      const x = left + hoverIndex * step + step / 2;
      ctx.save();
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = "rgba(211, 221, 235, .55)";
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
    lastRegime = null;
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

  $("settingsButton").addEventListener("click", () => {
    const panel = $("controlPanel");
    panel.classList.toggle("open");
    if (panel.classList.contains("open")) elements.symbol.focus();
  });
  $("menuButton").addEventListener("click", () => $("controlPanel").classList.toggle("open"));
  document.addEventListener("pointerdown", (event) => {
    const panel = $("controlPanel");
    if (panel.classList.contains("open") && !panel.contains(event.target) &&
      event.target !== $("menuButton") && event.target !== $("settingsButton")) {
      panel.classList.remove("open");
    }
  });

  window.addEventListener("resize", () => requestAnimationFrame(drawChart));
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
