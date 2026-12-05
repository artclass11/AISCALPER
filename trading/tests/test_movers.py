from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from aiscalper.movers import candidates_from_screener, candidates_from_watchlist_bars


class MarketMoverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc)

    def test_builds_long_and_short_candidates_from_market_movers(self) -> None:
        movers = {
            "gainers": [
                {"symbol": "FTNT", "price": 178.25, "percent_change": 8.306},
                {"symbol": "AMGN", "price": 485.35, "percent_change": 1.64},
            ],
            "losers": [
                {"symbol": "CRWV", "price": 47.94, "percent_change": -12.23},
                {"symbol": "NBIS", "price": 101.65, "percent_change": -11.493},
            ],
        }
        actives = {"most_actives": [{"symbol": "FTNT", "volume": 5_000_000}]}
        rows = candidates_from_screener(movers, actives, self.now)
        by_symbol = {row["symbol"]: row for row in rows}
        self.assertEqual(by_symbol["FTNT"]["direction"], "long")
        self.assertEqual(by_symbol["CRWV"]["direction"], "short")
        self.assertEqual(by_symbol["NBIS"]["direction"], "short")
        self.assertEqual(by_symbol["FTNT"]["candidate_type"], "market_mover")
        self.assertGreaterEqual(by_symbol["FTNT"]["score"], 8)
        self.assertEqual(by_symbol["FTNT"]["discovery"], "alpaca_screener")

    def test_rejects_small_moves_extreme_moves_and_low_price_symbols(self) -> None:
        movers = {
            "gainers": [
                {"symbol": "SMALL", "price": 20, "percent_change": 0.5},
                {"symbol": "EXTREME", "price": 20, "percent_change": 18.0},
                {"symbol": "PENNY", "price": 2.5, "percent_change": 8.0},
            ],
            "losers": [],
        }
        self.assertEqual(candidates_from_screener(movers, {}, self.now), [])

    def test_market_mover_event_id_is_stable_within_a_session(self) -> None:
        movers = {"gainers": [{"symbol": "FTNT", "price": 178.25, "percent_change": 8.3}], "losers": []}
        first = candidates_from_screener(movers, {}, self.now)[0]
        second = candidates_from_screener(movers, {}, self.now)[0]
        self.assertEqual(first["event_id"], second["event_id"])

    def test_iex_fallback_detects_intraday_movers(self) -> None:
        rows = []
        for day in range(10, 0, -1):
            stamp = datetime(2026, 12, 7, 14, 30, tzinfo=timezone.utc) - timedelta(days=day)
            rows.append({"t": stamp.isoformat().replace("+00:00", "Z"), "c": 100.0, "v": 1_000_000})
        rows.append({"t": self.now.isoformat().replace("+00:00", "Z"), "c": 108.0, "v": 1_000_000})
        result = candidates_from_watchlist_bars({"FTNT": rows}, self.now)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["direction"], "long")
        self.assertEqual(result[0]["discovery"], "iex_watchlist_fallback")
        self.assertGreaterEqual(result[0]["market_change_pct"], 7.9)


if __name__ == "__main__":
    unittest.main()
