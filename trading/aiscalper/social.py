from __future__ import annotations

import logging
import os
from typing import Any

import requests

from .config import BUFFER_API_URL, BUFFER_X_CHANNEL_ID

LOG = logging.getLogger("aiscalper.buffer")

CREATE_POST_MUTATION = """
mutation CreateAiscalperTradePost($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess {
      post { id text status dueAt }
    }
    ... on MutationError {
      message
    }
  }
}
"""


def _signed_money(value: float, compact: bool = False) -> str:
    sign = "+" if value >= 0 else "-"
    amount = abs(float(value))
    if compact:
        if amount >= 1_000_000:
            rendered = f"${amount / 1_000_000:.1f}m"
        elif amount >= 1_000:
            rendered = f"${amount / 1_000:.1f}k"
        else:
            rendered = f"${amount:.0f}"
    else:
        rendered = f"${amount:,.2f}"
    return sign + rendered


def build_trade_tweet(trade: dict[str, Any]) -> str:
    """Build a compact, factual X post from a fully verified closed paper trade."""
    pnl = float(trade["realized_pnl"])
    pct = float(trade["realized_pnl_pct"])
    headline = " ".join(str(trade.get("headline", "Verified high-impact news catalyst")).split())
    category = " ".join(str(trade.get("impact_category", "news catalyst")).replace("_", " ").split())
    score = int(float(trade.get("impact_score", 0)))
    direction = str(trade["side"]).upper()
    header = f"AISCALPER PAPER | {trade['symbol']} {direction} CLOSED"
    entry_exit = "Entry {:.2f} -> Exit {:.2f} USD".format(
        float(trade["entry_price"]), float(trade["exit_price"])
    )
    pnl_line = "Gross P/L (pre-fees): {} ({:+.2f}%)".format(
        _signed_money(pnl), pct
    )
    balance_fields = []
    for label, key in (
        ("Equity", "paper_equity_at_exit"),
        ("Cash", "paper_cash_at_exit"),
        ("BP", "paper_buying_power_at_exit"),
    ):
        value = trade.get(key)
        if value is not None:
            balance_fields.append(f"{label} ${float(value):,.0f}")
    balance_line = " | ".join(balance_fields)
    footer = "Paper account only. Not investment advice."
    logic = f"Logic {score}/10: {category} | {headline}; VWAP/trend/volume confirmed."
    separator = chr(10)
    fixed_lines = [header, entry_exit, pnl_line]
    if balance_line:
        fixed_lines.append(balance_line)
    fixed_lines.append(footer)
    fixed = separator.join(fixed_lines)
    available_logic_chars = max(0, 280 - len(fixed) - 4)
    logic = logic[:available_logic_chars]
    result_lines = [header, entry_exit, pnl_line]
    if balance_line:
        result_lines.append(balance_line)
    result_lines.extend((logic, footer))
    return separator.join(result_lines)


def build_daily_tweet(report: dict[str, Any]) -> str:
    """Build the daily build-in-public post from broker balances and verified ledger data."""
    report_date = str(report.get("report_date", "date unavailable"))
    equity = float(report.get("equity", 0.0))
    cash = float(report.get("cash", 0.0))
    buying_power = float(report.get("buying_power", 0.0))
    realized = float(report.get("realized_pnl", 0.0))
    unrealized = float(report.get("unrealized_pnl", 0.0))
    closed = int(report.get("closed_trades", 0))
    wins = int(report.get("wins", 0))
    losses = int(report.get("losses", 0))
    open_positions = int(report.get("open_positions", 0))

    lines = [
        f"AISCALPER PAPER JOURNAL | {report_date}",
        f"Equity {_signed_money(equity, True).lstrip('+')} | Cash {_signed_money(cash, True).lstrip('+')} | BP {_signed_money(buying_power, True).lstrip('+')}",
        f"Closed {closed} W{wins}/L{losses} | Gross P/L {_signed_money(realized, True)} | Open {open_positions} uP/L {_signed_money(unrealized, True)}",
        "Logic: 2+ publishers + primary source; impact 8+; VWAP/trend/volume; 3% native trail.",
        "Paper only. Public strategy research, not advice.",
    ]
    text = "\n".join(lines)
    if len(text) <= 280:
        return text

    # Compact fallback keeps the current account equity and verified P/L visible.
    compact_lines = [
        f"AISCALPER PAPER | {report_date}",
        f"Equity {_signed_money(equity, True).lstrip('+')} | Cash {_signed_money(cash, True).lstrip('+')} | BP {_signed_money(buying_power, True).lstrip('+')}",
        f"Closed {closed} W{wins}/L{losses} | Realized {_signed_money(realized, True)} | Open {open_positions} uP/L {_signed_money(unrealized, True)}",
        "2+ news sources + primary; impact 8+; VWAP/trend/volume; 3% trail. Paper-only research.",
    ]
    compact = "\n".join(compact_lines)
    return compact[:280]


def _post_buffer_text(text: str, label: str) -> tuple[str, str | None, str | None]:
    api_key = os.getenv("BUFFER_API_KEY", "").strip()
    if not api_key:
        return "waiting_for_buffer_credentials", None, None

    payload = {
        "query": CREATE_POST_MUTATION,
        "variables": {
            "input": {
                "text": text,
                "channelId": BUFFER_X_CHANNEL_ID,
                "schedulingType": "automatic",
                "mode": "addToQueue",
            }
        },
    }
    try:
        response = requests.post(
            BUFFER_API_URL,
            json=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            timeout=(5, 20),
        )
    except requests.Timeout:
        LOG.exception("Buffer %s timed out; mark for manual reconciliation.", label)
        return "reconciliation_required", None, None
    except requests.RequestException:
        LOG.exception("Buffer %s transport error; manual reconciliation is required.", label)
        return "reconciliation_required", None, None

    if response.status_code == 429:
        LOG.warning("Buffer rate limited %s (HTTP 429); retry can be attempted later.", label)
        return "retryable_error", None, None
    if 400 <= response.status_code < 500:
        LOG.error("Buffer rejected %s (HTTP %s): %s", label, response.status_code, response.text[:300])
        return "blocked", None, None
    if response.status_code >= 500:
        LOG.error("Buffer server error for %s (HTTP %s); reconcile before retrying.", label, response.status_code)
        return "reconciliation_required", None, None

    try:
        body = response.json()
    except ValueError:
        LOG.error("Buffer returned non-JSON for %s; manual reconciliation is required.", label)
        return "reconciliation_required", None, None

    if body.get("errors"):
        LOG.error("Buffer GraphQL error for %s; reconciliation required: %s", label, str(body["errors"])[:300])
        return "reconciliation_required", None, None

    result = (body.get("data") or {}).get("createPost") or {}
    post = result.get("post") or {}
    post_id = post.get("id")
    if post_id:
        due_at = post.get("dueAt")
        LOG.info("Buffer accepted %s (post id %s; dueAt=%s).", label, post_id, due_at)
        return "queued_in_buffer", str(post_id), str(due_at) if due_at else None

    message = result.get("message", "Buffer did not return a created post.")
    LOG.error("Buffer did not queue %s: %s", label, str(message)[:300])
    return "blocked", None, None


def post_buffer_trade(trade: dict[str, Any]) -> tuple[str, str | None, str | None]:
    """Queue a verified closed-trade report on the configured X channel through Buffer."""
    return _post_buffer_text(build_trade_tweet(trade), "closed-trade report")


def post_buffer_daily_report(report: dict[str, Any]) -> tuple[str, str | None, str | None]:
    """Queue one daily paper-account and strategy-research summary through Buffer."""
    return _post_buffer_text(build_daily_tweet(report), "daily account report")


def _publish_pending(
    records: list[dict[str, Any]],
    post_function: Any,
    id_prefix: str,
) -> None:
    for record in records:
        status = record.get("buffer_status")
        if status is None:
            status = "waiting_for_buffer_credentials"
            record["buffer_status"] = status

        if status not in {"waiting_for_buffer_credentials", "retryable_error"}:
            continue
        try:
            new_status, post_id, due_at = post_function(record)
            record["buffer_status"] = new_status
            if post_id:
                record[f"{id_prefix}_post_id"] = post_id
            if due_at:
                record[f"{id_prefix}_due_at"] = due_at
        except Exception:
            record["buffer_status"] = "retryable_error"
            LOG.exception("Unexpected Buffer publishing error for %s.", id_prefix)


def publish_pending_closed_trades(state: dict[str, Any]) -> None:
    if os.getenv("BUFFER_TRADE_POSTS_ENABLED", "true").lower() != "true":
        return
    # Preserve the earlier ledger's posting markers so an already-queued trade
    # is not re-posted after this reporting refactor.
    for trade in state["closed_trades"]:
        if trade.get("buffer_status") is None:
            legacy_status = trade.get("tweet_status")
            trade["buffer_status"] = (
                "waiting_for_buffer_credentials"
                if legacy_status == "waiting_for_x_credentials"
                else legacy_status or "waiting_for_buffer_credentials"
            )
    _publish_pending(state["closed_trades"], post_buffer_trade, "buffer")


def publish_pending_daily_reports(state: dict[str, Any]) -> None:
    if os.getenv("BUFFER_DAILY_REPORTS_ENABLED", "true").lower() != "true":
        return
    _publish_pending(state.get("daily_reports", []), post_buffer_daily_report, "buffer_daily")
