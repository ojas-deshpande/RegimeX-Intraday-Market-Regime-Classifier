(() => {
  "use strict";

  const REGIMES = [
    { name: "Trending", color: "#22d3ee" },
    { name: "Mean-Reverting / Chop", color: "#f5b942" },
    { name: "High-Volatility Breakout", color: "#fb4ca2" },
  ];
  const FEATURE_NAMES = {
    atr_compression: "ATR compression",
    opening_range_width: "Opening-range width",
    vwap_dispersion: "VWAP dispersion",
    variance_ratio: "Variance ratio",
    realized_vol_ratio: "Realized-volatility ratio",
    price_efficiency: "Price efficiency",
  };
  const $ = (id) => document.getElementById(id);
  const elements = {
    symbol: $("symbolSelect"),
    interval: $("intervalSelect"),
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
  let visibleCount = 100;
  let endOffset = 0;
  let pointerStart = null;
  let hoverIndex = -1;
  let lastRegime = null;
  let resizeObserver = null;

  const formatPrice = (value) => Number(value).toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  const formatVolume = (value) => Number(value).toLocaleString("en-IN", {
    maximumFractionDigits: 0,
  });
  const formatTimestamp = (value, options = {}) => new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    month: options.date ? "short" : undefined,
    day: options.date ? "2-digit" : undefined,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(value));

  function setStatus(state, message) {
    const dot = $("feedDot");
    const headerDot = $("headerDot");
    const status = $("feedStatus");
    const headerStatus = $("headerFeedStatus");
    const classes = {
      connected: "status-dot",
      connecting: "status-dot status-dot-neutral",
      stale: "status-dot status-dot-warn",
      disconnected: "status-dot status-dot-error",
    };
    dot.className = classes[state];
    headerDot.className = classes[state];
    status.textContent = message;
    headerStatus.textContent = state === "connected" ? "FEED CONNECTED" : state.toUpperCase();
    $("stateBanner").classList.toggle("error", state === "disconnected");
    if (state === "connecting") {
      $("stateBanner").hidden = false;
      $("stateBanner").textContent = "Connecting to the configured market-data feed…";
    } else if (state === "connected") {
      $("stateBanner").hidden = true;
    }
  }

  function showError(message) {
    setStatus("disconnected", "Unavailable");
    const banner = $("stateBanner");
    banner.hidden = false;
    banner.classList.add("error");
    banner.textContent = `${message} Check the data provider connection, then refresh.`;
    if (!dashboard) {
      elements.chartPlaceholder.innerHTML = `
        <strong>Market feed unavailable</strong>
        <span>${escapeHtml(message)}</span>
        <button class="button button-subtle" id="retryButton" type="button">Try again</button>`;
      $("retryButton").addEventListener("click", () => refreshData(true));
    }
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    })[character]);
  }

  async function refreshData(forceRefresh = false) {
    if (requestController) requestController.abort();
    const controller = new AbortController();
    requestController = controller;
    const selectedSymbol = elements.symbol.value;
    const selectedInterval = elements.interval.value;
    $("headerSymbol").textContent = selectedSymbol;
    $("headerInterval").textContent = selectedInterval.toUpperCase().replace("M", " MIN");
    $("lastUpdate").textContent = dashboard ? "UPDATING DATA" : "WAITING FOR DATA";
    setStatus("connecting", "Refreshing…");
    elements.refreshButton.disabled = true;
    elements.refreshButton.innerHTML = '<span aria-hidden="true">↻</span> Loading…';
    try {
      const response = await fetch(`/api/dashboard?symbol=${encodeURIComponent(selectedSymbol)}&interval=${encodeURIComponent(selectedInterval)}${forceRefresh ? "&force_refresh=true" : ""}`, {
        signal: controller.signal,
        cache: "no-store",
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || `Feed request failed (${response.status}).`);
      if (elements.symbol.value !== selectedSymbol || elements.interval.value !== selectedInterval) return;
      dashboard = payload;
      renderDashboard(payload);
      setStatus("connected", "Connected");
      if (!payload.regime) {
        const banner = $("stateBanner");
        banner.hidden = false;
        banner.classList.remove("error");
        banner.textContent = `Feed connected; classification unavailable. ${payload.classification_error}`;
      }
      $("lastUpdate").textContent = `UPDATED ${new Intl.DateTimeFormat("en-IN", {
        timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
      }).format(new Date(payload.generated_at))} IST`;
    } catch (error) {
      if (error.name !== "AbortError") {
        if (dashboard) {
          setStatus("stale", "Stale data");
          $("lastUpdate").textContent = "UPDATE FAILED · SHOWING LAST DATA";
          const banner = $("stateBanner");
          banner.hidden = false;
          banner.classList.remove("error");
          banner.textContent = `${error.message} Showing the last successful market snapshot.`;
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
    $("headerInterval").textContent = data.interval.toUpperCase().replace("M", " MIN");
    $("engineInterval").textContent = data.interval.toUpperCase();
    $("chartHeading").textContent = `${data.interval_label} candles`;
    $("priceChart").setAttribute(
      "aria-label",
      `Interactive candlestick and volume chart for ${data.interval_label} market data`,
    );
    $("regimeName").textContent = data.regime ? data.regime.name : "Not classified";
    $("confidenceCaption").textContent = data.regime
      ? `${data.model.available ? "MODEL" : "HEURISTIC"} CONFIDENCE · ${(data.regime.confidence * 100).toFixed(1)}%`
      : "Classification unavailable";
    $("regimeCard").style.setProperty("--regime-color", data.regime ? REGIMES[data.regime.id].color : "#8290a4");
    if (data.regime && lastRegime !== null && lastRegime !== data.regime.id) {
      const card = $("regimeCard");
      card.classList.remove("changed");
      requestAnimationFrame(() => card.classList.add("changed"));
    }
    lastRegime = data.regime ? data.regime.id : null;
    renderProbabilities(data.regime ? data.regime.probabilities : null);
    $("atrValue").textContent = Number.isFinite(data.features.atr_compression)
      ? `${data.features.atr_compression.toFixed(2)}×` : "—";
    $("volatilityValue").textContent = Number.isFinite(data.features.volatility_score)
      ? data.features.volatility_score.toFixed(2) : "—";
    $("barTime").textContent = formatTimestamp(data.latest_timestamp, { date: true });
    $("barCount").textContent = `${data.bar_count} BARS · ${data.interval.toUpperCase()}`;
    $("modelConfidence").textContent = data.regime ? `${(data.regime.confidence * 100).toFixed(1)}%` : "—";
    $("modelDot").className = data.model.available ? "status-dot" : "status-dot status-dot-warn";
    $("modelStatus").textContent = data.model.available
      ? `${data.model.name} · online`
      : data.model.detail;
    $("footerModelState").textContent = data.model.available
      ? `TRAINED MODEL ONLINE · ${data.interval.toUpperCase()}`
      : data.model.detail.toUpperCase();
    renderInsights(data);
    renderHistory(data.history);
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
        <span>${["Trend", "Mean-reverting", "Breakout"][index]}</span>
        <span class="probability-track"><span class="probability-fill" style="display:block;width:${Math.max(0, Math.min(100, value * 100))}%;background:${REGIMES[index].color}"></span></span>
        <span class="probability-percent">${(value * 100).toFixed(0)}%</span>
      </div>`).join("");
  }

  function renderInsights(data) {
    const host = $("insightContent");
    if (!data.regime) {
      host.innerHTML = `<div class="insight-empty">${escapeHtml(data.classification_error || "No classification is available for this market snapshot.")}</div>`;
      return;
    }
    if (!data.feature_importance) {
      const drivers = data.regime.id === 0
        ? ["price_efficiency", "variance_ratio", "realized_vol_ratio"]
        : data.regime.id === 1
          ? ["variance_ratio", "atr_compression", "vwap_dispersion"]
          : ["realized_vol_ratio", "atr_compression", "price_efficiency"];
      host.innerHTML = `
        <div class="insight-layout">
          <div><div class="importance-heading">FEATURE IMPORTANCE</div><div class="insight-empty">Learned importance is unavailable for this interval.</div></div>
          <div><div class="drivers-heading">HEURISTIC INPUTS</div><div class="drivers-list">${drivers.map((name, index) => `
            <div class="driver-item"><span class="driver-rank">${index + 1}</span>${FEATURE_NAMES[name]}</div>`).join("")}</div></div>
        </div>
        <div class="fallback-note">Heuristic classification: ${escapeHtml(data.model.detail)} Labels use feature thresholds, and confidence is a heuristic score rather than a trained-model probability.${data.interval === "5m" && !data.model.trained_model_available ? " Run python train.py to train the five-minute model." : ""}</div>`;
      return;
    }

    const sorted = [...data.feature_importance].sort((a, b) => b.value - a.value);
    const max = Math.max(...sorted.map((item) => item.value), 0.0001);
    host.innerHTML = `
      <div class="insight-layout">
        <div><div class="importance-heading">FEATURE IMPORTANCE</div><div class="importance-list">${sorted.map((item) => `
          <div class="importance-row">
            <span>${FEATURE_NAMES[item.name] || escapeHtml(item.name)}</span>
            <span class="importance-track"><span class="importance-fill" style="display:block;width:${item.value / max * 100}%"></span></span>
            <span class="importance-value">${(item.value * 100).toFixed(1)}%</span>
          </div>`).join("")}</div></div>
        <div><div class="drivers-heading">TOP DRIVERS</div><div class="drivers-list">${sorted.slice(0, 3).map((item, index) => `
          <div class="driver-item"><span class="driver-rank">${index + 1}</span>${FEATURE_NAMES[item.name] || escapeHtml(item.name)}</div>`).join("")}</div></div>
      </div>`;
  }

  function renderHistory(history) {
    const body = $("historyBody");
    if (!history.length) {
      body.innerHTML = '<tr><td class="table-empty" colspan="4">No regime transitions in the visible window.</td></tr>';
      return;
    }
    body.innerHTML = [...history].reverse().map((entry) => `
      <tr>
        <td>${formatTimestamp(entry.time, { date: true })}</td>
        <td><span class="history-regime"><i class="history-marker" style="background:${REGIMES[entry.regime_id].color}"></i>${REGIMES[entry.regime_id].name}</span></td>
        <td>${entry.duration_minutes ? `${entry.duration_minutes}m` : "—"}</td>
        <td class="align-right">${(entry.confidence * 100).toFixed(0)}%</td>
      </tr>`).join("");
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

  function drawChart() {
    if (!dashboard || elements.chartWrap.hidden) return;
    const { ctx, width, height } = chartBounds();
    const bars = dashboard.bars;
    const count = Math.min(visibleCount, bars.length);
    const end = Math.max(1, bars.length - endOffset);
    const start = Math.max(0, end - count);
    const visible = bars.slice(start, end);
    if (!visible.length) return;

    const left = 13;
    const right = 69;
    const top = 14;
    const priceBottom = height * 0.72;
    const volumeTop = height * 0.79;
    const volumeBottom = height - 31;
    const plotWidth = Math.max(20, width - left - right);
    const plotHeight = priceBottom - top;
    const lows = visible.map((bar) => bar.low);
    const highs = visible.map((bar) => bar.high);
    const minPrice = Math.min(...lows);
    const maxPrice = Math.max(...highs);
    const range = maxPrice - minPrice || Math.abs(maxPrice) * .001 || 1;
    const padding = range * .08;
    const low = minPrice - padding;
    const high = maxPrice + padding;
    const priceY = (value) => top + (high - value) / (high - low) * plotHeight;
    const maxVolume = Math.max(...visible.map((bar) => bar.volume), 1);
    const step = plotWidth / visible.length;
    const bodyWidth = Math.max(1, Math.min(9, step * .62));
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

    const transitions = new Map((dashboard.history || []).map((item) => [new Date(item.time).getTime(), item.regime_id]));
    visible.forEach((bar, index) => {
      const x = left + index * step + step / 2;
      const up = bar.close >= bar.open;
      const color = up ? "#42cfa4" : "#f06f7c";
      const openY = priceY(bar.open);
      const closeY = priceY(bar.close);
      ctx.strokeStyle = color;
      ctx.fillStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, priceY(bar.high)); ctx.lineTo(x, priceY(bar.low)); ctx.stroke();
      const candleTop = Math.min(openY, closeY);
      const candleHeight = Math.max(1, Math.abs(openY - closeY));
      ctx.fillRect(x - bodyWidth / 2, candleTop, bodyWidth, candleHeight);

      const volumeHeight = Math.max(1, bar.volume / maxVolume * maxVolumeHeight);
      ctx.globalAlpha = .5;
      ctx.fillRect(x - bodyWidth / 2, volumeBottom - volumeHeight, bodyWidth, volumeHeight);
      ctx.globalAlpha = 1;

      const regime = transitions.get(new Date(bar.time).getTime());
      if (regime !== undefined) {
        ctx.save();
        ctx.setLineDash([2, 4]);
        ctx.strokeStyle = `${REGIMES[regime].color}a0`;
        ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, volumeBottom); ctx.stroke();
        ctx.restore();
      }
    });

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
      showTooltip(bar, x, priceY(bar.close), width, height);
    } else {
      elements.tooltip.classList.remove("visible");
    }
    elements.resetChart.disabled = visibleCount >= bars.length && endOffset === 0;
  }

  function showTooltip(bar, x, y, width, height) {
    const tooltip = elements.tooltip;
    tooltip.innerHTML = `
      <div class="tooltip-time">${formatTimestamp(bar.time, { date: true })} IST</div>
      <div class="tooltip-grid">
        <span>O <b>${formatPrice(bar.open)}</b></span><span>H <b>${formatPrice(bar.high)}</b></span>
        <span>L <b>${formatPrice(bar.low)}</b></span><span>C <b>${formatPrice(bar.close)}</b></span>
        <span>VOL <b>${formatVolume(bar.volume)}</b></span>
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
      const plotWidth = Math.max(1, point.width - 82);
      const shift = Math.round((pointerStart.x - point.x) / plotWidth * pointerStart.count);
      endOffset = Math.max(0, Math.min(dashboard.bars.length - 12, pointerStart.offset + shift));
      drawChart();
      return;
    }
    const plotLeft = 13;
    const plotWidth = Math.max(1, point.width - 82);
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
    visibleCount = Math.max(16, Math.min(dashboard.bars.length, Math.round(visibleCount * (event.deltaY > 0 ? 1.18 : .84))));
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

  function scheduleRefresh() {
    if (timer) clearInterval(timer);
    const seconds = Number(elements.refresh.value);
    if (seconds > 0) timer = setInterval(refreshData, seconds * 1000);
  }

  elements.refreshButton.addEventListener("click", () => refreshData(true));
  $("headerRefreshButton").addEventListener("click", () => refreshData(true));
  elements.symbol.addEventListener("change", () => {
    dashboard = null;
    visibleCount = 100;
    endOffset = 0;
    lastRegime = null;
    elements.chartWrap.hidden = true;
    elements.chartPlaceholder.hidden = false;
    elements.chartPlaceholder.innerHTML = `
      <div class="chart-skeleton" aria-hidden="true"></div>
      <strong>Loading ${escapeHtml(elements.symbol.value)}</strong>
      <span>Requesting recent five-minute market data.</span>`;
    refreshData(true);
  });
  elements.interval.addEventListener("change", () => {
    dashboard = null;
    visibleCount = 100;
    endOffset = 0;
    lastRegime = null;
    elements.chartWrap.hidden = true;
    elements.chartPlaceholder.hidden = false;
    elements.chartPlaceholder.innerHTML = `
      <div class="chart-skeleton" aria-hidden="true"></div>
      <strong>Loading ${escapeHtml(elements.interval.options[elements.interval.selectedIndex].text)}</strong>
      <span>Requesting market data at the selected interval.</span>`;
    refreshData(true);
  });
  elements.refresh.addEventListener("change", scheduleRefresh);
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
    resizeObserver = new ResizeObserver(() => requestAnimationFrame(drawChart));
    resizeObserver.observe(elements.chart);
  }
  window.setInterval(() => {
    $("localTime").textContent = new Intl.DateTimeFormat("en-IN", {
      timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
    }).format(new Date());
  }, 1000);
  $("localTime").textContent = new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
  }).format(new Date());
  scheduleRefresh();
  refreshData();
})();
