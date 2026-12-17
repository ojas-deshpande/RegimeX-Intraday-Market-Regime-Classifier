"""Vectorized intraday OHLCV feature engineering for RegimeX."""
from __future__ import annotations

import numpy as np
import pandas as pd


def _normalise_columns(frame: pd.DataFrame) -> pd.DataFrame:
    data = frame.copy()
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    data.columns = [str(c).strip().lower().replace(" ", "_") for c in data.columns]
    aliases = {"adj_close": "close", "vol": "volume"}
    data = data.rename(columns=aliases)
    required = {"open", "high", "low", "close", "volume"}
    missing = required.difference(data.columns)
    if missing:
        raise ValueError(f"OHLCV data is missing columns: {', '.join(sorted(missing))}")
    data = data.loc[:, ["open", "high", "low", "close", "volume"]]
    for col in data.columns:
        data[col] = pd.to_numeric(data[col], errors="coerce")
    return data.dropna(subset=["open", "high", "low", "close"]).sort_index()


def engineer_features(ohlcv: pd.DataFrame, interval: str = "5m") -> pd.DataFrame:
    """Return aligned feature columns plus useful intermediate indicators.

    Opening range covers the first 30 minutes of each session. Features use
    only present and past observations, so the latest row is safe for inference.
    """
    d = _normalise_columns(ohlcv)
    close, high, low, volume = d.close, d.high, d.low, d.volume.clip(lower=0)
    prev_close = close.shift(1)
    true_range = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = true_range.rolling(14, min_periods=5).mean()
    atr_long = true_range.rolling(60, min_periods=20).mean()
    d["atr"] = atr
    d["atr_compression"] = (atr / atr_long.replace(0, np.nan)).clip(0, 5)

    session = pd.Series(d.index.date, index=d.index)
    if interval.endswith("m"):
        bar_seconds = int(interval[:-1]) * 60
    elif interval.endswith("s"):
        bar_seconds = int(interval[:-1])
    else:
        raise ValueError(f"Unsupported bar interval: {interval}")
    opening_range_bars = max(1, int(np.ceil(30 * 60 / bar_seconds)))
    first_bars = session.groupby(session).cumcount() < opening_range_bars
    initial = d.loc[first_bars, ["high", "low"]].assign(_session=session.loc[first_bars])
    opening_range = initial.groupby("_session").agg(_high=("high", "max"), _low=("low", "min"))
    opening_range = opening_range._high - opening_range._low
    # Map the session's completed initial range onto every bar in that session.
    range_map = dict(zip(opening_range.index, opening_range.values))
    d["opening_range_width"] = session.map(range_map).to_numpy() / close.replace(0, np.nan).to_numpy()

    typical = (high + low + close) / 3
    day_key = pd.Series(d.index.date, index=d.index)
    pv = typical * volume
    cum_v = volume.groupby(day_key).cumsum().replace(0, np.nan)
    vwap = pv.groupby(day_key).cumsum() / cum_v
    d["vwap_dispersion"] = ((close - vwap).abs() / atr.replace(0, np.nan)).clip(0, 20)

    returns = close.pct_change()
    # Variance ratio at a 6-bar horizon; below one often indicates reversion.
    one_var = returns.rolling(60, min_periods=25).var()
    six_return = close.pct_change(6)
    six_var = six_return.rolling(60, min_periods=25).var()
    d["variance_ratio"] = (six_var / (6 * one_var).replace(0, np.nan)).clip(0, 5)
    rv_short = returns.rolling(12, min_periods=6).std() * np.sqrt(12)
    rv_long = returns.rolling(60, min_periods=20).std() * np.sqrt(60)
    d["realized_vol_ratio"] = (rv_short / rv_long.replace(0, np.nan)).clip(0, 8)
    net_move = (close - close.shift(12)).abs()
    path = close.diff().abs().rolling(12, min_periods=8).sum()
    d["price_efficiency"] = (net_move / path.replace(0, np.nan)).clip(0, 1)
    d["returns"] = returns
    d["volatility_score"] = d.realized_vol_ratio * d.atr_compression
    return d.replace([np.inf, -np.inf], np.nan)


def feature_matrix(ohlcv: pd.DataFrame) -> pd.DataFrame:
    """Clean model matrix, preserving the source index for chart alignment."""
    from config import FEATURES
    f = engineer_features(ohlcv)[FEATURES]
    return f.replace([np.inf, -np.inf], np.nan).dropna()
