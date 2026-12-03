from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from aiscalper.news import high_impact_candidates
from aiscalper.signals import technical_confirmation_diagnostic


def make_article(domain: str, headline: str, published: str) -> dict:
    return {
        "headline": headline,
        "summary": "Quarterly earnings beat analyst estimates on stronger revenue.",
        "content": '<a href="https://investor.acme.com/news/results">official results</a>',
        "url": f"https://{domain}/markets/acme-earnings",
        "symbols": ["ACME"],
        "created_at": published,
        "updated_at": published,
    }


class NewsDecisionDiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)
        self.published = self.now.isoformat()

    def test_stale_article_has_stable_reason_code(self) -> None:
        old = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).isoformat()
        diagnostics: dict = {}
        candidates = high_impact_candidates(
            [make_article("reuters.com", "Acme earnings beat estimates", old)],
            self.now,
            diagnostics,
        )
        self.assertEqual(candidates, [])
        self.assertEqual(diagnostics["articles_screened"], 1)
        self.assertEqual(
            diagnostics["article_rejections"]["article_older_than_24h"], 1
        )

    def test_single_publisher_reports_corroboration_rejection(self) -> None:
        diagnostics: dict = {}
        candidates = high_impact_candidates(
            [make_article("reuters.com", "Acme quarterly earnings beat estimates", self.published)],
            self.now,
            diagnostics,
        )
        self.assertEqual(candidates, [])
        self.assertEqual(diagnostics["articles_scored"], 1)
        self.assertEqual(diagnostics["event_clusters"], 1)
        self.assertEqual(
            diagnostics["cluster_rejections"][
                "fewer_than_two_independent_reputable_publishers"
            ],
            1,
        )

    def test_two_publishers_and_primary_source_pass_unchanged(self) -> None:
        diagnostics: dict = {}
        rows = [
            make_article("reuters.com", "Acme quarterly earnings beat estimates", self.published),
            make_article("cnbc.com", "Acme quarterly earnings beat estimates", self.published),
        ]
        candidates = high_impact_candidates(rows, self.now, diagnostics)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(diagnostics["candidates"], 1)
        self.assertEqual(diagnostics["cluster_rejections"], {})


class FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 2, 15, 0, tzinfo=tz or timezone.utc)


class TechnicalDecisionDiagnosticsTests(unittest.TestCase):
    def test_invalid_quote_reports_reason_without_fetching_bars(self) -> None:
        client = Mock()
        client.quote.return_value = {"bp": "0", "ap": "0", "t": None}
        with patch("aiscalper.signals.datetime", FixedDateTime):
            signal, reason = technical_confirmation_diagnostic(client, "ACME", "long")
        self.assertIsNone(signal)
        self.assertEqual(reason, "invalid_or_missing_quote")
        client.bars.assert_not_called()

    def test_wide_spread_reports_reason_without_fetching_bars(self) -> None:
        client = Mock()
        client.quote.return_value = {
            "bp": "99.00",
            "ap": "101.00",
            "t": "2026-12-02T15:00:00+00:00",
        }
        with patch("aiscalper.signals.datetime", FixedDateTime):
            signal, reason = technical_confirmation_diagnostic(client, "ACME", "long")
        self.assertIsNone(signal)
        self.assertEqual(reason, "spread_above_0_20pct")
        client.bars.assert_not_called()


if __name__ == "__main__":
    unittest.main()
