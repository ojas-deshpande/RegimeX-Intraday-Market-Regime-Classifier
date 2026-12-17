"""Tests for SQLite persistence across restarts and chronological backtesting."""
from __future__ import annotations

import database
from backtest import run_backtest
from features import engineer_features
from ml_engine import classify_regimes
from tests.conftest import make_synthetic_ohlcv


def test_database_persistence_survives_restart(tmp_path):
    db_file = tmp_path / "persist.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    database.configure_database(db_url)

    df = make_synthetic_ohlcv(180)
    df.columns = [c.lower() for c in df.columns]
    frame = engineer_features(df, interval="5m", market_tz="Asia/Kolkata")
    probs, is_fallback, _ = classify_regimes(frame, model=None)

    with database.get_session() as session:
        database.upsert_candles(session, "NIFTY 50", "5m", df, provider="upstox", data_status="live")
        database.upsert_indicators(session, "NIFTY 50", "5m", frame)
        database.upsert_predictions(session, "NIFTY 50", "5m", probs, is_fallback=is_fallback)
        transitions = database.sync_regime_transitions(session, "NIFTY 50", "5m", probs, frame["close"])
        database.record_model_version(
            session=session,
            version_tag="rf4-test-v1",
            model_path="regimex_model.joblib",
            trained_symbol="NIFTY 50",
            interval="5m",
            features=["atr_compression"],
            metrics={"accuracy": 0.72, "f1_weighted": 0.71},
            feature_importance=[{"name": "atr_compression", "value": 1.0}],
            train_rows=300,
            test_rows=75,
        )
        database.log_provider_event(session, "upstox", "IN", "NIFTY 50", "5m", "live", "ok", 12.5, 180)

    assert len(transitions) >= 1

    # Simulate complete process restart by re-binding SQLAlchemy engine to same SQLite file
    database.configure_database(db_url)
    with database.get_session() as session:
        loaded_df, prov, status = database.load_candles(session, "NIFTY 50", "5m", limit=200)
        hist = database.get_regime_history(session, "NIFTY 50", "5m", limit=50)
        trans = database.get_regime_transitions(session, "NIFTY 50", "5m", limit=50)
        ver = database.get_active_model_version(session)
        logs = database.get_recent_provider_logs(session, limit=10)

    assert len(loaded_df) == 180
    assert prov == "upstox"
    assert status == "live"
    assert len(hist) > 0
    assert len(trans) == len(transitions)
    assert ver is not None and ver["version_tag"] == "rf4-test-v1"
    assert len(logs) == 1


def test_chronological_backtest_metrics(isolated_db):
    df = make_synthetic_ohlcv(240)
    report = run_backtest(df, symbol="NIFTY 50", interval="5m", market="IN", market_tz="Asia/Kolkata")
    assert report["bars_analyzed"] > 100
    assert len(report["regime_breakdown"]) == 4
    assert len(report["equity_curve"]) > 10
    assert report["strategy_max_drawdown_pct"] >= 0.0
    assert 0.0 <= report["win_rate_pct"] <= 100.0
