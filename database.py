"""SQLite persistence layer via SQLAlchemy for RegimeX."""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

import numpy as np
import pandas as pd
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    desc,
    event,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from config import DATABASE_URL, REGIME_NAMES


class Base(DeclarativeBase):
    pass


class MarketCandle(Base):
    __tablename__ = "market_candles"
    __table_args__ = (
        UniqueConstraint("symbol", "interval", "timestamp", name="uq_candle_sym_int_ts"),
        Index("ix_candle_sym_int_ts", "symbol", "interval", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    provider: Mapped[str] = mapped_column(String(30), nullable=False, default="unknown")
    data_status: Mapped[str] = mapped_column(String(20), nullable=False, default="delayed")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class CalculatedIndicator(Base):
    __tablename__ = "calculated_indicators"
    __table_args__ = (
        UniqueConstraint("symbol", "interval", "timestamp", name="uq_ind_sym_int_ts"),
        Index("ix_ind_sym_int_ts", "symbol", "interval", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    rsi: Mapped[float | None] = mapped_column(Float, nullable=True)
    atr: Mapped[float | None] = mapped_column(Float, nullable=True)
    vwap: Mapped[float | None] = mapped_column(Float, nullable=True)
    ema_9: Mapped[float | None] = mapped_column(Float, nullable=True)
    ema_21: Mapped[float | None] = mapped_column(Float, nullable=True)
    ema_50: Mapped[float | None] = mapped_column(Float, nullable=True)
    adx: Mapped[float | None] = mapped_column(Float, nullable=True)
    bb_upper: Mapped[float | None] = mapped_column(Float, nullable=True)
    bb_middle: Mapped[float | None] = mapped_column(Float, nullable=True)
    bb_lower: Mapped[float | None] = mapped_column(Float, nullable=True)
    bb_width: Mapped[float | None] = mapped_column(Float, nullable=True)
    atr_compression: Mapped[float | None] = mapped_column(Float, nullable=True)
    opening_range_width: Mapped[float | None] = mapped_column(Float, nullable=True)
    vwap_dispersion: Mapped[float | None] = mapped_column(Float, nullable=True)
    variance_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    realized_vol_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_efficiency: Mapped[float | None] = mapped_column(Float, nullable=True)
    volatility_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_tag: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    model_path: Mapped[str] = mapped_column(String(255), nullable=False)
    trained_symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    features_json: Mapped[str] = mapped_column(Text, nullable=False)
    metrics_json: Mapped[str] = mapped_column(Text, nullable=False)
    feature_importance_json: Mapped[str] = mapped_column(Text, nullable=False)
    train_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    test_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    f1_weighted: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class ModelPrediction(Base):
    __tablename__ = "model_predictions"
    __table_args__ = (
        UniqueConstraint("symbol", "interval", "timestamp", name="uq_pred_sym_int_ts"),
        Index("ix_pred_sym_int_ts", "symbol", "interval", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    model_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    regime_id: Mapped[int] = mapped_column(Integer, nullable=False)
    regime_name: Mapped[str] = mapped_column(String(40), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    prob_bullish: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    prob_bearish: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    prob_sideways: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    prob_high_vol: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    shap_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class RegimeTransition(Base):
    __tablename__ = "regime_transitions"
    __table_args__ = (
        UniqueConstraint("symbol", "interval", "timestamp", name="uq_trans_sym_int_ts"),
        Index("ix_trans_sym_int_ts", "symbol", "interval", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    from_regime_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_regime_id: Mapped[int] = mapped_column(Integer, nullable=False)
    to_regime_name: Mapped[str] = mapped_column(String(40), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    price_at_transition: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class DataProviderLog(Base):
    __tablename__ = "data_provider_logs"
    __table_args__ = (Index("ix_provider_log_created", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    market: Mapped[str] = mapped_column(String(10), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    bar_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


_db_lock = threading.Lock()
_engine = None
_SessionLocal = None


def _build_engine(db_url: str):
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, connect_args=connect_args, future=True)
    if db_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.close()
    return engine


def configure_database(db_url: str | None = None) -> None:
    global _engine, _SessionLocal
    target_url = db_url or DATABASE_URL
    with _db_lock:
        if _engine is not None:
            _engine.dispose()
        _engine = _build_engine(target_url)
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False, expire_on_commit=False)
        Base.metadata.create_all(bind=_engine)


def init_db() -> None:
    if _engine is None or _SessionLocal is None:
        configure_database(DATABASE_URL)
    else:
        Base.metadata.create_all(bind=_engine)


@contextmanager
def get_session() -> Iterator[Session]:
    init_db()
    assert _SessionLocal is not None
    session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _to_utc_datetime(ts: Any) -> datetime:
    stamp = pd.Timestamp(ts)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    else:
        stamp = stamp.tz_convert("UTC")
    return stamp.to_pydatetime()


def _finite(val: Any) -> float | None:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def upsert_candles(
    session: Session,
    symbol: str,
    interval: str,
    ohlcv: pd.DataFrame,
    provider: str,
    data_status: str,
) -> int:
    if ohlcv.empty:
        return 0
    existing = {
        row.timestamp.replace(tzinfo=timezone.utc) if row.timestamp.tzinfo is None else row.timestamp: row
        for row in session.scalars(
            select(MarketCandle).where(
                MarketCandle.symbol == symbol,
                MarketCandle.interval == interval,
            )
        )
    }
    count = 0
    for ts, row in ohlcv.iterrows():
        dt = _to_utc_datetime(ts)
        o, h, l, c = _finite(row["open"]), _finite(row["high"]), _finite(row["low"]), _finite(row["close"])
        v = _finite(row.get("volume", 0.0)) or 0.0
        if None in (o, h, l, c):
            continue
        rec = existing.get(dt)
        if rec is None:
            session.add(
                MarketCandle(
                    symbol=symbol,
                    interval=interval,
                    timestamp=dt,
                    open=o,
                    high=h,
                    low=l,
                    close=c,
                    volume=max(0.0, v),
                    provider=provider,
                    data_status=data_status,
                )
            )
        else:
            rec.open = o
            rec.high = h
            rec.low = l
            rec.close = c
            rec.volume = max(0.0, v)
            rec.provider = provider
            rec.data_status = data_status
        count += 1
    return count


def load_candles(
    session: Session,
    symbol: str,
    interval: str,
    limit: int = 360,
    start_ts: datetime | None = None,
    end_ts: datetime | None = None,
) -> tuple[pd.DataFrame, str | None, str | None]:
    stmt = select(MarketCandle).where(
        MarketCandle.symbol == symbol,
        MarketCandle.interval == interval,
    )
    if start_ts is not None:
        stmt = stmt.where(MarketCandle.timestamp >= _to_utc_datetime(start_ts))
    if end_ts is not None:
        stmt = stmt.where(MarketCandle.timestamp <= _to_utc_datetime(end_ts))
    stmt = stmt.order_by(desc(MarketCandle.timestamp)).limit(limit)
    rows = list(session.scalars(stmt))
    if not rows:
        return pd.DataFrame(), None, None
    rows.reverse()
    records = [
        {
            "timestamp": r.timestamp.replace(tzinfo=timezone.utc) if r.timestamp.tzinfo is None else r.timestamp,
            "open": r.open,
            "high": r.high,
            "low": r.low,
            "close": r.close,
            "volume": r.volume,
        }
        for r in rows
    ]
    df = pd.DataFrame(records).set_index("timestamp")
    df.index = pd.DatetimeIndex(df.index, tz="UTC")
    latest_row = rows[-1]
    return df, latest_row.provider, latest_row.data_status


def upsert_indicators(session: Session, symbol: str, interval: str, frame: pd.DataFrame, tail_n: int = 120) -> int:
    if frame.empty:
        return 0
    subset = frame.tail(tail_n)
    timestamps = [_to_utc_datetime(ts) for ts in subset.index]
    min_ts = min(timestamps)
    existing = {
        (row.timestamp.replace(tzinfo=timezone.utc) if row.timestamp.tzinfo is None else row.timestamp): row
        for row in session.scalars(
            select(CalculatedIndicator).where(
                CalculatedIndicator.symbol == symbol,
                CalculatedIndicator.interval == interval,
                CalculatedIndicator.timestamp >= min_ts,
            )
        )
    }
    cols = [
        "rsi", "atr", "vwap", "ema_9", "ema_21", "ema_50", "adx",
        "bb_upper", "bb_middle", "bb_lower", "bb_width",
        "atr_compression", "opening_range_width", "vwap_dispersion",
        "variance_ratio", "realized_vol_ratio", "price_efficiency", "volatility_score",
    ]
    count = 0
    for ts, row in subset.iterrows():
        dt = _to_utc_datetime(ts)
        rec = existing.get(dt)
        if rec is None:
            rec = CalculatedIndicator(symbol=symbol, interval=interval, timestamp=dt)
            session.add(rec)
        for col in cols:
            if col in subset.columns:
                setattr(rec, col, _finite(row[col]))
        count += 1
    return count


def upsert_predictions(
    session: Session,
    symbol: str,
    interval: str,
    probabilities: pd.DataFrame,
    model_version_id: int | None = None,
    shap_latest: dict[str, Any] | None = None,
    is_fallback: bool = False,
    tail_n: int = 120,
) -> int:
    if probabilities.empty:
        return 0
    subset = probabilities.dropna().tail(tail_n)
    if subset.empty:
        return 0
    timestamps = [_to_utc_datetime(ts) for ts in subset.index]
    min_ts = min(timestamps)
    existing = {
        (row.timestamp.replace(tzinfo=timezone.utc) if row.timestamp.tzinfo is None else row.timestamp): row
        for row in session.scalars(
            select(ModelPrediction).where(
                ModelPrediction.symbol == symbol,
                ModelPrediction.interval == interval,
                ModelPrediction.timestamp >= min_ts,
            )
        )
    }
    last_ts = subset.index[-1]
    count = 0
    for ts, row in subset.iterrows():
        dt = _to_utc_datetime(ts)
        probs = [float(row.get(i, 0.0) or 0.0) for i in range(4)]
        regime_id = int(np.argmax(probs))
        confidence = float(max(probs))
        rec = existing.get(dt)
        shap_str = json.dumps(shap_latest) if (ts == last_ts and shap_latest is not None) else None
        if rec is None:
            rec = ModelPrediction(
                symbol=symbol,
                interval=interval,
                timestamp=dt,
                model_version_id=model_version_id,
                regime_id=regime_id,
                regime_name=REGIME_NAMES[regime_id],
                confidence=confidence,
                prob_bullish=probs[0],
                prob_bearish=probs[1],
                prob_sideways=probs[2],
                prob_high_vol=probs[3],
                shap_json=shap_str,
                is_fallback=is_fallback,
            )
            session.add(rec)
        else:
            rec.model_version_id = model_version_id
            rec.regime_id = regime_id
            rec.regime_name = REGIME_NAMES[regime_id]
            rec.confidence = confidence
            rec.prob_bullish = probs[0]
            rec.prob_bearish = probs[1]
            rec.prob_sideways = probs[2]
            rec.prob_high_vol = probs[3]
            if shap_str is not None:
                rec.shap_json = shap_str
            rec.is_fallback = is_fallback
        count += 1
    return count


def sync_regime_transitions(
    session: Session,
    symbol: str,
    interval: str,
    probabilities: pd.DataFrame,
    close_series: pd.Series | None = None,
) -> list[dict[str, Any]]:
    clean = probabilities.dropna()
    if not clean.empty:
        classified = clean.idxmax(axis=1)
        existing_rows = list(
            session.scalars(
                select(RegimeTransition)
                .where(RegimeTransition.symbol == symbol, RegimeTransition.interval == interval)
                .order_by(RegimeTransition.timestamp)
            )
        )
        existing_by_ts = {
            (r.timestamp.replace(tzinfo=timezone.utc) if r.timestamp.tzinfo is None else r.timestamp): r
            for r in existing_rows
        }

        prev_regime: int | None = None
        prev_transition_dt: datetime | None = None
        for idx, ts in enumerate(classified.index):
            dt = _to_utc_datetime(ts)
            reg_id = int(classified.iloc[idx])
            conf = float(clean.iloc[idx].max())
            price = _finite(close_series.loc[ts]) if (close_series is not None and ts in close_series.index) else None
            if idx == 0:
                prev_regime = reg_id
                prev_transition_dt = dt
                # Seed initial transition if table has none at all for this symbol/interval
                if not existing_rows and dt not in existing_by_ts:
                    rec = RegimeTransition(
                        symbol=symbol,
                        interval=interval,
                        timestamp=dt,
                        from_regime_id=None,
                        to_regime_id=reg_id,
                        to_regime_name=REGIME_NAMES[reg_id],
                        confidence=conf,
                        duration_minutes=0,
                        price_at_transition=price,
                    )
                    session.add(rec)
                    existing_by_ts[dt] = rec
                continue

            if reg_id != prev_regime:
                duration = (
                    max(0, int((dt - prev_transition_dt).total_seconds() // 60))
                    if prev_transition_dt is not None
                    else 0
                )
                if dt not in existing_by_ts:
                    rec = RegimeTransition(
                        symbol=symbol,
                        interval=interval,
                        timestamp=dt,
                        from_regime_id=prev_regime,
                        to_regime_id=reg_id,
                        to_regime_name=REGIME_NAMES[reg_id],
                        confidence=conf,
                        duration_minutes=duration,
                        price_at_transition=price,
                    )
                    session.add(rec)
                    existing_by_ts[dt] = rec
                prev_regime = reg_id
                prev_transition_dt = dt

    session.flush()
    return get_regime_transitions(session, symbol, interval, limit=25)


def get_regime_transitions(
    session: Session,
    symbol: str,
    interval: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    stmt = select(RegimeTransition).where(RegimeTransition.symbol == symbol)
    if interval:
        stmt = stmt.where(RegimeTransition.interval == interval)
    stmt = stmt.order_by(desc(RegimeTransition.timestamp)).limit(limit)
    rows = list(session.scalars(stmt))
    rows.reverse()
    return [
        {
            "time": (r.timestamp.replace(tzinfo=timezone.utc) if r.timestamp.tzinfo is None else r.timestamp).isoformat(),
            "symbol": r.symbol,
            "interval": r.interval,
            "from_regime_id": r.from_regime_id,
            "from_regime_name": REGIME_NAMES[r.from_regime_id] if r.from_regime_id is not None and 0 <= r.from_regime_id < len(REGIME_NAMES) else None,
            "regime_id": r.to_regime_id,
            "regime_name": r.to_regime_name,
            "confidence": r.confidence,
            "duration_minutes": r.duration_minutes,
            "price": r.price_at_transition,
        }
        for r in rows
    ]


def get_regime_history(
    session: Session,
    symbol: str,
    interval: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    stmt = select(ModelPrediction).where(ModelPrediction.symbol == symbol)
    if interval:
        stmt = stmt.where(ModelPrediction.interval == interval)
    stmt = stmt.order_by(desc(ModelPrediction.timestamp)).limit(limit)
    rows = list(session.scalars(stmt))
    rows.reverse()
    return [
        {
            "time": (r.timestamp.replace(tzinfo=timezone.utc) if r.timestamp.tzinfo is None else r.timestamp).isoformat(),
            "symbol": r.symbol,
            "interval": r.interval,
            "regime_id": r.regime_id,
            "regime_name": r.regime_name,
            "confidence": r.confidence,
            "probabilities": [r.prob_bullish, r.prob_bearish, r.prob_sideways, r.prob_high_vol],
            "is_fallback": r.is_fallback,
        }
        for r in rows
    ]


def record_model_version(
    session: Session,
    version_tag: str,
    model_path: str,
    trained_symbol: str,
    interval: str,
    features: list[str],
    metrics: dict[str, Any],
    feature_importance: list[dict[str, Any]],
    train_rows: int,
    test_rows: int,
) -> ModelVersion:
    for row in session.scalars(select(ModelVersion).where(ModelVersion.is_active == True)):  # noqa: E712
        row.is_active = False

    existing = session.scalar(select(ModelVersion).where(ModelVersion.version_tag == version_tag))
    if existing is None:
        rec = ModelVersion(
            version_tag=version_tag,
            model_path=model_path,
            trained_symbol=trained_symbol,
            interval=interval,
            features_json=json.dumps(features),
            metrics_json=json.dumps(metrics),
            feature_importance_json=json.dumps(feature_importance),
            train_rows=train_rows,
            test_rows=test_rows,
            accuracy=_finite(metrics.get("accuracy")),
            f1_weighted=_finite(metrics.get("f1_weighted")),
            is_active=True,
        )
        session.add(rec)
    else:
        existing.model_path = model_path
        existing.trained_symbol = trained_symbol
        existing.interval = interval
        existing.features_json = json.dumps(features)
        existing.metrics_json = json.dumps(metrics)
        existing.feature_importance_json = json.dumps(feature_importance)
        existing.train_rows = train_rows
        existing.test_rows = test_rows
        existing.accuracy = _finite(metrics.get("accuracy"))
        existing.f1_weighted = _finite(metrics.get("f1_weighted"))
        existing.is_active = True
        rec = existing
    session.flush()
    return rec


def get_active_model_version(session: Session) -> dict[str, Any] | None:
    row = session.scalar(
        select(ModelVersion)
        .where(ModelVersion.is_active == True)  # noqa: E712
        .order_by(desc(ModelVersion.created_at))
    )
    if row is None:
        return None
    return {
        "id": row.id,
        "version_tag": row.version_tag,
        "model_path": row.model_path,
        "trained_symbol": row.trained_symbol,
        "interval": row.interval,
        "features": json.loads(row.features_json),
        "metrics": json.loads(row.metrics_json),
        "feature_importance": json.loads(row.feature_importance_json),
        "train_rows": row.train_rows,
        "test_rows": row.test_rows,
        "accuracy": row.accuracy,
        "f1_weighted": row.f1_weighted,
        "created_at": (row.created_at.replace(tzinfo=timezone.utc) if row.created_at.tzinfo is None else row.created_at).isoformat(),
    }


def log_provider_event(
    session: Session,
    provider: str,
    market: str,
    symbol: str,
    interval: str,
    status: str,
    message: str,
    latency_ms: float | None = None,
    bar_count: int = 0,
) -> None:
    session.add(
        DataProviderLog(
            provider=provider,
            market=market,
            symbol=symbol,
            interval=interval,
            status=status,
            message=message[:1000],
            latency_ms=_finite(latency_ms),
            bar_count=int(bar_count),
        )
    )


def get_recent_provider_logs(session: Session, limit: int = 25) -> list[dict[str, Any]]:
    rows = list(
        session.scalars(select(DataProviderLog).order_by(desc(DataProviderLog.created_at)).limit(limit))
    )
    return [
        {
            "provider": r.provider,
            "market": r.market,
            "symbol": r.symbol,
            "interval": r.interval,
            "status": r.status,
            "message": r.message,
            "latency_ms": r.latency_ms,
            "bar_count": r.bar_count,
            "created_at": (r.created_at.replace(tzinfo=timezone.utc) if r.created_at.tzinfo is None else r.created_at).isoformat(),
        }
        for r in rows
    ]
