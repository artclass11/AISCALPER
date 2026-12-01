from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from aiscalper.engine import record_daily_report
from aiscalper.social import build_daily_tweet, build_trade_tweet


class DailyJournalTests(unittest.TestCase):
    def test_daily_report_is_idempotent_and_uses_verified_ledger_pnl(self) -> None:
        state = {
            "active_trades": [],
            "closed_trades": [
                {
                    "closed_at": "2026-01-05T21:05:00+00:00",
                    "entry_filled_at": "2026-01-05T20:45:00+00:00",
                    "realized_pnl": 12.40,
                },
                {
                    "closed_at": "2026-01-04T20:00:00+00:00",
                    "entry_filled_at": "2026-01-04T19:00:00+00:00",
                    "realized_pnl": -4.00,
                },
            ],
            "daily_reports": [],
        }
        account = {"equity": "100012.40", "cash": "95000", "buying_power": "300000"}
        positions = [{"unrealized_pl": "3.25"}]
        now = datetime(2026, 1, 5, 16, 10, tzinfo=ZoneInfo("America/New_York"))

        self.assertTrue(record_daily_report(account, positions, state, now))
        self.assertFalse(record_daily_report(account, positions, state, now))
        report = state["daily_reports"][0]
        self.assertEqual(report["report_date"], "2026-01-05")
        self.assertEqual(report["closed_trades"], 1)
        self.assertEqual(report["wins"], 1)
        self.assertEqual(report["losses"], 0)
        self.assertEqual(report["realized_pnl"], 12.40)
        self.assertEqual(report["unrealized_pnl"], 3.25)
        self.assertEqual(report["equity"], 100012.40)
        self.assertEqual(report["filled_entries"], 1)

    def test_daily_report_waits_until_after_regular_session_close(self) -> None:
        state = {"active_trades": [], "closed_trades": [], "daily_reports": []}
        now = datetime(2026, 1, 5, 15, 59, tzinfo=ZoneInfo("America/New_York"))
        self.assertFalse(
            record_daily_report(
                {"equity": 100000, "cash": 100000, "buying_power": 200000},
                [],
                state,
                now,
            )
        )
        self.assertEqual(state["daily_reports"], [])

    def test_daily_tweet_shows_balances_pnl_logic_and_paper_label(self) -> None:
        tweet = build_daily_tweet(
            {
                "report_date": "2026-01-05",
                "equity": 100012.40,
                "cash": 95000,
                "buying_power": 300000,
                "realized_pnl": 12.40,
                "unrealized_pnl": 3.25,
                "closed_trades": 1,
                "wins": 1,
                "losses": 0,
                "open_positions": 1,
            }
        )
        self.assertLessEqual(len(tweet), 280)
        self.assertIn("Equity", tweet)
        self.assertIn("Cash", tweet)
        self.assertIn("$100,012.40", tweet)
        self.assertIn("$300,000.00", tweet)
        self.assertTrue("Gross P/L" in tweet or "Realized" in tweet)
        self.assertIn("Paper", tweet)
        self.assertIn("primary", tweet.lower())
        self.assertIn("VWAP", tweet)


    def test_closed_trade_post_includes_balance_logic_and_realized_pnl(self) -> None:
        tweet = build_trade_tweet(
            {
                "symbol": "AAPL",
                "side": "long",
                "entry_price": 250.00,
                "exit_price": 257.50,
                "realized_pnl": 7.50,
                "realized_pnl_pct": 3.00,
                "impact_score": 9,
                "impact_category": "earnings",
                "headline": "Quarterly earnings beat expectations",
                "paper_equity_at_exit": 100007.50,
                "paper_cash_at_exit": 98000.00,
                "paper_buying_power_at_exit": 300000.00,
            }
        )
        self.assertLessEqual(len(tweet), 280)
        self.assertIn("AAPL LONG CLOSED", tweet)
        self.assertIn("Gross P/L", tweet)
        self.assertIn("Equity", tweet)
        self.assertIn("$100,007.50", tweet)
        self.assertIn("Logic 9/10", tweet)
        self.assertIn("Paper account only", tweet)



if __name__ == "__main__":
    unittest.main()
