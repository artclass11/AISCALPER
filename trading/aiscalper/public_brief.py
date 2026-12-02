from __future__ import annotations

import copy
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .broker import AlpacaPaperClient
from .config import ENTRY_PREFIX, STATE_PATH
from .engine import load_state
from .news import high_impact_candidates

LOG = logging.getLogger("aiscalper.public_brief")
NY = ZoneInfo("America/New_York")


def _number(value: Any) -> float | None:
    try:
        result = float(value)
        return result if result == result and abs(result) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _safe_candidate(row: dict[str, Any]) -> dict[str, Any]:
    """Only export the factual research fields needed for public editorial use."""
    return {
        "symbol": str(row.get("symbol", ""))[:12],
        "direction": row.get("direction"),
        "category": row.get("category"),
        "impact_score": int(row.get("score", 0)),
        "headline": str(row.get("headline", ""))[:400],
        "published_at": row.get("published_at"),
        "news_publishers": list(row.get("news_domains", []))[:8],
        "primary_sources": list(row.get("primary_sources", []))[:5],
        "source_urls": list(row.get("source_urls", []))[:10],
    }


def _same_ny_date(value: Any, report_date: str) -> bool:
    if not value:
        return False
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(NY).date().isoformat() == report_date
    except (TypeError, ValueError):
        return False


def _safe_trade(
    trade: dict[str, Any],
    status: str,
    position: dict[str, Any] | None = None,
    stop_verified: bool | None = None,
) -> dict[str, Any]:
    confirmation = trade.get("confirmation") or {}
    record: dict[str, Any] = {
        "status": status,
        "symbol": str(trade.get("symbol", ""))[:12],
        "direction": trade.get("side"),
        "quantity": _number(trade.get("qty")),
        "entry_price_usd": _number(trade.get("entry_price")),
        "entered_at": trade.get("entry_filled_at"),
        "headline": str(trade.get("headline", ""))[:400],
        "impact_score": int(trade.get("impact_score", 0)),
        "impact_category": trade.get("impact_category"),
        "news_publishers": list(trade.get("news_domains", []))[:8],
        "primary_sources": list(trade.get("primary_sources", []))[:5],
        "source_urls": list(trade.get("source_urls", []))[:10],
        "technical_confirmation": {
            "spread_pct": _number(confirmation.get("spread_pct")),
            "vwap_usd": _number(confirmation.get("vwap")),
            "last_close_usd": _number(confirmation.get("last_close")),
            "average_dollar_volume_usd": _number(confirmation.get("average_dollar_volume")),
            "recent_volume_ratio": _number(confirmation.get("volume_ratio")),
        },
        "protective_trailing_stop_verified": (
            bool(trade.get("stop_order_id")) if stop_verified is None else bool(stop_verified)
        ),
        "trailing_stop_percent": 3.0,
    }
    if status == "CLOSED":
        record.update({
            "exit_price_usd": _number(trade.get("exit_price")),
            "exited_at": trade.get("closed_at"),
            "realized_pnl_gross_usd": _number(trade.get("realized_pnl")),
            "realized_pnl_pct": _number(trade.get("realized_pnl_pct")),
            "pnl_basis": "gross_trade_pnl_before_fees",
        })
    else:
        position = position or {}
        record.update({
            "mark_price_usd": _number(position.get("current_price")),
            "unrealized_pnl_usd": _number(position.get("unrealized_pl")),
            "unrealized_pnl_pct": _number(position.get("unrealized_plpc")),
            "pnl_basis": "broker_mark_to_market_unrealized",
        })
    return record


def build_public_brief(
    articles: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    positions: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    state: dict[str, Any],
    open_orders: list[dict[str, Any]] | None = None,
    account: dict[str, Any] | None = None,
    now: datetime | None = None,
    ledger_available: bool = True,
) -> dict[str, Any]:
    """Build the complete paper-only video input from verified broker and ledger data."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    report_date = now.astimezone(NY).date().isoformat()

    entry_orders = [
        order for order in orders
        if str(order.get("client_order_id", "")).startswith(ENTRY_PREFIX)
    ]
    filled_entries = sum(
        1 for order in entry_orders
        if (_number(order.get("filled_qty")) or 0) > 0
    )

    # A 09:00 IST video also runs on weekends and holidays. Use the most
    # recent recorded US trading session (within seven days), not a false
    # zeroed-out "today" merely because New York is on a weekend date.
    recent_cutoff = now - timedelta(days=7)
    recent_closed: list[tuple[str, dict[str, Any]]] = []
    for trade in state.get("closed_trades", []):
        closed_value = trade.get("closed_at")
        if not closed_value:
            continue
        try:
            closed_at = datetime.fromisoformat(str(closed_value).replace("Z", "+00:00"))
            if closed_at.tzinfo is None:
                closed_at = closed_at.replace(tzinfo=timezone.utc)
            closed_at = closed_at.astimezone(timezone.utc)
            if recent_cutoff <= closed_at <= now:
                recent_closed.append((closed_at.astimezone(NY).date().isoformat(), trade))
        except (TypeError, ValueError):
            continue
    pnl_session_date = max((date for date, _ in recent_closed), default=None)
    closed_session = [
        trade for date, trade in recent_closed if date == pnl_session_date
    ] if pnl_session_date else []
    active_trades = list(state.get("active_trades", []))
    position_map = {
        str(position.get("symbol", "")): position
        for position in positions
        if position.get("symbol")
    }

    # Never attribute unrelated paper-account positions to AISCALPER.
    managed_symbols = {str(trade.get("symbol", "")) for trade in active_trades}
    untracked_position_count = sum(
        1 for symbol in position_map if symbol not in managed_symbols
    )
    active_video_trades: list[dict[str, Any]] = []
    reconciliation_required = False
    open_order_map = {
        str(order.get("id", "")): order
        for order in (open_orders or [])
        if order.get("id")
    }
    for trade in active_trades:
        position = position_map.get(str(trade.get("symbol", "")))
        if position is None:
            reconciliation_required = True
            continue
        stop = open_order_map.get(str(trade.get("stop_order_id") or ""))
        position_qty = abs(_number(position.get("qty")) or 0.0)
        stop_qty = _number((stop or {}).get("qty")) or 0.0
        stop_filled_qty = _number((stop or {}).get("filled_qty")) or 0.0
        stop_remaining_qty = max(0.0, stop_qty - stop_filled_qty)
        expected_stop_side = "sell" if trade.get("side") == "long" else "buy"
        stop_verified = bool(
            trade.get("status") == "protected"
            and stop
            and stop.get("status") in {
                "new", "accepted", "accepted_for_bidding", "partially_filled"
            }
            and stop.get("symbol") == trade.get("symbol")
            and stop.get("side") == expected_stop_side
            and stop.get("type") == "trailing_stop"
            and stop.get("time_in_force") == "gtc"
            and abs((_number(stop.get("trail_percent")) or 0.0) - 3.0) < 1e-6
            and position_qty > 0
            and abs(stop_remaining_qty - position_qty) <= 1e-6
        )
        if not stop_verified:
            reconciliation_required = True
        active_video_trades.append(
            _safe_trade(trade, "OPEN", position, stop_verified=stop_verified)
        )

    closed_video_trades = [_safe_trade(trade, "CLOSED") for trade in closed_session]
    realized = sum(_number(trade.get("realized_pnl")) or 0.0 for trade in closed_session)
    unrealized = sum(
        _number(position_map.get(str(trade.get("symbol", "")), {}).get("unrealized_pl")) or 0.0
        for trade in active_trades
        if str(trade.get("symbol", "")) in position_map
    )

    equity = _number((account or {}).get("equity"))
    last_equity = _number((account or {}).get("last_equity"))
    cash = _number((account or {}).get("cash"))
    buying_power = _number((account or {}).get("buying_power"))
    equity_change = (
        round(equity - last_equity, 2)
        if equity is not None and last_equity is not None else None
    )
    equity_change_pct = (
        round((equity / last_equity - 1) * 100, 2)
        if equity is not None and last_equity is not None and last_equity > 0 else None
    )

    return {
        "schema_version": 2,
        "generated_at": now.isoformat(),
        "report_date_new_york": report_date,
        "paper_only": True,
        "source": "AISCALPER paper research engine",
        "publication_eligible": bool(ledger_available and not reconciliation_required),
        "reconciliation_required": reconciliation_required,
        "untracked_account_positions_present": bool(untracked_position_count),
        "screened_headlines": len(articles),
        "passed_news_gate": len(candidates),
        "candidates": [_safe_candidate(row) for row in candidates[:5]],
        "paper_account": {
            "snapshot_at": now.isoformat(),
            "cash_remaining_usd": round(cash, 2) if cash is not None else None,
            "equity_usd": round(equity, 2) if equity is not None else None,
            "buying_power_usd": round(buying_power, 2) if buying_power is not None else None,
            "equity_change_since_prior_close_usd": equity_change,
            "equity_change_since_prior_close_pct": equity_change_pct,
            "scope_note": "Account-level paper snapshot. Cash is not the same as equity or buying power.",
        },
        "journal": {
            "ledger_available": bool(ledger_available),
            "filled_entries_today": filled_entries,
            "bot_open_positions": len(active_video_trades),
            "open_positions": len(active_video_trades),
            "pnl_session_date_new_york": pnl_session_date,
            "closed_trades_latest_session": len(closed_session) if ledger_available else None,
            "wins_latest_session": sum((_number(t.get("realized_pnl")) or 0) > 0 for t in closed_session) if ledger_available else None,
            "losses_latest_session": sum((_number(t.get("realized_pnl")) or 0) < 0 for t in closed_session) if ledger_available else None,
            "realized_pnl_gross_usd_latest_session": round(realized, 2) if ledger_available else None,
            "open_unrealized_pnl_usd_now": round(unrealized, 2) if ledger_available else None,
            "realized_plus_open_unrealized_pnl_usd": round(realized + unrealized, 2) if ledger_available else None,
            "pnl_note": "Realized trade P/L is from the most recent recorded US trading session within seven days, gross before fees; open P/L is current broker mark-to-market and unrealized.",
        },
        "trades": closed_video_trades + active_video_trades,
        "strategy_rules": {
            "max_news_age_hours": 24,
            "minimum_impact_score": 8,
            "minimum_independent_publishers": 2,
            "primary_source_required": True,
            "quote_max_age_seconds": 120,
            "maximum_spread_fraction": 0.002,
            "minimum_average_daily_dollar_volume_usd": 25000000,
            "volume_expansion_required": True,
            "vwap_and_short_term_trend_required": True,
            "paper_trailing_stop_percent": 3.0,
        },
        "disclaimer": "Paper-trading research only. Not a buy/sell recommendation or investment advice.",
    }


def public_repository_view(report: dict[str, Any]) -> dict[str, Any]:
    """Remove account balances and trade-level detail before writing into the public repo."""
    public = copy.deepcopy(report)
    public.pop("paper_account", None)
    public.pop("trades", None)
    public.pop("publication_eligible", None)
    public.pop("reconciliation_required", None)
    public.pop("untracked_account_positions_present", None)
    journal = public.get("journal", {})
    for key in ("open_unrealized_pnl_usd_now", "realized_plus_open_unrealized_pnl_usd"):
        journal.pop(key, None)
    return public


def main() -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    client = AlpacaPaperClient(
        os.getenv("APCA_API_KEY_ID", ""),
        os.getenv("APCA_API_SECRET_KEY", ""),
    )
    account = client.account()
    articles = client.news()
    candidates = high_impact_candidates(articles)
    positions = client.positions()
    orders = client.today_orders()
    open_orders = client.open_orders()
    ledger_available = STATE_PATH.exists()
    # If the encrypted ledger exists but cannot be authenticated, fail closed.
    state = load_state()
    report = build_public_brief(
        articles,
        candidates,
        positions,
        orders,
        state,
        open_orders=open_orders,
        account=account,
        ledger_available=ledger_available,
    )

    private_path = Path(os.getenv(
        "AISCALPER_VIDEO_INPUT_PATH",
        str(Path(os.getenv("RUNNER_TEMP", "/tmp")) / "aiscalper-daily-video-input.json"),
    ))
    private_path.parent.mkdir(parents=True, exist_ok=True)
    private_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    output_dir = Path(os.getenv("AISCALPER_PUBLIC_REPORT_DIR", "reports/daily"))
    output_dir.mkdir(parents=True, exist_ok=True)
    public_payload = json.dumps(public_repository_view(report), indent=2, sort_keys=True) + "\n"
    (output_dir / "latest.json").write_text(public_payload, encoding="utf-8")
    dated = output_dir / f'{report["report_date_new_york"]}.json'
    dated.write_text(public_payload, encoding="utf-8")

    LOG.info(
        "Built paper journal snapshot: screened=%d candidates=%d filled_entries=%d "
        "bot_open_positions=%d ledger_available=%s publication_eligible=%s.",
        report["screened_headlines"],
        report["passed_news_gate"],
        report["journal"]["filled_entries_today"],
        report["journal"]["bot_open_positions"],
        report["journal"]["ledger_available"],
        report["publication_eligible"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
