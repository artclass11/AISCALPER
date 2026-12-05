from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import logging

from .broker import AlpacaPaperClient
from .config import (
    ENTRY_BUFFER_FRACTION,
    MAX_SPREAD_FRACTION,
    MAX_POSITION_NOTIONAL,
    MIN_AVG_DOLLAR_VOLUME,
    MIN_PRICE,
    MAX_VWAP_EXTENSION_PCT,
    RISK_FRACTION,
    TRAIL_PERCENT,
)


LOG = logging.getLogger("aiscalper.signals")


def _skip(symbol: str, reason: str) -> None:
    LOG.info("Skip %s: %s.", symbol, reason)
    return None


def number(value: Any, default: float = 0.0) -> float:
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def technical_confirmation(
    client: AlpacaPaperClient, symbol: str, direction: str
) -> dict[str, Any] | None:
    now = datetime.now(timezone.utc)
    ny_now = now.astimezone(ZoneInfo("America/New_York"))
    session_open = ny_now.replace(hour=9, minute=30, second=0, microsecond=0)
    if ny_now < session_open:
        return _skip(symbol, "regular session has not started")
    session_open_utc = session_open.astimezone(timezone.utc)
    quote = client.quote(symbol)
    bid, ask = number(quote.get("bp")), number(quote.get("ap"))
    quote_time = parse_time(quote.get("t"))
    if bid <= 0 or ask <= 0 or ask < bid or quote_time is None:
        return _skip(symbol, "invalid or incomplete bid/ask quote")
    if now - quote_time > timedelta(minutes=2):
        return _skip(symbol, "IEX quote is older than two minutes")

    mid = (bid + ask) / 2
    spread = (ask - bid) / mid
    if spread > MAX_SPREAD_FRACTION or mid < MIN_PRICE:
        return _skip(symbol, f"spread/price gate failed (spread={spread:.3%}, mid={mid:.2f})")

    # Compute VWAP from the start of the current regular session, not a short rolling window.
    minute_bars = client.bars(symbol, "1Min", session_open_utc, 1000)
    daily_bars = client.bars(symbol, "1Day", now - timedelta(days=35), 30)
    if len(minute_bars) < 10 or len(daily_bars) < 11:
        return _skip(symbol, "insufficient intraday or daily history")
    last_bar_time = parse_time(minute_bars[-1].get("t"))
    if last_bar_time is None or now - last_bar_time > timedelta(minutes=4):
        return _skip(symbol, "latest IEX minute bar is older than four minutes")

    ny_today = ny_now.date()
    completed_daily = []
    for row in daily_bars:
        stamp = parse_time(row.get("t"))
        if stamp and stamp.astimezone(ZoneInfo("America/New_York")).date() < ny_today:
            completed_daily.append(row)
    selected_daily = completed_daily[-20:]
    if len(selected_daily) < 10:
        return _skip(symbol, "fewer than ten completed daily bars for liquidity baseline")
    average_dollar_volume = sum(
        number(row.get("c")) * number(row.get("v")) for row in selected_daily
    ) / len(selected_daily)
    if average_dollar_volume < MIN_AVG_DOLLAR_VOLUME:
        return _skip(symbol, f"average dollar volume below ${MIN_AVG_DOLLAR_VOLUME:,.0f}")

    previous = minute_bars[-10:-5]
    recent = minute_bars[-5:]
    previous_volume = sum(number(row.get("v")) for row in previous)
    recent_volume = sum(number(row.get("v")) for row in recent)
    if previous_volume <= 0 or recent_volume < previous_volume * 1.05:
        return _skip(symbol, "recent five-minute volume did not expand")

    total_volume = sum(number(row.get("v")) for row in minute_bars)
    if total_volume <= 0:
        return _skip(symbol, "no usable regular-session volume")
    vwap = sum(
        number(row.get("vw"), number(row.get("c"))) * number(row.get("v"))
        for row in minute_bars
    ) / total_volume
    first_close = number(minute_bars[-10].get("c"))
    last_close = number(minute_bars[-1].get("c"))
    confirmed = (
        last_close > vwap and last_close > first_close
        if direction == "long"
        else last_close < vwap and last_close < first_close
    )
    if not confirmed:
        return _skip(symbol, f"{direction} trend is not aligned with VWAP")
    vwap_extension_pct = abs(last_close - vwap) / vwap * 100 if vwap > 0 else 999.0
    if vwap_extension_pct > MAX_VWAP_EXTENSION_PCT:
        return _skip(
            symbol,
            f"price is extended {vwap_extension_pct:.2f}% from VWAP (max {MAX_VWAP_EXTENSION_PCT:.2f}%)",
        )

    return {
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "spread_pct": spread * 100,
        "vwap": vwap,
        "last_close": last_close,
        "average_dollar_volume": average_dollar_volume,
        "volume_ratio": recent_volume / previous_volume,
        "vwap_extension_pct": vwap_extension_pct,
        "momentum_pct": (last_close / first_close - 1.0) * 100.0 if first_close else 0.0,
    }


def size_position(equity: float, reference_price: float, direction: str) -> tuple[int, float]:
    """Return whole-share quantity and a marketable-but-bounded limit price."""
    if equity <= 0 or reference_price <= 0:
        return 0, 0.0
    limit_price = reference_price * (
        1 + ENTRY_BUFFER_FRACTION if direction == "long"
        else 1 - ENTRY_BUFFER_FRACTION
    )
    risk_budget = equity * RISK_FRACTION
    risk_limited_notional = risk_budget / (TRAIL_PERCENT / 100)
    allowed_notional = min(MAX_POSITION_NOTIONAL, risk_limited_notional)
    quantity = math.floor(allowed_notional / limit_price)
    return max(0, quantity), round(limit_price, 2)
