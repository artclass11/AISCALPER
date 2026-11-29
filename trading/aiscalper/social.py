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


def build_trade_tweet(trade: dict[str, Any]) -> str:
    """Build a compact, factual X post from a fully verified closed paper trade."""
    pnl = float(trade["realized_pnl"])
    pct = float(trade["realized_pnl_pct"])
    sign = "+" if pnl >= 0 else "-"
    headline = " ".join(str(trade.get("headline", "Verified high-impact news catalyst")).split())
    category = " ".join(str(trade.get("impact_category", "news catalyst")).replace("_", " ").split())
    score = int(float(trade.get("impact_score", 0)))
    direction = str(trade["side"]).upper()
    header = f"AISCALPER PAPER | {trade['symbol']} {direction} CLOSED"
    entry_exit = "Entry {:.2f} -> Exit {:.2f} USD".format(
        float(trade["entry_price"]), float(trade["exit_price"])
    )
    pnl_line = "Gross P/L (pre-fees): {}{:.2f} USD ({:+.2f}%)".format(
        sign, abs(pnl), pct
    )
    footer = "Paper account only. Not investment advice."
    logic = f"Logic {score}/10: {category} | {headline}; VWAP/trend/volume confirmed."
    separator = chr(10)
    fixed = separator.join((header, entry_exit, pnl_line, footer))
    available_logic_chars = max(0, 280 - len(fixed) - 3)
    logic = logic[:available_logic_chars]
    return separator.join((header, entry_exit, pnl_line, logic, footer))


def post_buffer_trade(trade: dict[str, Any]) -> tuple[str, str | None, str | None]:
    """Queue a verified closed-trade report on the configured X channel through Buffer."""
    api_key = os.getenv("BUFFER_API_KEY", "").strip()
    if not api_key:
        return "waiting_for_buffer_credentials", None, None

    payload = {
        "query": CREATE_POST_MUTATION,
        "variables": {
            "input": {
                "text": build_trade_tweet(trade),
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
        LOG.exception("Buffer post timed out; mark for manual reconciliation.")
        return "reconciliation_required", None, None
    except requests.RequestException:
        LOG.exception("Buffer transport error; manual reconciliation is required.")
        return "reconciliation_required", None, None

    if response.status_code == 429:
        LOG.warning("Buffer rate limited the request (HTTP 429); retry can be attempted later.")
        return "retryable_error", None, None
    if 400 <= response.status_code < 500:
        LOG.error("Buffer rejected the request (HTTP %s): %s", response.status_code, response.text[:300])
        return "blocked", None, None
    if response.status_code >= 500:
        LOG.error("Buffer server error (HTTP %s); reconcile before retrying.", response.status_code)
        return "reconciliation_required", None, None

    try:
        body = response.json()
    except ValueError:
        LOG.error("Buffer returned a non-JSON response; manual reconciliation is required.")
        return "reconciliation_required", None, None

    if body.get("errors"):
        LOG.error("Buffer GraphQL error; manual reconciliation is required: %s", str(body["errors"])[:300])
        return "reconciliation_required", None, None

    result = (body.get("data") or {}).get("createPost") or {}
    post = result.get("post") or {}
    post_id = post.get("id")
    if post_id:
        due_at = post.get("dueAt")
        LOG.info("Closed-trade report accepted into Buffer queue (post id %s; dueAt=%s).", post_id, due_at)
        return "queued_in_buffer", str(post_id), str(due_at) if due_at else None

    message = result.get("message", "Buffer did not return a created post.")
    LOG.error("Buffer did not queue the trade report: %s", str(message)[:300])
    return "blocked", None, None


def publish_pending_closed_trades(state: dict[str, Any]) -> None:
    if os.getenv("BUFFER_TRADE_POSTS_ENABLED", "true").lower() != "true":
        return

    for trade in state["closed_trades"]:
        status = trade.get("buffer_status")
        if status is None:
            legacy_status = trade.get("tweet_status")
            status = (
                "waiting_for_buffer_credentials"
                if legacy_status == "waiting_for_x_credentials"
                else legacy_status or "waiting_for_buffer_credentials"
            )
            trade["buffer_status"] = status

        if status not in {"waiting_for_buffer_credentials", "retryable_error"}:
            continue
        try:
            new_status, post_id, due_at = post_buffer_trade(trade)
            trade["buffer_status"] = new_status
            if post_id:
                trade["buffer_post_id"] = post_id
            if due_at:
                trade["buffer_due_at"] = due_at
        except Exception:
            trade["buffer_status"] = "retryable_error"
            LOG.exception("Unexpected Buffer publishing error.")
