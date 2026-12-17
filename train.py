"""Train RegimeX's heuristic-label Random Forest from recent intraday bars."""
from __future__ import annotations

import argparse
import warnings
import joblib
import numpy as np
import yfinance as yf
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from config import DEFAULT_SYMBOL, FEATURES, MODEL_PATH, REGIME_NAMES
from features import engineer_features


def train(symbol: str = DEFAULT_SYMBOL) -> None:
    bars = yf.download(symbol, period="60d", interval="5m", auto_adjust=True, progress=False)
    if bars.empty:
        raise RuntimeError(f"No intraday data returned for {symbol}. Check the symbol/data provider and try again.")
    frame = engineer_features(bars)
    # Transparent proxy labels: trend strength, then expansion plus range break.
    breakout = (frame.realized_vol_ratio > 1.45) & (frame.atr_compression > 1.15) & (frame.price_efficiency > .42)
    trend = (frame.price_efficiency > .48) & (frame.variance_ratio > 1.05) & ~breakout
    frame["target"] = np.select([trend, breakout], [0, 2], default=1)
    train_features = [name for name in FEATURES if frame[name].notna().any()]
    unavailable_features = [name for name in FEATURES if name not in train_features]
    if not train_features:
        raise RuntimeError("No market features could be calculated from the downloaded bars.")
    clean = frame[train_features + ["target"]].replace([np.inf, -np.inf], np.nan).dropna()
    if len(clean) < 100:
        details = ", ".join(
            f"{name}: {int(frame[name].notna().sum())}" for name in FEATURES
        )
        raise RuntimeError(
            f"Only {len(clean)} usable feature rows; at least 100 are needed. "
            f"Non-null feature rows: {details}. Check the downloaded OHLCV data."
        )
    if unavailable_features:
        print(
            "Training without unavailable features: "
            + ", ".join(unavailable_features)
        )
    # Chronological holdout keeps evaluation honest for time-series data.
    split = int(len(clean) * .8)
    X, y = clean[train_features], clean.target.astype(int)
    model = make_pipeline(StandardScaler(), RandomForestClassifier(
        n_estimators=350, max_depth=10, min_samples_leaf=4, class_weight="balanced_subsample",
        random_state=42, n_jobs=-1,
    ))
    model.fit(X.iloc[:split], y.iloc[:split])
    pred = model.predict(X.iloc[split:])
    print(classification_report(y.iloc[split:], pred, labels=[0, 1, 2], target_names=REGIME_NAMES, zero_division=0))
    model.fit(X, y)
    joblib.dump(model, MODEL_PATH)
    importance = model.named_steps["randomforestclassifier"].feature_importances_
    print("Feature importance:")
    for name, score in sorted(zip(train_features, importance), key=lambda x: -x[1]):
        print(f"  {name:24s} {score:.3f}")
    print(f"Saved pipeline (scaler + model) to {MODEL_PATH} using {len(clean):,} rows from {symbol}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default=DEFAULT_SYMBOL, help="Yahoo Finance ticker, e.g. ^NSEI or RELIANCE.NS")
    args = parser.parse_args()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        train(args.symbol)
