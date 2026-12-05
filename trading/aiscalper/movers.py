from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .broker import AlpacaPaperClient
from .config import MAX_MOVER_CHANGE_PCT, MIN_MOVER_CHANGE_PCT, MOVER_TOP

LOG = logging.getLogger("aiscalper.movers")
NY = ZoneInfo("America/New_York")

# Free IEX fallback universe. The SIP screener is preferred when entitled;
# this curated list is not presented as whole-market coverage.
MOMENTUM_WATCHLIST = (
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AVGO",
    "AMD", "NFLX", "ORCL", "CRM", "PLTR", "CRWD", "FTNT", "PANW",
    "SNOW", "NOW", "MDB", "DDOG", "NET", "SMCI", "MU", "QCOM",
    "ARM", "MRVL", "INTC", "MSTR", "COIN", "HOOD", "RKLB", "ASTS",
    "IONQ", "NBIS", "CRWV", "MPWR", "ALAB", "TER", "CAT", "DE",
    "BA", "GE", "HON", "GS", "JPM", "V", "MA", "AXP", "WMT",
    "COST", "TGT", "HD", "MCD", "KO", "PEP", "JNJ", "LLY",
    "MRNA", "REGN", "GILD", "VRTX", "AMGN", "MRK", "ABBV",
    "NKE", "DIS", "UBER", "ABNB", "BKNG", "ADI", "TXN", "AMAT",
    "LRCX", "KLAC", "CEG", "VST", "XOM", "CVX", "TSM", "ASML",
    "RIVN", "F", "GM", "DASH", "SHOP", "TTD", "RBLX", "AFRM",
    "SOFI", "DKNG", "APP", "AXON", "CPRT", "CTAS", "TRI", "SHW",
    "MMM", "CSCO", "IBM", "ADBE", "SPY", "QQQ", "IWM", "SMH",
)


def _number(value: Any) -> float:
    try:
        result = float(value)
        return result if result == result and abs(result) != float("inf") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _valid_symbol(value: Any) -> str:
    symbol = str(value or "").strip().upper()
    return symbol if re.fullmatch(r"[A-Z][A-Z0-9.]{0,9}", symbol) else ""


def _candidate(
    symbol: str, direction: str, change_pct: float, price: float, now: datetime,
    active: bool = False, relative_volume: float | None = None,
    discovery: str = "alpaca_screener",
) -> dict[str, Any]:
    absolute_move = abs(change_pct)
    score = 6 + int(absolute_move >= 2.5) + int(absolute_move >= 4.5)
    score += int(active) + int(relative_volume is not None and relative_volume >= 1.5)
    score = min(10, score)
    session_date = now.astimezone(NY).date().isoformat()
    event_id = hashlib.sha256(
        f"market-mover|{session_date}|{symbol}|{direction}".encode()
    ).hexdigest()[:16]
    activity = "top-volume activity" if active else "market-mover ranking"
    rvol_text = f"; relative volume {relative_volume:.2f}x" if relative_volume is not None else ""
    return {
        "event_id": event_id, "symbol": symbol, "direction": direction,
        "category": "market_momentum", "candidate_type": "market_mover",
        "score": score,
        "headline": f"Market momentum: {symbol} {change_pct:+.2f}% today",
        "published_at": now.astimezone(timezone.utc).isoformat(),
        "news_domains": [], "primary_sources": [], "source_urls": [],
        "market_change_pct": round(change_pct, 3),
        "relative_volume": round(relative_volume, 3) if relative_volume is not None else None,
        "discovery": discovery,
        "score_reason": f"{change_pct:+.2f}% daily move; {activity}{rvol_text}",
        "price": round(price, 4),
    }


def candidates_from_screener(
    movers: dict[str, Any], actives: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Convert ranked gainers/losers into directional watch candidates."""
    observed_at = now or datetime.now(timezone.utc)
    active_rows = (actives or {}).get("most_actives", []) or []
    active_symbols = {
        _valid_symbol(row.get("symbol"))
        for row in active_rows if isinstance(row, dict)
    }
    active_symbols.discard("")
    results: dict[tuple[str, str], dict[str, Any]] = {}
    for key, direction in (("gainers", "long"), ("losers", "short")):
        for row in (movers.get(key, []) or []):
            if not isinstance(row, dict):
                continue
            symbol = _valid_symbol(row.get("symbol"))
            price = _number(row.get("price"))
            change_pct = _number(row.get("percent_change"))
            absolute_move = abs(change_pct)
            if not symbol or price < 5:
                continue
            if not (MIN_MOVER_CHANGE_PCT <= absolute_move <= MAX_MOVER_CHANGE_PCT):
                continue
            if change_pct == 0:
                change_pct = absolute_move if direction == "long" else -absolute_move
            item = _candidate(
                symbol, direction, change_pct, price, observed_at,
                active=symbol in active_symbols,
            )
            key_tuple = (symbol, direction)
            if key_tuple not in results or item["score"] > results[key_tuple]["score"]:
                results[key_tuple] = item
    return sorted(
        results.values(),
        key=lambda item: (item["score"], abs(item["market_change_pct"])),
        reverse=True,
    )


def _bar_time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def candidates_from_watchlist_bars(
    bars_by_symbol: dict[str, list[dict[str, Any]]],
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """IEX fallback: rank a liquid watchlist from today's partial daily bars."""
    observed_at = now or datetime.now(timezone.utc)
    today_ny = observed_at.astimezone(NY).date()
    results = []
    for raw_symbol, rows in (bars_by_symbol or {}).items():
        symbol = _valid_symbol(raw_symbol)
        if not symbol or not isinstance(rows, list) or len(rows) < 11:
            continue
        dated = []
        for row in rows:
            stamp = _bar_time(row.get("t"))
            if stamp:
                dated.append((stamp.astimezone(NY).date(), row))
        today_rows = [row for day, row in dated if day == today_ny]
        prior_rows = [row for day, row in dated if day < today_ny]
        if not today_rows or len(prior_rows) < 10:
            continue
        current = today_rows[-1]
        previous = prior_rows[-1]
        price = _number(current.get("c"))
        previous_close = _number(previous.get("c"))
        current_volume = _number(current.get("v"))
        baseline = prior_rows[-20:]
        average_volume = sum(_number(row.get("v")) for row in baseline) / len(baseline)
        average_dollar_volume = sum(
            _number(row.get("c")) * _number(row.get("v")) for row in baseline
        ) / len(baseline)
        if price < 5 or previous_close <= 0 or average_volume <= 0:
            continue
        if average_dollar_volume < 25_000_000:
            continue
        change_pct = (price / previous_close - 1.0) * 100.0
        if not (MIN_MOVER_CHANGE_PCT <= abs(change_pct) <= MAX_MOVER_CHANGE_PCT):
            continue
        ny_now = observed_at.astimezone(NY)
        minutes_elapsed = max(20, min(390, (ny_now.hour * 60 + ny_now.minute) - 570))
        relative_volume = (current_volume / average_volume) / (minutes_elapsed / 390.0)
        direction = "long" if change_pct > 0 else "short"
        results.append(_candidate(
            symbol, direction, change_pct, price, observed_at,
            relative_volume=relative_volume, discovery="iex_watchlist_fallback",
        ))
    return sorted(
        results,
        key=lambda item: (item["score"], abs(item["market_change_pct"])),
        reverse=True,
    )


def fetch_market_mover_candidates(
    client: AlpacaPaperClient, now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Use Alpaca's full screener when entitled; otherwise use the free IEX watchlist."""
    observed_at = now or datetime.now(timezone.utc)
    movers: dict[str, Any] = {}
    actives: dict[str, Any] = {}
    try:
        movers = client.market_movers(top=MOVER_TOP)
    except Exception as exc:
        LOG.warning("Alpaca market-movers screener unavailable (%s); trying IEX fallback.", str(exc)[:240])
    try:
        actives = client.most_actives(top=MOVER_TOP, by="volume")
    except Exception as exc:
        LOG.warning("Alpaca most-active screener unavailable (%s); continuing without activity ranking.", str(exc)[:240])
    candidates = candidates_from_screener(movers, actives, observed_at)
    if candidates:
        LOG.info("Market-movers scan: %d qualified candidates from Alpaca SIP screener.", len(candidates))
        return candidates
    LOG.info(
        "No qualified Alpaca screener candidates; scanning %d liquid symbols on free IEX data.",
        len(MOMENTUM_WATCHLIST),
    )
    try:
        bars = client.daily_bars_batch(
            list(MOMENTUM_WATCHLIST),
            start=observed_at - timedelta(days=40),
            limit=5000,
        )
    except Exception as exc:
        LOG.warning("IEX watchlist scan unavailable (%s).", str(exc)[:240])
        return []
    fallback = candidates_from_watchlist_bars(bars, observed_at)
    LOG.info("IEX watchlist momentum scan: %d qualified candidates.", len(fallback))
    return fallback
