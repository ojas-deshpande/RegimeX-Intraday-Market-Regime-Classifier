"""Train RegimeX's 4-regime Random Forest model with chronological validation and SQLite versioning."""
from __future__ import annotations

import argparse
import warnings

from config import DEFAULT_SYMBOL_KEY, INTERVAL, SYMBOL_SPECS
from database import get_session, init_db, load_candles, record_model_version
from ml_engine import train_and_evaluate
from providers import MarketDataService


def train(symbol: str = DEFAULT_SYMBOL_KEY, interval: str = INTERVAL, from_db: bool = False) -> dict:
    init_db()
    if symbol not in SYMBOL_SPECS:
        # Allow passing Yahoo ticker directly like ^NSEI or RELIANCE.NS
        matched = next((k for k, v in SYMBOL_SPECS.items() if v.yahoo_ticker == symbol), None)
        if matched is None:
            raise ValueError(f"Unsupported symbol '{symbol}'. Choose one of: {', '.join(SYMBOL_SPECS)}")
        symbol = matched

    spec = SYMBOL_SPECS[symbol]
    if from_db:
        with get_session() as session:
            bars, _provider, _status = load_candles(session, symbol, interval, limit=5000)
        if bars.empty:
            raise RuntimeError(f"No persisted candles found in database for {symbol} ({interval}).")
    else:
        service = MarketDataService()
        result = service.fetch_ohlcv(symbol, interval=interval, limit=1500)
        bars = result.df

    summary = train_and_evaluate(
        bars,
        symbol=symbol,
        interval=interval,
        market_tz=spec.timezone,
    )

    with get_session() as session:
        record_model_version(
            session=session,
            version_tag=summary["version_tag"],
            model_path=summary["model_path"],
            trained_symbol=symbol,
            interval=interval,
            features=summary["features"],
            metrics=summary["metrics"],
            feature_importance=summary["feature_importance"],
            train_rows=summary["train_rows"],
            test_rows=summary["test_rows"],
        )

    metrics = summary["metrics"]
    print(f"Model Version: {summary['version_tag']}")
    print(f"Symbol: {symbol} ({interval}) | Train rows: {summary['train_rows']} | Test rows: {summary['test_rows']}")
    print(f"Holdout Accuracy: {metrics['accuracy']:.4f} | Weighted F1: {metrics['f1_weighted']:.4f} | Macro F1: {metrics['f1_macro']:.4f}")
    if metrics.get("cv_f1_mean") is not None:
        print(f"TimeSeriesSplit CV Weighted F1: {metrics['cv_f1_mean']:.4f}")
    print("Feature importance:")
    for item in summary["feature_importance"]:
        print(f"  {item['name']:24s} {item['value']:.4f}")
    print(f"Saved model bundle to {summary['model_path']} and recorded version in SQLite.")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default=DEFAULT_SYMBOL_KEY, help="Symbol key (e.g. 'NIFTY 50', 'SPY', 'AAPL') or Yahoo ticker")
    parser.add_argument("--interval", default=INTERVAL, help="Bar interval (1m, 5m, 15m, 30m, 1h, 1d)")
    parser.add_argument("--from-db", action="store_true", help="Train using historical candles already persisted in SQLite")
    args = parser.parse_args()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        train(args.symbol, args.interval, from_db=args.from_db)
