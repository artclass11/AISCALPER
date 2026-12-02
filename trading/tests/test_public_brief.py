from datetime import datetime, timezone

from aiscalper.public_brief import build_public_brief, public_repository_view


def test_private_video_brief_contains_verified_trade_logic_and_account_snapshot():
    now = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)
    active = {
        "trade_id": "internal-id-not-for-public",
        "symbol": "ABC",
        "side": "long",
        "qty": 5,
        "entry_price": 100.0,
        "entry_filled_at": "2026-12-02T15:00:00+00:00",
        "headline": "ABC beats quarterly revenue estimates",
        "impact_score": 9,
        "impact_category": "earnings",
        "news_domains": ["reuters.com", "cnbc.com"],
        "primary_sources": ["https://www.sec.gov/Archives/example"],
        "source_urls": ["https://www.reuters.com/example"],
        "confirmation": {
            "spread_pct": 0.1,
            "vwap": 99.5,
            "last_close": 101.0,
            "average_dollar_volume": 50_000_000,
            "volume_ratio": 1.2,
        },
        "stop_order_id": "broker-order-id-not-for-public",
        "status": "protected",
    }
    closed = {
        **active,
        "symbol": "XYZ",
        "side": "short",
        "closed_at": "2026-12-02T16:30:00+00:00",
        "exit_price": 95.0,
        "exit_qty": 5,
        "realized_pnl": 25.0,
        "realized_pnl_pct": 5.0,
    }
    report = build_public_brief(
        articles=[{"headline": "Example market headline"}] * 50,
        candidates=[{
            "symbol": "ABC",
            "direction": "long",
            "category": "earnings",
            "score": 9,
            "headline": "ABC beats quarterly revenue estimates",
            "published_at": "2026-12-02T10:00:00+00:00",
            "news_domains": ["reuters.com", "cnbc.com"],
            "primary_sources": ["https://www.sec.gov/Archives/example"],
            "source_urls": ["https://www.reuters.com/example"],
        }],
        positions=[{
            "symbol": "ABC",
            "qty": "5",
            "current_price": "103",
            "unrealized_pl": "15",
            "unrealized_plpc": "0.03",
        }],
        orders=[{
            "client_order_id": "aiscalper-entry-example",
            "filled_qty": "5",
        }],
        state={"active_trades": [active], "closed_trades": [closed]},
        open_orders=[{
            "id": "broker-order-id-not-for-public",
            "symbol": "ABC",
            "qty": "5",
            "filled_qty": "0",
            "side": "sell",
            "type": "trailing_stop",
            "time_in_force": "gtc",
            "trail_percent": "3.0",
            "status": "new",
        }],
        account={
            "cash": "900",
            "equity": "1100",
            "last_equity": "1080",
            "buying_power": "1800",
        },
        now=now,
        ledger_available=True,
    )

    assert report["paper_only"] is True
    assert report["publication_eligible"] is True
    assert report["screened_headlines"] == 50
    assert report["passed_news_gate"] == 1
    assert report["paper_account"]["cash_remaining_usd"] == 900.0
    assert report["paper_account"]["equity_usd"] == 1100.0
    assert report["paper_account"]["equity_change_since_prior_close_usd"] == 20.0
    assert report["journal"]["filled_entries_today"] == 1
    assert report["journal"]["pnl_session_date_new_york"] == "2026-12-02"
    assert report["journal"]["closed_trades_latest_session"] == 1
    assert report["journal"]["realized_pnl_gross_usd_latest_session"] == 25.0
    assert report["journal"]["open_unrealized_pnl_usd_now"] == 15.0
    assert report["journal"]["realized_plus_open_unrealized_pnl_usd"] == 40.0
    assert report["trades"][0]["status"] == "CLOSED"
    assert report["trades"][0]["realized_pnl_gross_usd"] == 25.0
    assert report["trades"][1]["status"] == "OPEN"
    assert report["trades"][1]["protective_trailing_stop_verified"] is True

    public = public_repository_view(report)
    assert "paper_account" not in public
    assert "trades" not in public
    assert "cash_remaining_usd" not in str(public)
    assert "equity_usd" not in str(public)
    assert "internal-id-not-for-public" not in str(public)
    assert "broker-order-id-not-for-public" not in str(public)


def test_unprotected_or_unreconciled_trade_blocks_video_eligibility():
    now = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)
    active = {
        "symbol": "ABC",
        "side": "long",
        "qty": 1,
        "entry_price": 100,
        "entry_filled_at": "2026-12-02T15:00:00+00:00",
        "headline": "ABC beats estimates",
        "impact_score": 9,
        "impact_category": "earnings",
        "confirmation": {},
        "status": "open",
        "stop_order_id": None,
    }
    report = build_public_brief(
        articles=[],
        candidates=[],
        positions=[{"symbol": "ABC", "unrealized_pl": 1}],
        orders=[],
        state={"active_trades": [active], "closed_trades": []},
        account={"cash": 900, "equity": 1000, "last_equity": 990},
        now=now,
        ledger_available=True,
    )
    assert report["publication_eligible"] is False
    assert report["reconciliation_required"] is True



def test_stale_or_mismatched_trailing_stop_blocks_video_eligibility():
    now = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)
    active = {
        "symbol": "ABC",
        "side": "long",
        "qty": 5,
        "entry_price": 100,
        "entry_filled_at": "2026-12-02T15:00:00+00:00",
        "headline": "ABC beats estimates",
        "impact_score": 9,
        "impact_category": "earnings",
        "confirmation": {},
        "status": "protected",
        "stop_order_id": "stop-123",
    }
    report = build_public_brief(
        articles=[],
        candidates=[],
        positions=[{"symbol": "ABC", "qty": "5", "unrealized_pl": 1}],
        orders=[],
        state={"active_trades": [active], "closed_trades": []},
        open_orders=[{
            "id": "stop-123",
            "symbol": "ABC",
            "qty": "5",
            "filled_qty": "0",
            "side": "sell",
            "type": "trailing_stop",
            "time_in_force": "gtc",
            "trail_percent": "2.0",
            "status": "new",
        }],
        account={"cash": 900, "equity": 1000, "last_equity": 990},
        now=now,
        ledger_available=True,
    )
    assert report["publication_eligible"] is False
    assert report["reconciliation_required"] is True
    assert report["trades"][0]["protective_trailing_stop_verified"] is False
