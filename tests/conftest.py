"""Shared fixtures and deterministic mock OHLCV generators for RegimeX tests."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import app as regimex_app
import database


def make_synthetic_ohlcv(
    n_bars: int = 360,
    freq: str = "5min",
    start: str = "2026-10-01 09:15:00+05:30",
    seed: int = 42,
    zero_volume: bool = False,
) -> pd.DataFrame:
    """Create multi-regime OHLCV bars (bullish, bearish, sideways, high-vol) for tests."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start=start, periods=n_bars, freq=freq)

    # Craft 4 distinct market phases so all 4 regimes occur naturally in tests
    quarter = n_bars // 4
    drifts = np.zeros(n_bars)
    vols = np.full(n_bars, 0.0012)

    drifts[:quarter] = 0.0016                      # Bullish drift
    drifts[quarter : 2 * quarter] = -0.0016        # Bearish drift
    drifts[2 * quarter : 3 * quarter] = 0.00005    # Sideways
    vols[2 * quarter : 3 * quarter] = 0.0007
    drifts[3 * quarter :] = 0.0004                 # High volatility expansion
    vols[3 * quarter :] = 0.0045

    rets = drifts + rng.normal(0.0, vols)
    close = 24000.0 * np.exp(np.cumsum(rets))
    open_p = np.roll(close, 1)
    open_p[0] = close[0] * (1 - rets[0] * 0.5)
    spread = np.abs(rng.normal(0.0, vols * 0.9, size=n_bars)) * close
    high = np.maximum(open_p, close) + spread
    low = np.minimum(open_p, close) - spread
    volume = np.zeros(n_bars) if zero_volume else rng.integers(50_000, 350_000, size=n_bars).astype(float)

    return pd.DataFrame(
        {
            "Open": open_p,
            "High": high,
            "Low": low,
            "Close": close,
            "Volume": volume,
        },
        index=idx,
    )


@pytest.fixture()
def isolated_db(tmp_path):
    """Configure an isolated SQLite database per test."""
    db_file = tmp_path / "test_regimex.db"
    database.configure_database(f"sqlite:///{db_file.as_posix()}")
    regimex_app.clear_dashboard_cache()
    yield db_file
    regimex_app.clear_dashboard_cache()
    if database._engine is not None:
        database._engine.dispose()
