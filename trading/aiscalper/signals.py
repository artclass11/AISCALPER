from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .broker import AlpacaPaperClient
from .config import (
    ENTRY_BUFFER_FRACTION,
    MAX_SPREAD_FRACTION,
    MAX_POSITION_NOTIONAL,
    MIN_AVG_DOLLAR_VOLUME,
    MIN_PRICE,
    RISK_FRACTION,
    TRAIL_PERCENT,
)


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


def technical_confirmation_diagnostic(
    client: AlpacaPaperClient, symbol: str, direction: str
) -> tuple[dict[str, Any] | None, str]:
    """Return the unchanged technical signal plus a stable reason code when rejected."""
    now = datetime.now(timezone.utc)
    ny_now = now.astimezone(ZoneInfo("America/New_York"))
    session_open = ny_now.replace(hour=9, minute=30, second=0, microsecond=0)
    if ny_now < session_open:
        return None, "before_regular_session_open"
    session_open_utc = session_open.astimezone(timezone.utc)

    quote = client.quote(symbol)
    bid, ask = number(quote.get("bp")), number(quote.get("ap"))
    quote_time = parse_time(quote.get("t"))
    if bid <= 0 or ask <= 0 or ask < bid or quote_time is None:
        return None, "invalid_or_missing_quote"
    if now - quote_time > timedelta(minutes=2):
        return None, "quote_older_than_2m"

    mid = (bid + ask) / 2
    spread = (ask - bid) / mid
    if spread > MAX_SPREAD_FRACTION:
        return None, "spread_above_0_20pct"
    if mid < MIN_PRICE:
        return None, "price_below_minimum"

    # Compute VWAP from the start of the current regular session, not a short rolling window.
    minute_bars = client.bars(symbol, "1Min", session_open_utc, 1000)
    daily_bars = client.bars(symbol, "1Day", now - timedelta(days=35), 30)
    if len(minute_bars) < 10:
        return None, "fewer_than_10_session_minute_bars"
    if len(daily_bars) < 10:
        return None, "fewer_than_10_daily_bars"

    last_bar_time = parse_time(minute_bars[-1].get("t"))
    if last_bar_time is None or now - last_bar_time > timedelta(minutes=4):
        return None, "latest_minute_bar_stale_or_invalid"

    selected_daily = daily_bars[-20:]
    average_dollar_volume = sum(
        number(row.get("c")) * number(row.get("v")) for row in selected_daily
    ) / len(selected_daily)
    if average_dollar_volume < MIN_AVG_DOLLAR_VOLUME:
        return None, "average_daily_dollar_volume_below_25m"

    previous = minute_bars[-10:-5]
    recent = minute_bars[-5:]
    previous_volume = sum(number(row.get("v")) for row in previous)
    recent_volume = sum(number(row.get("v")) for row in recent)
    if previous_volume <= 0:
        return None, "previous_5m_volume_is_zero"
    if recent_volume < previous_volume * 1.05:
        return None, "recent_volume_surge_below_1_05x"

    total_volume = sum(number(row.get("v")) for row in minute_bars)
    if total_volume <= 0:
        return None, "regular_session_volume_is_zero"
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
        return None, "price_not_confirmed_against_vwap_and_trend"

    return {
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "spread_pct": spread * 100,
        "vwap": vwap,
        "last_close": last_close,
        "average_dollar_volume": average_dollar_volume,
        "volume_ratio": recent_volume / previous_volume,
    }, "passed"


def technical_confirmation(
    client: AlpacaPaperClient, symbol: str, direction: str
) -> dict[str, Any] | None:
    """Backward-compatible signal-only interface."""
    signal, _reason = technical_confirmation_diagnostic(client, symbol, direction)
    return signal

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
