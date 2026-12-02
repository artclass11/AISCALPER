from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .broker import AlpacaPaperClient
from .config import ENTRY_PREFIX, STATE_PATH
from .engine import load_state
from .news import high_impact_candidates

LOG = logging.getLogger("aiscalper.public_brief")
NY = ZoneInfo("America/New_York")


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


def build_public_brief(
    articles: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    positions: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    state: dict[str, Any],
    now: datetime | None = None,
    ledger_available: bool = True,
) -> dict[str, Any]:
    """Build a public-safe, paper-only market brief; never export balances or credentials."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    report_date = now.astimezone(NY).date().isoformat()

    entry_orders = [
        order for order in orders
        if str(order.get("client_order_id", "")).startswith(ENTRY_PREFIX)
    ]
    filled_entries = sum(
        1 for order in entry_orders
        if float(order.get("filled_qty") or 0) > 0
    )

    closed_today: list[dict[str, Any]] = []
    if ledger_available:
        for trade in state.get("closed_trades", []):
            value = trade.get("closed_at")
            if not value:
                continue
            try:
                closed_at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                if closed_at.astimezone(NY).date().isoformat() == report_date:
                    closed_today.append(trade)
            except (TypeError, ValueError):
                continue

    realized = sum(float(trade.get("realized_pnl") or 0) for trade in closed_today)
    journal = {
        "ledger_available": bool(ledger_available),
        "filled_entries_today": filled_entries,
        "open_positions": len(positions),
        "closed_trades_today": len(closed_today) if ledger_available else None,
        "wins_today": sum(float(t.get("realized_pnl") or 0) > 0 for t in closed_today) if ledger_available else None,
        "losses_today": sum(float(t.get("realized_pnl") or 0) < 0 for t in closed_today) if ledger_available else None,
        "gross_realized_pnl_usd_today": round(realized, 2) if ledger_available else None,
    }

    return {
        "schema_version": 1,
        "generated_at": now.isoformat(),
        "report_date_new_york": report_date,
        "paper_only": True,
        "source": "AISCALPER paper research engine",
        "screened_headlines": len(articles),
        "passed_news_gate": len(candidates),
        "candidates": [_safe_candidate(row) for row in candidates[:5]],
        "journal": journal,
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


def main() -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    client = AlpacaPaperClient(
        os.getenv("APCA_API_KEY_ID", ""),
        os.getenv("APCA_API_SECRET_KEY", ""),
    )
    articles = client.news()
    candidates = high_impact_candidates(articles)
    positions = client.positions()
    orders = client.today_orders()

    ledger_available = STATE_PATH.exists()
    # If the encrypted ledger exists but cannot be authenticated, fail closed.
    state = load_state()
    report = build_public_brief(
        articles,
        candidates,
        positions,
        orders,
        state,
        ledger_available=ledger_available,
    )

    output_dir = Path(os.getenv("AISCALPER_PUBLIC_REPORT_DIR", "reports/daily"))
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    (output_dir / "latest.json").write_text(payload, encoding="utf-8")
    dated = output_dir / f'{report["report_date_new_york"]}.json'
    dated.write_text(payload, encoding="utf-8")

    LOG.info(
        "Wrote public paper brief: screened=%d candidates=%d filled_entries=%d "
        "open_positions=%d ledger_available=%s.",
        report["screened_headlines"],
        report["passed_news_gate"],
        report["journal"]["filled_entries_today"],
        report["journal"]["open_positions"],
        report["journal"]["ledger_available"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
