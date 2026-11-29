from __future__ import annotations

import logging
import os
from typing import Any

import requests
from requests_oauthlib import OAuth1

from .config import X_POSTS_URL

LOG = logging.getLogger("aiscalper.x")


def build_trade_tweet(trade: dict[str, Any]) -> str:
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
    fixed = "\\n".join((header, entry_exit, pnl_line, footer))
    available_logic_chars = max(0, 280 - len(fixed) - 3)
    logic = logic[:available_logic_chars]
    text = "\\n".join((header, entry_exit, pnl_line, logic, footer))
    return text


def post_x_trade(trade: dict[str, Any]) -> tuple[str, str | None]:
    names = (
        "X_API_KEY",
        "X_API_SECRET",
        "X_ACCESS_TOKEN",
        "X_ACCESS_TOKEN_SECRET",
    )
    credentials = {name: os.getenv(name, "").strip() for name in names}
    if not all(credentials.values()):
        return "waiting_for_x_credentials", None

    auth = OAuth1(
        credentials["X_API_KEY"],
        credentials["X_API_SECRET"],
        credentials["X_ACCESS_TOKEN"],
        credentials["X_ACCESS_TOKEN_SECRET"],
    )
    try:
        response = requests.post(
            X_POSTS_URL,
            json={"text": build_trade_tweet(trade)},
            auth=auth,
            timeout=(5, 20),
        )
    except requests.Timeout:
        # X may have accepted the post before the connection timed out.
        # Do not retry automatically: that could create a duplicate public tweet.
        LOG.exception("X post timed out; mark for manual reconciliation.")
        return "reconciliation_required", None
    except requests.RequestException:
        # A transport error can happen after X accepted the post. Never retry blindly.
        LOG.exception("X transport error; manual reconciliation is required to avoid duplicate posts.")
        return "reconciliation_required", None

    if response.status_code == 201:
        try:
            post_id = response.json().get("data", {}).get("id")
        except ValueError:
            post_id = None
        if not post_id:
            return "reconciliation_required", None
        return "posted", str(post_id)

    if response.status_code == 429:
        LOG.warning("X rate limited the post (HTTP 429); retry can be attempted later.")
        return "retryable_error", None
    if response.status_code >= 500:
        LOG.error("X server error (HTTP %s); reconcile manually before retrying.", response.status_code)
        return "reconciliation_required", None

    # Auth, permission, billing and content rejections do not create a post.
    LOG.error("X refused post (HTTP %s): %s", response.status_code, response.text[:300])
    return "blocked", None


def publish_pending_closed_trades(state: dict[str, Any]) -> None:
    if os.getenv("X_TRADE_POSTS_ENABLED", "true").lower() != "true":
        return
    for trade in state["closed_trades"]:
        status = trade.get("tweet_status", "waiting_for_x_credentials")
        if status not in {"waiting_for_x_credentials", "retryable_error"}:
            continue
        try:
            new_status, post_id = post_x_trade(trade)
            trade["tweet_status"] = new_status
            if post_id:
                trade["x_post_id"] = post_id
                trade["x_post_url"] = f"https://x.com/i/web/status/{post_id}"
        except Exception:
            trade["tweet_status"] = "retryable_error"
            LOG.exception("Unexpected X publishing error.")
