from __future__ import annotations

import unittest
from datetime import datetime, timezone

from aiscalper.engine import record_research_candidates


class ResearchJournalTests(unittest.TestCase):
    def test_records_new_event_and_refreshes_existing_event_without_duplicates(self) -> None:
        state = {}
        candidate = {
            "event_id": "evt-aapl-2026-12-02",
            "symbol": "AAPL",
            "direction": "long",
            "category": "earnings",
            "score": 9,
            "headline": "Apple quarterly earnings beat estimates",
            "published_at": "2026-12-02T13:00:00+00:00",
            "news_domains": ["reuters.com", "cnbc.com"],
            "primary_sources": ["https://investor.apple.com/results"],
            "source_urls": ["https://www.reuters.com/example"],
        }
        first = datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc)
        second = datetime(2026, 12, 2, 14, 2, tzinfo=timezone.utc)

        record_research_candidates(state, [candidate], first)
        record_research_candidates(state, [candidate], second)

        self.assertEqual(len(state["research_events"]), 1)
        event = state["research_events"][0]
        self.assertEqual(event["first_seen_at"], first.isoformat())
        self.assertEqual(event["last_seen_at"], second.isoformat())
        self.assertEqual(event["observations"], 2)
        self.assertEqual(event["news_domains"], ["reuters.com", "cnbc.com"])

    def test_ignores_candidates_without_event_ids(self) -> None:
        state = {}
        record_research_candidates(state, [{"symbol": "MSFT"}])
        self.assertEqual(state["research_events"], [])

    def test_keeps_only_the_most_recent_three_hundred_events(self) -> None:
        state = {"research_events": [{"event_id": f"old-{i}"} for i in range(300)]}
        candidates = [
            {"event_id": "new-1", "symbol": "AAPL"},
            {"event_id": "new-2", "symbol": "MSFT"},
        ]
        record_research_candidates(state, candidates)
        self.assertEqual(len(state["research_events"]), 300)
        self.assertEqual(state["research_events"][-1]["event_id"], "new-2")


if __name__ == "__main__":
    unittest.main()
