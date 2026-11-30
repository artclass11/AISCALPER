from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from aiscalper.engine import record_daily_report
from aiscalper.social import build_daily_tweet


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
        self.assertIn("Realized", tweet) if "Realized" in tweet else self.assertIn("Gross P/L", tweet)
        self.assertIn("Paper", tweet)
        self.assertIn("primary", tweet.lower())
        self.assertIn("VWAP", tweet)


if __name__ == "__main__":
    unittest.main()
