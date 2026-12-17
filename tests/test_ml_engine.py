"""Tests for 4-regime Random Forest training, evaluation, inference, and TreeSHAP."""
from __future__ import annotations

import numpy as np

from config import FEATURES, REGIME_NAMES
from features import engineer_features
from ml_engine import (
    classify_regimes,
    compute_rf_shap,
    get_feature_importance,
    load_model_bundle,
    train_and_evaluate,
)
from tests.conftest import make_synthetic_ohlcv


def test_train_evaluate_inference_and_exact_treeshap(tmp_path):
    bars = make_synthetic_ohlcv(480, seed=7)
    model_file = tmp_path / "rf4_test.joblib"

    summary = train_and_evaluate(
        bars,
        symbol="NIFTY 50",
        interval="5m",
        market_tz="Asia/Kolkata",
        save_path=model_file,
    )
    assert model_file.exists()
    assert summary["train_rows"] > 100
    assert summary["test_rows"] >= 20
    assert 0.0 <= summary["metrics"]["accuracy"] <= 1.0
    assert 0.0 <= summary["metrics"]["f1_weighted"] <= 1.0
    assert len(summary["metrics"]["confusion_matrix"]) == 4

    model, meta, err = load_model_bundle(model_file)
    assert err is None
    assert model is not None
    assert meta["trained_symbol"] == "NIFTY 50"

    frame = engineer_features(bars, interval="5m", market_tz="Asia/Kolkata")
    probs, is_fallback, shap_info = classify_regimes(frame, model=model)
    assert not is_fallback
    valid = probs.dropna()
    assert not valid.empty
    assert list(valid.columns) == [0, 1, 2, 3]
    assert np.allclose(valid.sum(axis=1).to_numpy(), 1.0, atol=1e-5)

    # Verify TreeSHAP additivity: base_value + sum(shap_values) == predicted_probability
    assert shap_info is not None
    assert shap_info["predicted_regime_name"] in REGIME_NAMES
    contrib_sum = sum(c["shap_value"] for c in shap_info["contributions"])
    assert np.isclose(
        shap_info["base_value"] + contrib_sum,
        shap_info["predicted_probability"],
        atol=1e-4,
    )

    importance = get_feature_importance(model)
    assert importance is not None
    assert len(importance) == len(summary["features"])


def test_heuristic_fallback_when_model_absent(tmp_path):
    bars = make_synthetic_ohlcv(150, zero_volume=True)
    frame = engineer_features(bars, interval="5m")
    model, _meta, note = load_model_bundle(tmp_path / "missing.joblib")
    assert model is None
    assert note is not None

    probs, is_fallback, shap_info = classify_regimes(frame, model=None)
    assert is_fallback
    assert shap_info is None
    valid = probs.dropna()
    assert not valid.empty
    assert np.allclose(valid.sum(axis=1).to_numpy(), 1.0, atol=1e-6)
