from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .broker import AlpacaPaperClient, BrokerError
from .config import (
    BOT_PREFIX,
    EMERGENCY_PREFIX,
    ENTRY_FILL_WAIT_SECONDS,
    ENTRY_POLL_SECONDS,
    ENTRY_PREFIX,
    MAX_CONCURRENT_POSITIONS,
    MAX_DAILY_ENTRIES,
    TARGET_DAILY_ENTRIES,
    DAILY_REPORT_AFTER_HOUR_NY,
    DAILY_REPORT_AFTER_MINUTE_NY,
    MIN_IMPACT_SCORE,
    MIN_MOVER_SCORE,
    STATE_PATH,
    STOP_PREFIX,
    TRAIL_PERCENT,
)
from .news import high_impact_candidates
from .movers import fetch_market_mover_candidates
from .signals import number, parse_time, size_position, technical_confirmation
from .social import (
    publish_pending_closed_trades,
    publish_pending_daily_reports,
    publish_pending_open_trades,
)
from .config import RISK_FRACTION, MAX_POSITION_NOTIONAL

LOG = logging.getLogger("aiscalper")
NY = ZoneInfo("America/New_York")
OPEN_ORDER_STATES = {
    "new", "accepted", "pending_new", "partially_filled",
    "accepted_for_bidding", "pending_review", "held",
}
TERMINAL_ORDER_STATES = {
    "filled", "canceled", "rejected", "expired", "done_for_day",
}


class EngineError(RuntimeError):
    pass


def make_client_order_id(prefix: str, trade_id: str) -> str:
    return (prefix + trade_id)[:48]


def state_cipher() -> Fernet:
    key = os.getenv("AISCALPER_STATE_KEY", "").strip()
    if not key:
        raise EngineError("Missing AISCALPER_STATE_KEY; configure encrypted state before trading.")
    try:
        return Fernet(key.encode())
    except ValueError as exc:
        raise EngineError("AISCALPER_STATE_KEY is not a valid Fernet key.") from exc


def load_state() -> dict[str, Any]:
    cipher = state_cipher()
    if not STATE_PATH.exists():
        return {
            "schema_version": 1,
            "active_trades": [],
            "closed_trades": [],
            "processed_events": [],
            "daily_reports": [],
            "research_events": [],
        }
    try:
        plaintext = cipher.decrypt(STATE_PATH.read_bytes()).decode("utf-8")
        state = json.loads(plaintext)
    except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EngineError("Encrypted trade ledger cannot be authenticated; refusing to trade.") from exc
    if state.get("schema_version") != 1:
        raise EngineError("Unknown state schema; refusing to overwrite the ledger.")
    state.setdefault("daily_reports", [])  # Backward-compatible upgrade from ledger schema v1.
    state.setdefault("research_events", [])  # Additive research journal; existing ledgers remain readable.
    for key in ("active_trades", "closed_trades", "processed_events", "daily_reports", "research_events"):
        if not isinstance(state.get(key), list):
            raise EngineError(f"Invalid state file: {key} must be a list.")
    return state


def save_state(state: dict[str, Any]) -> None:
    cipher = state_cipher()
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = STATE_PATH.with_suffix(".tmp")
    payload = json.dumps(state, indent=2, sort_keys=True).encode("utf-8")
    temp.write_bytes(cipher.encrypt(payload))
    temp.replace(STATE_PATH)


def record_research_candidates(
    state: dict[str, Any],
    candidates: list[dict[str, Any]],
    now: datetime | None = None,
) -> None:
    """Persist newly discovered catalysts and refresh sightings without duplicating events."""
    observed_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    events = state.setdefault("research_events", [])
    by_id = {row.get("event_id"): row for row in events if row.get("event_id")}

    for candidate in candidates:
        event_id = str(candidate.get("event_id", "")).strip()
        if not event_id:
            continue
        existing = by_id.get(event_id)
        if existing is not None:
            existing["last_seen_at"] = observed_at
            existing["observations"] = int(existing.get("observations", 1)) + 1
            continue

        event = {
            "event_id": event_id,
            "candidate_type": candidate.get("candidate_type", "news_catalyst"),
            "symbol": candidate.get("symbol"),
            "direction": candidate.get("direction"),
            "category": candidate.get("category"),
            "score": candidate.get("score"),
            "headline": candidate.get("headline"),
            "published_at": candidate.get("published_at"),
            "first_seen_at": observed_at,
            "last_seen_at": observed_at,
            "observations": 1,
            "news_domains": candidate.get("news_domains", []),
            "primary_sources": candidate.get("primary_sources", []),
            "source_urls": candidate.get("source_urls", []),
        }
        events.append(event)
        by_id[event_id] = event

    state["research_events"] = events[-300:]


def wait_for_entry(client: AlpacaPaperClient, order_id: str) -> dict[str, Any]:
    """Wait for a fill; if timed out, require broker-confirmed cancellation."""
    deadline = time.monotonic() + ENTRY_FILL_WAIT_SECONDS
    order = client.get_order(order_id)
    while order.get("status") not in TERMINAL_ORDER_STATES and time.monotonic() < deadline:
        time.sleep(ENTRY_POLL_SECONDS)
        order = client.get_order(order_id)

    if order.get("status") not in TERMINAL_ORDER_STATES:
        try:
            client.cancel_order(order_id)
        except BrokerError:
            # A failed cancel response is ambiguous; keep polling the broker state.
            LOG.exception("Entry cancel request failed for %s; verifying order state.", order_id)

        cancel_deadline = time.monotonic() + 15
        while order.get("status") not in TERMINAL_ORDER_STATES and time.monotonic() < cancel_deadline:
            time.sleep(2)
            order = client.get_order(order_id)

        if order.get("status") not in TERMINAL_ORDER_STATES:
            raise EngineError(
                f"Entry order {order_id} remains non-terminal after cancellation; "
                "halting to avoid an unmanaged late fill."
            )
    return order


def place_protective_stop(
    client: AlpacaPaperClient,
    symbol: str,
    side: str,
    qty: float,
    trade_id: str,
) -> dict[str, Any]:
    if qty <= 0:
        raise EngineError("Cannot protect a zero-quantity position.")
    is_long = side == "long"
    client_order_id = make_client_order_id(STOP_PREFIX, trade_id)
    payload = {
        "symbol": symbol,
        "qty": f"{qty:.0f}",
        "side": "sell" if is_long else "buy",
        "type": "trailing_stop",
        "time_in_force": "gtc",
        "trail_percent": f"{TRAIL_PERCENT:.2f}",
        "position_intent": "sell_to_close" if is_long else "buy_to_close",
        "client_order_id": client_order_id,
    }
    try:
        submitted = client.create_order(payload)
    except BrokerError:
        # A timed-out POST may have reached Alpaca; reconcile its deterministic client ID.
        verified = client.get_order_by_client_id(client_order_id)
    else:
        verified = client.get_order(submitted["id"])

    expected_side = "sell" if is_long else "buy"
    valid_status = verified.get("status") in {
        "new", "accepted", "accepted_for_bidding", "partially_filled"
    }
    valid_order = (
        valid_status
        and verified.get("symbol") == symbol
        and verified.get("side") == expected_side
        and verified.get("type") == "trailing_stop"
        and verified.get("time_in_force") == "gtc"
        and abs(number(verified.get("qty")) - qty) <= 1e-6
        and abs(number(verified.get("trail_percent")) - TRAIL_PERCENT) < 1e-6
    )
    if not valid_order:
        raise EngineError(
            "Trailing stop could not be verified as an active matching GTC order "
            f"for {symbol}; broker status={verified.get('status')!r}."
        )
    return verified


def emergency_close(
    client: AlpacaPaperClient,
    symbol: str,
    side: str,
    qty: float,
    trade_id: str,
) -> dict[str, Any]:
    client_order_id = make_client_order_id(EMERGENCY_PREFIX, trade_id)
    payload = {
        "symbol": symbol,
        "qty": f"{qty:.0f}",
        "side": "sell" if side == "long" else "buy",
        "type": "market",
        "time_in_force": "day",
        "position_intent": "sell_to_close" if side == "long" else "buy_to_close",
        "client_order_id": client_order_id,
    }
    try:
        submitted = client.create_order(payload)
    except BrokerError:
        return client.get_order_by_client_id(client_order_id)
    return client.get_order(submitted["id"])


def trade_pnl(trade: dict[str, Any], exit_price: float, exit_qty: float) -> tuple[float, float]:
    entry = number(trade.get("entry_price"))
    qty = min(number(trade.get("qty")), exit_qty)
    if entry <= 0 or qty <= 0 or exit_price <= 0:
        raise EngineError("Cannot calculate P/L without verified entry and exit fills.")
    gross = (
        (exit_price - entry) * qty
        if trade["side"] == "long"
        else (entry - exit_price) * qty
    )
    notional = entry * qty
    return gross, (gross / notional * 100) if notional else 0.0


def reconcile_trades(
    client: AlpacaPaperClient,
    state: dict[str, Any],
    positions: list[dict[str, Any]],
    account: dict[str, Any] | None = None,
) -> bool:
    """Verify every active position has a live stop; return False on unsafe conditions."""
    position_map = {p["symbol"]: p for p in positions}
    safe_to_enter = True

    tracked_symbols = {trade.get("symbol") for trade in state["active_trades"]}
    for position in positions:
        symbol = position.get("symbol")
        if symbol and symbol not in tracked_symbols:
            LOG.critical(
                "Found untracked Alpaca position %s (qty=%s); halting new entries for manual reconciliation.",
                symbol, position.get("qty"),
            )
            safe_to_enter = False

    for trade in list(state["active_trades"]):
        symbol = trade["symbol"]
        position = position_map.get(symbol)
        if position:
            qty_now = abs(number(position.get("qty")))
            emergency_id = trade.get("emergency_order_id")
            if emergency_id:
                try:
                    emergency = client.get_order(emergency_id)
                except BrokerError:
                    LOG.critical("Cannot verify emergency close for %s.", symbol)
                    safe_to_enter = False
                    continue
                if emergency.get("status") in OPEN_ORDER_STATES:
                    LOG.error("Emergency close remains pending for %s.", symbol)
                    safe_to_enter = False
                    continue
                if emergency.get("status") == "filled":
                    # Position snapshot may lag one poll; do not layer another exit.
                    safe_to_enter = False
                    continue

            stop = None
            if trade.get("stop_order_id"):
                try:
                    stop = client.get_order(trade["stop_order_id"])
                except BrokerError:
                    stop = None

            if stop and stop.get("status") in {"pending_cancel", "pending_replace", "filled"}:
                LOG.error(
                    "Trailing stop for %s is %s while position is still visible; holding new entries.",
                    symbol, stop.get("status"),
                )
                safe_to_enter = False
                continue
            if stop and stop.get("status") in OPEN_ORDER_STATES:
                expected_side = "sell" if trade["side"] == "long" else "buy"
                stop_qty = number(stop.get("qty"))
                stop_filled_qty = number(stop.get("filled_qty"))
                remaining_stop_qty = max(0.0, stop_qty - stop_filled_qty)
                quantity_matches = abs(remaining_stop_qty - qty_now) <= max(1e-6, qty_now * 1e-6)
                valid_stop = (
                    stop.get("type") == "trailing_stop"
                    and stop.get("side") == expected_side
                    and abs(number(stop.get("trail_percent")) - TRAIL_PERCENT) < 1e-6
                    and quantity_matches
                )
                if valid_stop:
                    continue
                LOG.error("Existing stop for %s does not match position protection; halting entries.", symbol)
                safe_to_enter = False
                continue

            LOG.warning("No active protective stop for %s; re-establishing paper protection.", symbol)
            try:
                replacement = place_protective_stop(
                    client, symbol, trade["side"], qty_now, trade["trade_id"]
                )
                trade["stop_order_id"] = replacement["id"]
                trade.pop("emergency_order_id", None)
                trade["status"] = "protected"
            except Exception:
                LOG.exception("Could not re-establish trailing stop for %s.", symbol)
                safe_to_enter = False
                try:
                    emergency = emergency_close(
                        client, symbol, trade["side"], qty_now, trade["trade_id"]
                    )
                    trade["emergency_order_id"] = emergency.get("id")
                    trade["status"] = "emergency_close_submitted"
                except Exception:
                    trade["status"] = "unprotected_critical"
                    LOG.critical("CRITICAL: %s position is not confirmed protected or closed.", symbol)
            continue

        # No position remains: only a fully confirmed close fill can be reported.
        close_id = trade.get("emergency_order_id") or trade.get("stop_order_id")
        if not close_id:
            trade["close_status"] = "reconciliation_required"
            safe_to_enter = False
            continue
        try:
            exit_order = client.get_order(close_id)
        except BrokerError:
            trade["close_status"] = "reconciliation_required"
            safe_to_enter = False
            continue
        exit_qty = number(exit_order.get("filled_qty"))
        exit_price = number(exit_order.get("filled_avg_price"))
        if exit_order.get("status") != "filled" or exit_qty + 1e-8 < number(trade.get("qty")):
            trade["close_status"] = "reconciliation_required"
            LOG.error("Position %s disappeared without a fully verified exit fill.", symbol)
            safe_to_enter = False
            continue

        pnl, pct = trade_pnl(trade, exit_price, exit_qty)
        state["closed_trades"].append({
            **trade,
            "exit_order_id": exit_order["id"],
            "exit_price": exit_price,
            "exit_qty": exit_qty,
            "closed_at": exit_order.get("filled_at") or datetime.now(timezone.utc).isoformat(),
            "realized_pnl": round(pnl, 2),
            "realized_pnl_pct": round(pct, 2),
            "paper_equity_at_exit": round(number(account.get("equity")), 2) if account else None,
            "paper_cash_at_exit": round(number(account.get("cash")), 2) if account else None,
            "paper_buying_power_at_exit": round(number(account.get("buying_power")), 2) if account else None,
            "buffer_status": "waiting_for_buffer_credentials",
        })
        state["active_trades"].remove(trade)
        LOG.info(
            "Verified close %s %s: realized P/L USD %.2f (%.2f%%).",
            symbol, trade["side"], pnl, pct,
        )

    state["closed_trades"] = state["closed_trades"][-200:]
    state["processed_events"] = state["processed_events"][-500:]
    return safe_to_enter


def enter_trade(
    client: AlpacaPaperClient,
    candidate: dict[str, Any],
    signal: dict[str, Any],
    account: dict[str, Any],
    state: dict[str, Any],
) -> bool:
    symbol = candidate["symbol"]
    side = candidate["direction"]
    asset = client.asset(symbol)
    if asset.get("status") != "active" or asset.get("tradable") is not True:
        LOG.info("Skip %s: asset is not active and tradable.", symbol)
        return False
    if side == "short" and not (
        asset.get("shortable") is True and asset.get("easy_to_borrow") is True
    ):
        LOG.info("Skip %s: shortable and easy-to-borrow status not confirmed.", symbol)
        return False

    reference_price = signal["ask"] if side == "long" else signal["bid"]
    qty, limit_price = size_position(number(account.get("equity")), reference_price, side)
    if qty < 1:
        LOG.info("Skip %s: risk-sized order is below one whole share.", symbol)
        return False

    trade_id = hashlib.sha256(
        f'{candidate["event_id"]}|{symbol}|{side}'.encode()
    ).hexdigest()[:20]
    entry_client_id = make_client_order_id(ENTRY_PREFIX, trade_id)
    payload = {
        "symbol": symbol,
        "qty": str(qty),
        "side": "buy" if side == "long" else "sell",
        "type": "limit",
        "time_in_force": "day",
        "limit_price": f"{limit_price:.2f}",
        "position_intent": "buy_to_open" if side == "long" else "sell_to_open",
        "client_order_id": entry_client_id,
    }
    try:
        submitted = client.create_order(payload)
    except BrokerError:
        # Never blindly retry an ambiguous order POST.
        submitted = client.get_order_by_client_id(entry_client_id)

    LOG.info(
        "Submitted paper entry %s %s qty=%s impact=%s/10.",
        side, symbol, qty, candidate["score"],
    )
    state["processed_events"].append(candidate["event_id"])
    final_order = wait_for_entry(client, submitted["id"])
    filled_qty = number(final_order.get("filled_qty"))
    average_fill = number(final_order.get("filled_avg_price"))
    if filled_qty <= 0 or average_fill <= 0:
        LOG.info("No fill for %s; status=%s.", symbol, final_order.get("status"))
        return True

    trade = {
        "trade_id": trade_id,
        "symbol": symbol,
        "side": side,
        "qty": filled_qty,
        "entry_price": average_fill,
        "entry_order_id": final_order["id"],
        "entry_client_order_id": entry_client_id,
        "entry_filled_at": final_order.get("filled_at") or datetime.now(timezone.utc).isoformat(),
        "headline": candidate["headline"],
        "impact_score": candidate["score"],
        "impact_category": candidate["category"],
        "candidate_type": candidate.get("candidate_type", "news_catalyst"),
        "market_change_pct": candidate.get("market_change_pct"),
        "relative_volume": candidate.get("relative_volume"),
        "news_domains": candidate["news_domains"],
        "primary_sources": candidate["primary_sources"],
        "source_urls": candidate["source_urls"],
        "confirmation": signal,
        "stop_order_id": None,
        "status": "open",
    }

    try:
        stop = place_protective_stop(client, symbol, side, filled_qty, trade_id)
        trade["stop_order_id"] = stop["id"]
        trade["status"] = "protected"
        state["active_trades"].append(trade)
        LOG.info("Native %.2f%% Alpaca trailing stop verified for %s.", TRAIL_PERCENT, symbol)
    except Exception as exc:
        LOG.exception("Trailing stop not verified for %s; attempting immediate paper close.", symbol)
        try:
            emergency = emergency_close(client, symbol, side, filled_qty, trade_id)
            trade["emergency_order_id"] = emergency.get("id")
            trade["status"] = "emergency_close_submitted"
            state["active_trades"].append(trade)
            raise EngineError(
                f"Protective stop failed for {symbol}; emergency close submitted; halt new entries."
            ) from exc
        except EngineError:
            raise
        except Exception as close_exc:
            trade["status"] = "unprotected_critical"
            state["active_trades"].append(trade)
            raise EngineError(
                f"CRITICAL: {symbol} filled but no verified stop or emergency close."
            ) from close_exc
    return True


def record_daily_report(
    account: dict[str, Any],
    positions: list[dict[str, Any]],
    state: dict[str, Any],
    now: datetime | None = None,
) -> bool:
    """Snapshot one verified daily paper-account report after the US cash session."""
    now = now or datetime.now(timezone.utc)
    now_ny = now.astimezone(NY)
    if (now_ny.hour, now_ny.minute) < (
        DAILY_REPORT_AFTER_HOUR_NY, DAILY_REPORT_AFTER_MINUTE_NY
    ):
        return False

    report_date = now_ny.date().isoformat()
    if any(row.get("report_date") == report_date for row in state["daily_reports"]):
        return False

    closed_today = []
    for trade in state["closed_trades"]:
        closed_at = parse_time(trade.get("closed_at"))
        if closed_at and closed_at.astimezone(NY).date().isoformat() == report_date:
            closed_today.append(trade)

    entries_today = []
    for trade in [*state["active_trades"], *state["closed_trades"]]:
        entered_at = parse_time(trade.get("entry_filled_at"))
        if entered_at and entered_at.astimezone(NY).date().isoformat() == report_date:
            entries_today.append(trade)

    realized = sum(number(trade.get("realized_pnl")) for trade in closed_today)
    wins = sum(1 for trade in closed_today if number(trade.get("realized_pnl")) > 0)
    losses = sum(1 for trade in closed_today if number(trade.get("realized_pnl")) < 0)
    unrealized = sum(number(position.get("unrealized_pl")) for position in positions)
    report = {
        "report_date": report_date,
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "equity": round(number(account.get("equity")), 2),
        "cash": round(number(account.get("cash")), 2),
        "buying_power": round(number(account.get("buying_power")), 2),
        "realized_pnl": round(realized, 2),
        "unrealized_pnl": round(unrealized, 2),
        "closed_trades": len(closed_today),
        "wins": wins,
        "losses": losses,
        "filled_entries": len(entries_today),
        "open_positions": len(positions),
        "target_entries": TARGET_DAILY_ENTRIES,
        "max_entries": MAX_DAILY_ENTRIES,
        "buffer_status": "waiting_for_buffer_credentials",
    }
    state["daily_reports"].append(report)
    state["daily_reports"] = state["daily_reports"][-120:]
    LOG.info(
        "Recorded %s paper journal: equity=%.2f cash=%.2f buying_power=%.2f "
        "closed=%d gross_realized_pnl=%.2f open=%d.",
        report_date, report["equity"], report["cash"], report["buying_power"],
        len(closed_today), realized, len(positions),
    )
    return True


def run() -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    state = load_state()
    try:
        client = AlpacaPaperClient(
            os.getenv("APCA_API_KEY_ID", ""),
            os.getenv("APCA_API_SECRET_KEY", ""),
        )
        account = client.account()
        clock = client.clock()
        positions = client.positions()
        safe_to_enter = reconcile_trades(client, state, positions, account)
        publish_pending_closed_trades(state)
        publish_pending_open_trades(state)

        # News discovery and event analysis run 24/7. The market-clock gate below
        # remains the hard boundary that prevents entries outside US regular hours.
        articles = client.news()
        news_candidates = high_impact_candidates(articles)
        record_research_candidates(state, news_candidates)
        LOG.info(
            "24/7 news scan: screened %s articles; %s corroborated high-impact candidates passed.",
            len(articles), len(news_candidates),
        )

        if not clock.get("is_open"):
            if record_daily_report(account, positions, state):
                LOG.info(
                    "Daily entry target=%s, hard cap=%s. No minimum trade quota is enforced.",
                    TARGET_DAILY_ENTRIES, MAX_DAILY_ENTRIES,
                )
            publish_pending_daily_reports(state)
            LOG.info("US market closed. No orders will be queued. Next open: %s", clock.get("next_open"))
            return 0

        # Price discovery is independent of news: discover both gainers and losers
        # on every open-market cycle, including symbols with no qualifying headline.
        mover_candidates = fetch_market_mover_candidates(client)
        record_research_candidates(state, mover_candidates)
        candidates = news_candidates + mover_candidates
        LOG.info(
            "Combined opportunity scan: %d news catalysts + %d market movers.",
            len(news_candidates), len(mover_candidates),
        )

        # Retry an already-recorded daily summary when Buffer had a retryable failure.
        publish_pending_daily_reports(state)
        if not safe_to_enter:
            LOG.critical("An existing position needs reconciliation. No new entries this run.")
            return 1

        orders_today = client.today_orders()
        bot_entries = [
            order for order in orders_today
            if str(order.get("client_order_id", "")).startswith(ENTRY_PREFIX)
        ]
        daily_entries = len(bot_entries)
        open_orders = client.open_orders()
        tracked_order_ids = {
            str(trade.get(key))
            for trade in state["active_trades"]
            for key in ("entry_order_id", "stop_order_id", "emergency_order_id")
            if trade.get(key)
        }
        orphan_bot_orders = [
            order for order in open_orders
            if str(order.get("client_order_id", "")).startswith(BOT_PREFIX)
            and str(order.get("id", "")) not in tracked_order_ids
        ]
        if orphan_bot_orders:
            LOG.critical(
                "Found %s untracked open AISCALPER order(s); halting new entries for reconciliation.",
                len(orphan_bot_orders),
            )
            return 1

        position_symbols = {p.get("symbol") for p in positions}
        open_order_symbols = {o.get("symbol") for o in open_orders}
        processed = set(state["processed_events"])
        seen_symbol_directions: set[tuple[str, str]] = set()
        candidates = sorted(
            candidates,
            key=lambda row: (
                number(row.get("score")),
                abs(number(row.get("market_change_pct"))),
            ),
            reverse=True,
        )

        if daily_entries >= MAX_DAILY_ENTRIES:
            LOG.info("Daily entry cap reached (%s/%s).", daily_entries, MAX_DAILY_ENTRIES)
            return 0
        if len(positions) >= MAX_CONCURRENT_POSITIONS:
            LOG.info("Concurrent position cap reached (%s/%s).", len(positions), MAX_CONCURRENT_POSITIONS)
            return 0

        for candidate in candidates:
            occupied = position_symbols | {
                trade["symbol"] for trade in state["active_trades"]
            }
            if daily_entries >= MAX_DAILY_ENTRIES or len(occupied) >= MAX_CONCURRENT_POSITIONS:
                break
            candidate_type = candidate.get("candidate_type", "news_catalyst")
            score_floor = MIN_MOVER_SCORE if candidate_type == "market_mover" else MIN_IMPACT_SCORE
            if candidate["score"] < score_floor:
                LOG.info(
                    "Skip %s: %s score %s is below its %s threshold.",
                    candidate.get("symbol"), candidate_type, candidate.get("score"), score_floor,
                )
                continue
            if candidate["event_id"] in processed:
                continue
            symbol = candidate["symbol"]
            if symbol in occupied or symbol in open_order_symbols:
                continue
            direction_key = (symbol, candidate["direction"])
            if direction_key in seen_symbol_directions:
                continue
            seen_symbol_directions.add(direction_key)

            signal = technical_confirmation(client, symbol, candidate["direction"])
            if not signal:
                LOG.info(
                    "Skip %s: IEX freshness/spread/liquidity/VWAP/trend/volume checks failed.",
                    symbol,
                )
                continue

            entered = enter_trade(client, candidate, signal, account, state)
            if entered:
                daily_entries += 1
                processed.add(candidate["event_id"])
                positions = client.positions()
                position_symbols = {p.get("symbol") for p in positions}
                open_orders = client.open_orders()
                open_order_symbols = {o.get("symbol") for o in open_orders}
                save_state(state)

        # Queue entry updates only after fills and broker-managed stops are verified.
        publish_pending_open_trades(state)
        publish_pending_closed_trades(state)
        return 0
    except Exception:
        LOG.exception("AISCALPER run failed closed. No additional entries will be attempted.")
        return 1
    finally:
        save_state(state)


if __name__ == "__main__":
    sys.exit(run())
