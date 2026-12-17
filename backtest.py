"""Chronological regime backtesting and historical market regime analysis."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score

from config import INTERVAL_SECONDS, REGIME_NAMES
from features import engineer_features
from ml_engine import build_proxy_targets, classify_regimes, load_model_bundle


def _bars_per_year(interval: str, market: str) -> float:
    sec = INTERVAL_SECONDS.get(interval, 300)
    if sec >= 86400:
        return 252.0
    session_seconds = (6.25 * 3600) if market == "IN" else (6.5 * 3600)
    bars_per_day = max(1.0, session_seconds / sec)
    return 252.0 * bars_per_day


def _max_drawdown(equity: pd.Series) -> float:
    if equity.empty:
        return 0.0
    peak = equity.cummax()
    dd = (equity - peak) / peak.replace(0, np.nan)
    return float(abs(dd.min())) if not dd.isna().all() else 0.0


def run_backtest(
    ohlcv: pd.DataFrame,
    symbol: str,
    interval: str = "5m",
    market: str = "IN",
    market_tz: str = "Asia/Kolkata",
    cost_bps: float = 2.0,
    long_only: bool = False,
) -> dict[str, Any]:
    """Run strictly causal chronological backtest on historical OHLCV bars."""
    frame = engineer_features(ohlcv, interval=interval, market_tz=market_tz)
    model, _meta, _msg = load_model_bundle()
    probs, is_fallback, _ = classify_regimes(frame, model=model)
    valid_probs = probs.dropna()

    if len(valid_probs) < 10:
        raise ValueError("Insufficient valid classified bars to run chronological backtest (need at least 10).")

    aligned = frame.loc[valid_probs.index].copy()
    regimes = valid_probs.idxmax(axis=1).astype(int)
    aligned["regime_id"] = regimes

    # Causal position at t applied to return from t to t+1 (shift(1) on position!)
    slope = aligned["ema_trend_slope"].fillna(0.0)
    raw_pos = np.where(
        regimes == 0,
        1.0,
        np.where(
            regimes == 1,
            0.0 if long_only else -0.75,
            np.where(
                regimes == 2,
                0.0,
                np.where(slope >= 0, 0.25, 0.0 if long_only else -0.25),
            ),
        ),
    )
    pos_series = pd.Series(raw_pos, index=aligned.index)
    exec_pos = pos_series.shift(1).fillna(0.0)
    bar_ret = aligned["close"].pct_change().fillna(0.0)

    turnover = exec_pos.diff().abs().fillna(0.0)
    cost = turnover * (cost_bps / 10000.0)
    strat_ret = exec_pos * bar_ret - cost

    strat_equity = (1.0 + strat_ret).cumprod()
    bh_equity = (1.0 + bar_ret).cumprod()

    ann_factor = _bars_per_year(interval, market)
    strat_std = float(strat_ret.std(ddof=0))
    bh_std = float(bar_ret.std(ddof=0))
    strat_sharpe = float((strat_ret.mean() / strat_std) * np.sqrt(ann_factor)) if strat_std > 1e-12 else 0.0
    bh_sharpe = float((bar_ret.mean() / bh_std) * np.sqrt(ann_factor)) if bh_std > 1e-12 else 0.0

    active_bars = exec_pos != 0
    win_rate = float((strat_ret[active_bars] > 0).mean()) if active_bars.any() else 0.0
    trades = int((turnover > 0).sum())

    # Regime distribution & per-regime forward bar attribution
    regime_stats = []
    next_ret = bar_ret.shift(-1).fillna(0.0)
    for reg_id, name in enumerate(REGIME_NAMES):
        mask = regimes == reg_id
        count = int(mask.sum())
        regime_stats.append({
            "regime_id": reg_id,
            "name": name,
            "bar_count": count,
            "share_pct": round(100.0 * count / len(regimes), 2),
            "avg_next_bar_return_bps": round(float(next_ret[mask].mean() * 10000.0), 2) if count > 0 else 0.0,
            "avg_volatility_score": round(float(aligned.loc[mask, "volatility_score"].mean()), 3) if count > 0 else None,
        })

    # Target alignment evaluation on rows with valid forward proxy targets
    proxy_y = build_proxy_targets(aligned)
    eval_mask = proxy_y.notna()
    eval_accuracy = None
    eval_f1 = None
    if eval_mask.sum() >= 15:
        y_true = proxy_y[eval_mask].astype(int)
        y_pred = regimes[eval_mask].astype(int)
        eval_accuracy = round(float(accuracy_score(y_true, y_pred)), 4)
        eval_f1 = round(float(f1_score(y_true, y_pred, average="weighted", zero_division=0)), 4)

    # Downsample equity curve cleanly to <= 180 points for UI rendering
    step = max(1, len(aligned) // 180)
    curve_idx = aligned.index[::step]
    if aligned.index[-1] not in curve_idx:
        curve_idx = curve_idx.append(pd.DatetimeIndex([aligned.index[-1]]))
    equity_curve = [
        {
            "time": pd.Timestamp(ts).isoformat(),
            "strategy": round(float(strat_equity.loc[ts]), 5),
            "benchmark": round(float(bh_equity.loc[ts]), 5),
            "regime_id": int(regimes.loc[ts]),
        }
        for ts in curve_idx
    ]

    return {
        "symbol": symbol,
        "interval": interval,
        "is_fallback_classifier": is_fallback,
        "bars_analyzed": int(len(aligned)),
        "start_time": pd.Timestamp(aligned.index[0]).isoformat(),
        "end_time": pd.Timestamp(aligned.index[-1]).isoformat(),
        "cost_bps": cost_bps,
        "long_only": long_only,
        "strategy_return_pct": round((float(strat_equity.iloc[-1]) - 1.0) * 100.0, 2),
        "benchmark_return_pct": round((float(bh_equity.iloc[-1]) - 1.0) * 100.0, 2),
        "strategy_sharpe": round(strat_sharpe, 3),
        "benchmark_sharpe": round(bh_sharpe, 3),
        "strategy_max_drawdown_pct": round(_max_drawdown(strat_equity) * 100.0, 2),
        "benchmark_max_drawdown_pct": round(_max_drawdown(bh_equity) * 100.0, 2),
        "win_rate_pct": round(win_rate * 100.0, 2),
        "trade_count": trades,
        "proxy_alignment_accuracy": eval_accuracy,
        "proxy_alignment_f1": eval_f1,
        "regime_breakdown": regime_stats,
        "equity_curve": equity_curve,
    }
