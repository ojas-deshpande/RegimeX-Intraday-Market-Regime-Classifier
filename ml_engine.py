"""Machine learning engine: 4-regime Random Forest, chronological evaluation, and TreeSHAP."""
from __future__ import annotations

import logging
import math
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
)
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from config import BASE_DIR, FEATURES, MODEL_PATH, REGIME_NAMES
from features import engineer_features

logger = logging.getLogger("regimex.ml")

N_REGIMES = len(REGIME_NAMES)  # 4: Bullish, Bearish, Sideways, High Volatility
LABEL_HORIZON_BARS = 6

_model_lock = threading.Lock()
_cached_model: Any = None
_cached_mtime: float | None = None
_cached_meta: dict[str, Any] | None = None


def build_proxy_targets(frame: pd.DataFrame, horizon: int = LABEL_HORIZON_BARS) -> pd.Series:
    """Create non-leaky forward-horizon regime labels strictly for supervised training.

    0 = Bullish
    1 = Bearish
    2 = Sideways
    3 = High Volatility
    """
    close = frame["close"]
    atr = frame["atr"].replace(0, np.nan)
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            frame["high"] - frame["low"],
            (frame["high"] - prev_close).abs(),
            (frame["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    fwd_return = close.shift(-horizon) - close
    fwd_ret_z = fwd_return / (atr * np.sqrt(horizon))
    fwd_tr_mean = tr.rolling(horizon, min_periods=max(2, horizon // 2)).mean().shift(-horizon)
    baseline_tr = tr.rolling(60, min_periods=20).mean().replace(0, np.nan)
    fwd_vol_expansion = fwd_tr_mean / baseline_tr

    valid_mask = fwd_ret_z.notna() & fwd_vol_expansion.notna()

    high_vol = fwd_vol_expansion > 1.32
    bullish = (~high_vol) & (fwd_ret_z > 0.45)
    bearish = (~high_vol) & (fwd_ret_z < -0.45)
    sideways = (~high_vol) & (~bullish) & (~bearish)

    labels = pd.Series(np.nan, index=frame.index, dtype=float)
    labels[valid_mask & bullish] = 0.0
    labels[valid_mask & bearish] = 1.0
    labels[valid_mask & sideways] = 2.0
    labels[valid_mask & high_vol] = 3.0
    return labels


_SHAP_WEIGHT_CACHE: dict[int, np.ndarray] = {}


def _shap_weights(d: int) -> np.ndarray:
    """Return Shapley combinatorial weights k! * (d - 1 - k)! / d! for k=0..d-1."""
    if d not in _SHAP_WEIGHT_CACHE:
        w = np.empty(d, dtype=float)
        denom = float(math.factorial(d))
        for k in range(d):
            w[k] = (math.factorial(k) * math.factorial(d - 1 - k)) / denom
        _SHAP_WEIGHT_CACHE[d] = w
    return _SHAP_WEIGHT_CACHE[d]


def _poly_extend(poly: np.ndarray, p_z: float, p_o: float) -> np.ndarray:
    """Multiply polynomial P(x) by (p_z + p_o * x)."""
    out = np.zeros(len(poly) + 1, dtype=float)
    out[:-1] += p_z * poly
    out[1:] += p_o * poly
    return out


def _poly_unwind(poly: np.ndarray, p_z: float, p_o: float) -> np.ndarray:
    """Divide polynomial P(x) by (p_z + p_o * x) using numerically stable pivot."""
    d_out = len(poly) - 1
    if d_out <= 0:
        return np.array([1.0], dtype=float)
    q = np.zeros(d_out, dtype=float)
    if abs(p_o) >= abs(p_z):
        rem = 0.0
        for k in range(d_out - 1, -1, -1):
            val = (poly[k + 1] - p_z * rem) / p_o
            q[k] = val
            rem = val
    else:
        rem = 0.0
        for k in range(d_out):
            val = (poly[k] - p_o * rem) / p_z
            q[k] = val
            rem = val
    return q


def _tree_shap_single_tree(tree_obj: Any, x: np.ndarray, n_classes: int) -> tuple[np.ndarray, np.ndarray]:
    """Exact path-dependent TreeSHAP (Lundberg et al., 2018) for a single sklearn DecisionTree.

    Returns (base_value[n_classes], shap_values[n_features, n_classes]).
    """
    children_left = tree_obj.children_left
    children_right = tree_obj.children_right
    features = tree_obj.feature
    thresholds = tree_obj.threshold
    n_samples = tree_obj.weighted_n_node_samples
    raw_values = tree_obj.value[:, 0, :]

    row_sums = raw_values.sum(axis=1, keepdims=True)
    row_sums = np.where(row_sums == 0, 1.0, row_sums)
    node_probs = raw_values / row_sums
    if node_probs.shape[1] < n_classes:
        padded = np.zeros((node_probs.shape[0], n_classes), dtype=float)
        padded[:, : node_probs.shape[1]] = node_probs
        node_probs = padded

    n_features = x.shape[0]
    phi = np.zeros((n_features, n_classes), dtype=float)

    def recurse(
        node: int,
        path: list[tuple[int, float, float]],
        poly: np.ndarray,
    ) -> None:
        left = int(children_left[node])
        right = int(children_right[node])
        if left == right:  # leaf
            d = len(path)
            if d == 0:
                return
            leaf_val = node_probs[node]
            weights = _shap_weights(d)
            for feat_i, f_pz, f_po in path:
                if f_po == f_pz:
                    continue
                q = _poly_unwind(poly, f_pz, f_po)
                w_sum = float(np.dot(q, weights))
                phi[feat_i] += w_sum * (f_po - f_pz) * leaf_val
            return

        feat = int(features[node])
        thresh = float(thresholds[node])
        hot = left if x[feat] <= thresh else right
        cold = right if hot == left else left

        # If feature already appeared in current path, unwind its previous split factor
        inv_pz = 1.0
        inv_po = 1.0
        next_path = path
        next_poly = poly
        for idx, (p_feat, p_pz, p_po) in enumerate(path):
            if p_feat == feat:
                inv_pz = p_pz
                inv_po = p_po
                next_path = path[:idx] + path[idx + 1 :]
                next_poly = _poly_unwind(poly, p_pz, p_po)
                break

        parent_n = float(n_samples[node]) or 1.0
        hot_frac = float(n_samples[hot]) / parent_n
        cold_frac = float(n_samples[cold]) / parent_n

        hot_pz, hot_po = inv_pz * hot_frac, inv_po
        cold_pz, cold_po = inv_pz * cold_frac, 0.0

        recurse(hot, next_path + [(feat, hot_pz, hot_po)], _poly_extend(next_poly, hot_pz, hot_po))
        recurse(cold, next_path + [(feat, cold_pz, cold_po)], _poly_extend(next_poly, cold_pz, cold_po))

    recurse(0, [], np.array([1.0], dtype=float))
    base_value = node_probs[0]
    return base_value, phi


def compute_rf_shap(pipeline_or_model: Any, row_df: pd.DataFrame) -> dict[str, Any]:
    """Compute exact TreeSHAP explanations for a single-row feature DataFrame."""
    if isinstance(pipeline_or_model, Pipeline):
        X_arr: Any = row_df
        for _name, step in pipeline_or_model.steps[:-1]:
            X_arr = step.transform(X_arr)
        X_arr = np.asarray(X_arr, dtype=float)
        rf = pipeline_or_model.steps[-1][1]
    else:
        X_arr = row_df.to_numpy(dtype=float)
        rf = pipeline_or_model

    x = X_arr[0]
    feature_names = list(row_df.columns)
    classes = rf.classes_.astype(int)
    n_classes = len(classes)

    base_total = np.zeros(n_classes, dtype=float)
    shap_total = np.zeros((len(feature_names), n_classes), dtype=float)

    for est in rf.estimators_:
        b, s = _tree_shap_single_tree(est.tree_, x, n_classes)
        base_total += b
        shap_total += s

    n_trees = max(1, len(rf.estimators_))
    base_avg = base_total / n_trees
    shap_avg = shap_total / n_trees

    # Map to canonical 4-regime indexing
    probs_full = np.zeros(N_REGIMES, dtype=float)
    base_full = np.zeros(N_REGIMES, dtype=float)
    shap_full = np.zeros((len(feature_names), N_REGIMES), dtype=float)
    preds = rf.predict_proba(X_arr)[0]

    for col_idx, reg_id in enumerate(classes):
        if 0 <= reg_id < N_REGIMES:
            probs_full[reg_id] = float(preds[col_idx])
            base_full[reg_id] = float(base_avg[col_idx])
            shap_full[:, reg_id] = shap_avg[:, col_idx]

    predicted_regime = int(np.argmax(probs_full))
    raw_vals = row_df.iloc[0]

    contributions = []
    for f_idx, fname in enumerate(feature_names):
        sv = float(shap_full[f_idx, predicted_regime])
        rv = float(raw_vals[fname]) if pd.notna(raw_vals[fname]) else None
        contributions.append({
            "feature": fname,
            "feature_value": rv,
            "shap_value": sv,
            "abs_shap": abs(sv),
            "direction": "positive" if sv >= 0 else "negative",
            "per_class": [float(shap_full[f_idx, c]) for c in range(N_REGIMES)],
        })

    contributions.sort(key=lambda item: -item["abs_shap"])
    return {
        "method": "TreeSHAP (exact path-dependent)",
        "predicted_regime_id": predicted_regime,
        "predicted_regime_name": REGIME_NAMES[predicted_regime],
        "base_value": float(base_full[predicted_regime]),
        "base_values": [float(v) for v in base_full],
        "predicted_probability": float(probs_full[predicted_regime]),
        "contributions": contributions,
    }


def _is_compatible_4class_model(artifact: Any) -> bool:
    if artifact is None:
        return False
    model = artifact["pipeline"] if isinstance(artifact, dict) and "pipeline" in artifact else artifact
    if isinstance(model, Pipeline):
        est = model.steps[-1][1]
    else:
        est = model
    classes = getattr(est, "classes_", None)
    if classes is None:
        return False
    return set(int(c) for c in classes).issubset({0, 1, 2, 3}) and len(classes) == N_REGIMES


def load_model_bundle(model_path: str | Path | None = None) -> tuple[Any | None, dict[str, Any] | None, str | None]:
    """Load trained 4-regime model bundle safely with hot-reload on file modification."""
    global _cached_model, _cached_mtime, _cached_meta
    path = Path(model_path) if model_path else (BASE_DIR / MODEL_PATH)
    with _model_lock:
        if not path.exists():
            _cached_model = None
            _cached_mtime = None
            _cached_meta = None
            return None, None, "No trained model file found; using 4-regime heuristic fallback."
        mtime = path.stat().st_mtime
        if _cached_mtime == mtime and _cached_model is not None:
            return _cached_model, _cached_meta, None
        try:
            loaded = joblib.load(path)
        except Exception as exc:
            logger.warning("Failed to load model from %s: %s", path, exc)
            return None, None, f"Failed to load model ({exc}); using heuristic fallback."

        if isinstance(loaded, dict) and "pipeline" in loaded:
            pipeline = loaded["pipeline"]
            meta = loaded.get("metadata", {})
        else:
            pipeline = loaded
            meta = {}

        if not _is_compatible_4class_model(pipeline):
            _cached_model = None
            _cached_mtime = mtime
            _cached_meta = None
            return (
                None,
                None,
                "Legacy 3-class model found on disk; run train.py to upgrade to 4-regime model. Using 4-regime heuristic fallback.",
            )

        _cached_model = pipeline
        _cached_mtime = mtime
        _cached_meta = meta
        return _cached_model, _cached_meta, None


def classify_regimes(
    frame: pd.DataFrame,
    model: Any | None = None,
) -> tuple[pd.DataFrame, bool, dict[str, Any] | None]:
    """Classify every valid bar into [Bullish, Bearish, Sideways, High Volatility].

    Returns (probabilities_df, is_fallback, latest_shap_dict).
    """
    if model is not None:
        model_features = list(getattr(model, "feature_names_in_", FEATURES))
        usable = [f for f in model_features if f in frame.columns]
        if len(usable) == len(model_features):
            matrix = frame[model_features].replace([np.inf, -np.inf], np.nan)
            # Require at least core non-null features (allow imputer to handle e.g. missing VWAP on index)
            core = [f for f in ["atr_compression", "realized_vol_ratio", "price_efficiency"] if f in matrix.columns]
            valid_mask = matrix[core].notna().all(axis=1) if core else matrix.notna().any(axis=1)
            valid = matrix.loc[valid_mask]
            probs = pd.DataFrame(np.nan, index=frame.index, columns=range(N_REGIMES))
            if not valid.empty:
                pred = model.predict_proba(valid)
                est = model.steps[-1][1] if isinstance(model, Pipeline) else model
                for col_idx, reg_id in enumerate(est.classes_.astype(int)):
                    if 0 <= reg_id < N_REGIMES:
                        probs.loc[valid.index, reg_id] = pred[:, col_idx]
                probs = probs.fillna(0.0).where(valid_mask, axis=0)
                shap_info = compute_rf_shap(model, valid.iloc[[-1]])
                return probs, False, shap_info

    # Heuristic 4-regime fallback (transparent, deterministic, strictly causal)
    req = ["atr_compression", "realized_vol_ratio", "price_efficiency", "ema_trend_slope", "rsi_norm"]
    available = [c for c in req if c in frame.columns]
    matrix = frame[available].replace([np.inf, -np.inf], np.nan)
    valid_mask = matrix.notna().all(axis=1)

    high_vol = (
        (frame["realized_vol_ratio"] > 1.38) & (frame["atr_compression"] > 1.12)
    ) | (frame.get("bb_width", pd.Series(0.0, index=frame.index)) > 0.06)

    bull_score = (
        (frame["ema_trend_slope"].fillna(0) > 0.25)
        & (frame["rsi_norm"].fillna(0) > 0.05)
        & (frame["price_efficiency"].fillna(0) > 0.30)
    )
    bear_score = (
        (frame["ema_trend_slope"].fillna(0) < -0.25)
        & (frame["rsi_norm"].fillna(0) < -0.05)
        & (frame["price_efficiency"].fillna(0) > 0.30)
    )

    labels = np.where(
        high_vol,
        3,
        np.where(bull_score, 0, np.where(bear_score, 1, 2)),
    )

    # Smooth score-based probabilities for heuristic interpretability
    probs_arr = np.full((len(frame), N_REGIMES), 0.10, dtype=float)
    probs_arr[np.arange(len(frame)), labels] = 0.70
    probs_df = pd.DataFrame(probs_arr, index=frame.index, columns=range(N_REGIMES)).where(valid_mask, axis=0)
    return probs_df, True, None


def get_feature_importance(model: Any, features: list[str] | None = None) -> list[dict[str, Any]] | None:
    if model is None:
        return None
    est = model.steps[-1][1] if isinstance(model, Pipeline) else model
    if not hasattr(est, "feature_importances_"):
        return None
    names = list(getattr(model, "feature_names_in_", features or FEATURES))
    items = [
        {"name": str(name), "value": float(val)}
        for name, val in zip(names, est.feature_importances_)
    ]
    items.sort(key=lambda x: -x["value"])
    return items


def train_and_evaluate(
    ohlcv: pd.DataFrame,
    symbol: str,
    interval: str = "5m",
    market_tz: str = "UTC",
    save_path: str | Path | None = None,
) -> dict[str, Any]:
    """Train 4-regime Random Forest with strict chronological split & purge gap."""
    frame = engineer_features(ohlcv, interval=interval, market_tz=market_tz)
    targets = build_proxy_targets(frame, horizon=LABEL_HORIZON_BARS)
    frame["target"] = targets

    usable_features = [f for f in FEATURES if frame[f].notna().sum() >= 30]
    if not usable_features:
        raise RuntimeError("No usable features could be computed from the supplied OHLCV bars.")

    core_cols = [c for c in ["atr_compression", "realized_vol_ratio", "price_efficiency", "rsi_norm"] if c in usable_features]
    clean = frame[usable_features + ["target"]].replace([np.inf, -np.inf], np.nan)
    clean = clean.dropna(subset=core_cols + ["target"])

    if len(clean) < 120:
        raise RuntimeError(
            f"Only {len(clean)} usable labeled rows available; at least 120 rows are required for chronological training."
        )

    X = clean[usable_features]
    y = clean["target"].astype(int)

    # Chronological holdout with purge gap to prevent horizon overlap leakage
    split_idx = int(len(clean) * 0.80)
    train_end = max(60, split_idx - LABEL_HORIZON_BARS)
    X_train, y_train = X.iloc[:train_end], y.iloc[:train_end]
    X_test, y_test = X.iloc[split_idx:], y.iloc[split_idx:]

    if len(X_test) < 20:
        raise RuntimeError("Chronological holdout test set is too small (< 20 rows).")

    def _make_pipe() -> Pipeline:
        return Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            (
                "randomforestclassifier",
                RandomForestClassifier(
                    n_estimators=250,
                    max_depth=10,
                    min_samples_leaf=4,
                    class_weight="balanced_subsample",
                    random_state=42,
                    n_jobs=1,
                ),
            ),
        ])

    # Walk-forward TimeSeriesSplit validation inside training set
    n_splits = min(4, max(2, len(X_train) // 80))
    tscv = TimeSeriesSplit(n_splits=n_splits, gap=LABEL_HORIZON_BARS)
    cv_scores: list[float] = []
    for tr_idx, val_idx in tscv.split(X_train):
        if len(np.unique(y_train.iloc[tr_idx])) < 2:
            continue
        cv_model = _make_pipe()
        cv_model.fit(X_train.iloc[tr_idx], y_train.iloc[tr_idx])
        val_pred = cv_model.predict(X_train.iloc[val_idx])
        cv_scores.append(float(f1_score(y_train.iloc[val_idx], val_pred, average="weighted", zero_division=0)))

    # Fit on training split and evaluate on unseen chronological holdout
    eval_model = _make_pipe()
    eval_model.fit(X_train, y_train)
    test_pred = eval_model.predict(X_test)
    test_proba = eval_model.predict_proba(X_test)

    # Align test_proba columns to all 4 classes for log_loss
    eval_classes = eval_model.steps[-1][1].classes_.astype(int)
    proba_4 = np.full((len(X_test), N_REGIMES), 1e-6, dtype=float)
    for idx, cls_id in enumerate(eval_classes):
        if 0 <= cls_id < N_REGIMES:
            proba_4[:, cls_id] = np.clip(test_proba[:, idx], 1e-6, 1.0)
    proba_4 = proba_4 / proba_4.sum(axis=1, keepdims=True)

    acc = float(accuracy_score(y_test, test_pred))
    f1_w = float(f1_score(y_test, test_pred, average="weighted", zero_division=0))
    f1_m = float(f1_score(y_test, test_pred, average="macro", zero_division=0))
    cm = confusion_matrix(y_test, test_pred, labels=[0, 1, 2, 3]).tolist()
    report = classification_report(
        y_test, test_pred, labels=[0, 1, 2, 3], target_names=REGIME_NAMES, output_dict=True, zero_division=0
    )
    try:
        ll = float(log_loss(y_test, proba_4, labels=[0, 1, 2, 3]))
    except Exception:
        ll = None

    # Refit final production pipeline on all clean labeled rows
    final_model = _make_pipe()
    final_model.fit(X, y)

    importance = get_feature_importance(final_model, usable_features) or []
    version_tag = f"rf4-{symbol.lower().replace(' ', '_')}-{interval}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    metrics = {
        "accuracy": round(acc, 4),
        "f1_weighted": round(f1_w, 4),
        "f1_macro": round(f1_m, 4),
        "cv_f1_mean": round(float(np.mean(cv_scores)), 4) if cv_scores else None,
        "log_loss": round(ll, 4) if ll is not None else None,
        "confusion_matrix": cm,
        "labels": REGIME_NAMES,
        "classification_report": report,
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "total_rows": int(len(clean)),
        "purge_gap_bars": LABEL_HORIZON_BARS,
        "class_distribution": {
            REGIME_NAMES[k]: int((y == k).sum()) for k in range(N_REGIMES)
        },
    }

    target_path = Path(save_path) if save_path else (BASE_DIR / MODEL_PATH)
    bundle = {
        "pipeline": final_model,
        "metadata": {
            "version_tag": version_tag,
            "trained_symbol": symbol,
            "interval": interval,
            "features": usable_features,
            "regimes": REGIME_NAMES,
            "metrics": metrics,
            "feature_importance": importance,
            "trained_at": datetime.now(timezone.utc).isoformat(),
        },
    }
    joblib.dump(bundle, target_path)

    # Refresh cache
    global _cached_model, _cached_mtime, _cached_meta
    with _model_lock:
        _cached_model = final_model
        _cached_mtime = target_path.stat().st_mtime
        _cached_meta = bundle["metadata"]

    return {
        "version_tag": version_tag,
        "model_path": str(target_path),
        "features": usable_features,
        "metrics": metrics,
        "feature_importance": importance,
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
    }
