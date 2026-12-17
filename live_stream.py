"""WebSocket connection manager and live market update coordinator."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable

import httpx
import websockets
from fastapi import WebSocket

from config import (
    ALPACA_API_KEY,
    ALPACA_DATA_FEED,
    ALPACA_SECRET_KEY,
    LIVE_POLL_SECONDS,
    SYMBOL_SPECS,
    UPSTOX_ACCESS_TOKEN,
)

logger = logging.getLogger("regimex.ws")


class LiveStreamManager:
    """Manages client dashboard WebSockets and upstream provider feeds."""

    def __init__(self, snapshot_builder: Callable[[str, str, bool], dict[str, Any]]) -> None:
        self._snapshot_builder = snapshot_builder
        self._clients: dict[WebSocket, tuple[str, str]] = {}
        self._lock = asyncio.Lock()
        self._poll_task: asyncio.Task[None] | None = None
        self._alpaca_task: asyncio.Task[None] | None = None
        self._upstox_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._live_ticks: dict[str, dict[str, Any]] = {}

    @property
    def active_connections(self) -> int:
        return len(self._clients)

    def stream_status(self) -> dict[str, Any]:
        return {
            "websocket_clients": len(self._clients),
            "alpaca_ws_configured": bool(ALPACA_API_KEY and ALPACA_SECRET_KEY),
            "upstox_ws_configured": bool(UPSTOX_ACCESS_TOKEN),
            "alpaca_ws_active": self._alpaca_task is not None and not self._alpaca_task.done(),
            "upstox_ws_active": self._upstox_task is not None and not self._upstox_task.done(),
            "latest_live_ticks": dict(self._live_ticks),
        }

    async def start(self) -> None:
        self._stop_event.clear()
        if self._poll_task is None or self._poll_task.done():
            self._poll_task = asyncio.create_task(self._broadcast_loop(), name="regimex-ws-poll")
        if ALPACA_API_KEY and ALPACA_SECRET_KEY and (self._alpaca_task is None or self._alpaca_task.done()):
            self._alpaca_task = asyncio.create_task(self._alpaca_stream_loop(), name="regimex-alpaca-ws")
        if UPSTOX_ACCESS_TOKEN and (self._upstox_task is None or self._upstox_task.done()):
            self._upstox_task = asyncio.create_task(self._upstox_stream_loop(), name="regimex-upstox-ws")

    async def stop(self) -> None:
        self._stop_event.set()
        for task in (self._poll_task, self._alpaca_task, self._upstox_task):
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        async with self._lock:
            self._clients.clear()

    async def connect(self, websocket: WebSocket, symbol: str, interval: str) -> None:
        await websocket.accept()
        async with self._lock:
            self._clients[websocket] = (symbol, interval)

    async def update_subscription(self, websocket: WebSocket, symbol: str, interval: str) -> None:
        async with self._lock:
            if websocket in self._clients:
                self._clients[websocket] = (symbol, interval)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._clients.pop(websocket, None)

    async def send_snapshot(self, websocket: WebSocket, symbol: str, interval: str, force_refresh: bool = False) -> None:
        try:
            payload = await asyncio.to_thread(self._snapshot_builder, symbol, interval, force_refresh)
            await websocket.send_json({"type": "dashboard_update", "data": payload})
        except Exception as exc:
            await websocket.send_json({
                "type": "provider_error",
                "symbol": symbol,
                "interval": interval,
                "detail": str(exc),
            })

    async def _broadcast_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=max(5, LIVE_POLL_SECONDS))
                break
            except asyncio.TimeoutError:
                pass

            async with self._lock:
                pairs = list(self._clients.items())

            if not pairs:
                continue

            # Group by (symbol, interval) so we compute once per active pair
            grouped: dict[tuple[str, str], list[WebSocket]] = {}
            for ws, key in pairs:
                grouped.setdefault(key, []).append(ws)

            for (symbol, interval), sockets in grouped.items():
                try:
                    payload = await asyncio.to_thread(self._snapshot_builder, symbol, interval, True)
                    msg = {"type": "dashboard_update", "data": payload}
                except Exception as exc:
                    msg = {
                        "type": "provider_error",
                        "symbol": symbol,
                        "interval": interval,
                        "detail": str(exc),
                    }
                stale_sockets: list[WebSocket] = []
                for ws in sockets:
                    try:
                        await ws.send_json(msg)
                    except Exception:
                        stale_sockets.append(ws)
                for ws in stale_sockets:
                    await self.disconnect(ws)

    async def _broadcast_tick(self, symbol: str, tick: dict[str, Any]) -> None:
        self._live_ticks[symbol] = tick
        async with self._lock:
            targets = [ws for ws, (sym, _int) in self._clients.items() if sym == symbol]
        for ws in targets:
            try:
                await ws.send_json({"type": "live_tick", "symbol": symbol, "tick": tick})
            except Exception:
                await self.disconnect(ws)

    async def _alpaca_stream_loop(self) -> None:
        ws_url = f"wss://stream.data.alpaca.markets/v2/{ALPACA_DATA_FEED}"
        us_tickers = {
            spec.alpaca_symbol: key
            for key, spec in SYMBOL_SPECS.items()
            if spec.market == "US" and spec.alpaca_symbol
        }
        if not us_tickers:
            return
        while not self._stop_event.is_set():
            try:
                async with websockets.connect(ws_url, ping_interval=20, ping_timeout=20) as ws:
                    await ws.recv()  # connected greeting
                    await ws.send(json.dumps({
                        "action": "auth",
                        "key": ALPACA_API_KEY,
                        "secret": ALPACA_SECRET_KEY,
                    }))
                    auth_resp = await ws.recv()
                    if "error" in auth_resp.lower():
                        logger.warning("Alpaca WS auth error: %s", auth_resp)
                        await asyncio.sleep(30)
                        continue
                    await ws.send(json.dumps({
                        "action": "subscribe",
                        "bars": list(us_tickers.keys()),
                    }))
                    while not self._stop_event.is_set():
                        raw = await asyncio.wait_for(ws.recv(), timeout=60)
                        events = json.loads(raw)
                        if not isinstance(events, list):
                            events = [events]
                        for ev in events:
                            if ev.get("T") == "b" and ev.get("S") in us_tickers:
                                sym_key = us_tickers[ev["S"]]
                                await self._broadcast_tick(sym_key, {
                                    "time": ev.get("t"),
                                    "open": ev.get("o"),
                                    "high": ev.get("h"),
                                    "low": ev.get("l"),
                                    "close": ev.get("c"),
                                    "volume": ev.get("v", 0),
                                    "provider": "alpaca_ws",
                                })
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("Alpaca WS stream reconnecting after error: %s", exc)
                await asyncio.sleep(15)

    async def _upstox_stream_loop(self) -> None:
        in_instruments = {
            spec.upstox_instrument: key
            for key, spec in SYMBOL_SPECS.items()
            if spec.market == "IN" and spec.upstox_instrument
        }
        if not in_instruments:
            return
        while not self._stop_event.is_set():
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get(
                        "https://api.upstox.com/v3/feed/market-data-feeder/authorize",
                        headers={
                            "Accept": "application/json",
                            "Authorization": f"Bearer {UPSTOX_ACCESS_TOKEN}",
                        },
                    )
                    if resp.status_code != 200:
                        await asyncio.sleep(30)
                        continue
                    ws_uri = resp.json().get("data", {}).get("authorized_redirect_uri")
                    if not ws_uri:
                        await asyncio.sleep(30)
                        continue

                async with websockets.connect(ws_uri, ping_interval=20, ping_timeout=20) as ws:
                    sub_payload = {
                        "guid": "regimex-feed",
                        "method": "sub",
                        "data": {
                            "mode": "ltpc",
                            "instrumentKeys": list(in_instruments.keys()),
                        },
                    }
                    await ws.send(json.dumps(sub_payload).encode("utf-8"))
                    while not self._stop_event.is_set():
                        msg = await asyncio.wait_for(ws.recv(), timeout=60)
                        if isinstance(msg, str):
                            data = json.loads(msg)
                            feeds = data.get("feeds", {})
                            for inst_key, feed_obj in feeds.items():
                                if inst_key in in_instruments:
                                    ltpc = feed_obj.get("ltpc", {})
                                    if "ltp" in ltpc:
                                        await self._broadcast_tick(in_instruments[inst_key], {
                                            "close": ltpc.get("ltp"),
                                            "time": ltpc.get("ltt"),
                                            "provider": "upstox_ws",
                                        })
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("Upstox WS stream reconnecting after error: %s", exc)
                await asyncio.sleep(20)
