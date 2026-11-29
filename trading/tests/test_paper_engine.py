from __future__ import annotations

import os
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import requests

from aiscalper.engine import trade_pnl
from aiscalper.news import high_impact_candidates, score_article
from aiscalper.signals import size_position
from aiscalper.social import build_trade_tweet, post_buffer_trade


def article(source: str, url: str, headline: str, published: str) -> dict:
    return {
        "id": hash((source, headline)) % 10_000_000,
        "headline": headline,
        "summary": "Quarterly earnings beat analyst estimates on stronger revenue.",
        "content": '<a href="https://investor.acme.com/news/quarterly-results">official results</a>',
        "source": source,
        "url": url,
        "symbols": ["ACME"],
        "created_at": published,
        "updated_at": published,
    }


class NewsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime.now(timezone.utc)
        self.published = self.now.isoformat().replace("+00:00", "Z")
        self.headline = "Acme quarterly earnings beat analyst estimates"

    def test_requires_two_independent_publishers_and_primary_source(self) -> None:
        rows = [
            article("Reuters", "https://www.reuters.com/markets/acme-earnings", self.headline, self.published),
            article("CNBC", "https://www.cnbc.com/acme-earnings.html", self.headline, self.published),
        ]
        candidates = high_impact_candidates(rows, self.now)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["symbol"], "ACME")
        self.assertEqual(candidates[0]["direction"], "long")
        self.assertGreaterEqual(candidates[0]["score"], 8)
        self.assertTrue(candidates[0]["primary_sources"])

    def test_single_publisher_is_not_enough(self) -> None:
        rows = [
            article("Reuters", "https://www.reuters.com/markets/acme-earnings", self.headline, self.published)
        ]
        self.assertEqual(high_impact_candidates(rows, self.now), [])

    def test_mixed_earnings_and_guidance_is_not_directional(self) -> None:
        row = article(
            "Reuters",
            "https://www.reuters.com/markets/acme-earnings",
            "Acme quarterly earnings miss estimates but raises full-year guidance",
            self.published,
        )
        self.assertIsNone(score_article(row, self.now))

    def test_merger_headlines_are_skipped_without_ticker_role_mapping(self) -> None:
        row = article(
            "Reuters",
            "https://www.reuters.com/markets/acme-deal",
            "Acme agrees to be acquired in a definitive merger agreement",
            self.published,
        )
        self.assertIsNone(score_article(row, self.now))

    def test_stale_news_is_rejected(self) -> None:
        stale = (self.now.replace(microsecond=0)).timestamp() - 26 * 60 * 60
        old = datetime.fromtimestamp(stale, timezone.utc).isoformat()
        row = article("Reuters", "https://www.reuters.com/markets/acme-earnings", self.headline, old)
        self.assertIsNone(score_article(row, self.now))


class RiskAndReportingTests(unittest.TestCase):
    def test_size_respects_position_cap(self) -> None:
        qty, limit_price = size_position(100_000, 100.0, "long")
        self.assertGreater(qty, 0)
        self.assertLessEqual(qty * limit_price, 2_000.0)
        self.assertGreater(limit_price, 100.0)

    def test_short_entry_limit_is_bounded_below_bid(self) -> None:
        qty, limit_price = size_position(100_000, 100.0, "short")
        self.assertGreater(qty, 0)
        self.assertLess(limit_price, 100.0)
        self.assertLessEqual(qty * limit_price, 2_000.0)

    def test_long_and_short_pnl_are_directional(self) -> None:
        long = {"entry_price": 100.0, "qty": 10, "side": "long"}
        short = {"entry_price": 100.0, "qty": 10, "side": "short"}
        self.assertEqual(trade_pnl(long, 110.0, 10)[0], 100.0)
        self.assertEqual(trade_pnl(short, 90.0, 10)[0], 100.0)
        self.assertEqual(trade_pnl(long, 90.0, 10)[0], -100.0)
        self.assertEqual(trade_pnl(short, 110.0, 10)[0], -100.0)

    def test_tweet_contains_realized_pnl_logic_and_paper_label(self) -> None:
        trade = {
            "symbol": "ACME",
            "side": "long",
            "entry_price": 100.0,
            "exit_price": 110.0,
            "realized_pnl": 100.0,
            "realized_pnl_pct": 10.0,
            "headline": "Acme quarterly earnings beat analyst estimates",
            "impact_score": 9,
            "impact_category": "earnings",
        }
        tweet = build_trade_tweet(trade)
        self.assertIn("Gross P/L (pre-fees)", tweet)
        self.assertIn("earnings beat", tweet)
        self.assertIn("Logic 9/10: earnings", tweet)
        self.assertIn("\n", tweet)
        self.assertIn("paper account only", tweet.lower())
        self.assertLessEqual(len(tweet), 280)




class BufferPublishingTests(unittest.TestCase):
    def closed_trade(self) -> dict:
        return {
            "symbol": "ACME",
            "side": "long",
            "entry_price": 100.0,
            "exit_price": 110.0,
            "realized_pnl": 100.0,
            "realized_pnl_pct": 10.0,
            "headline": "Acme quarterly earnings beat analyst estimates",
            "impact_score": 9,
            "impact_category": "earnings",
        }

    @patch.dict(os.environ, {"BUFFER_API_KEY": "buffer-test-key"})
    @patch("aiscalper.social.requests.post")
    def test_creates_automatic_buffer_queue_post_for_configured_x_channel(self, mocked_post) -> None:
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "data": {"createPost": {"post": {
                "id": "buffer-post-123",
                "status": "buffer",
                "dueAt": "2026-11-30T08:17:00+05:30",
            }}}
        }
        mocked_post.return_value = response

        status, post_id, due_at = post_buffer_trade(self.closed_trade())

        self.assertEqual(status, "queued_in_buffer")
        self.assertEqual(post_id, "buffer-post-123")
        self.assertEqual(due_at, "2026-11-30T08:17:00+05:30")
        args, kwargs = mocked_post.call_args
        self.assertEqual(args[0], "https://api.buffer.com")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer buffer-test-key")
        post_input = kwargs["json"]["variables"]["input"]
        self.assertEqual(post_input["channelId"], "6b0be0dc8541f09ecbe183a2")
        self.assertEqual(post_input["schedulingType"], "automatic")
        self.assertEqual(post_input["mode"], "addToQueue")
        self.assertIn("AISCALPER PAPER", post_input["text"])

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_buffer_key_keeps_report_waiting(self) -> None:
        status, post_id, due_at = post_buffer_trade(self.closed_trade())
        self.assertEqual(status, "waiting_for_buffer_credentials")
        self.assertIsNone(post_id)
        self.assertIsNone(due_at)

    @patch.dict(os.environ, {"BUFFER_API_KEY": "buffer-test-key"})
    @patch("aiscalper.social.requests.post", side_effect=requests.Timeout("timed out"))
    def test_ambiguous_timeout_requires_reconciliation_not_retry(self, mocked_post) -> None:
        status, post_id, due_at = post_buffer_trade(self.closed_trade())
        self.assertEqual(status, "reconciliation_required")
        self.assertIsNone(post_id)
        self.assertIsNone(due_at)

    @patch.dict(os.environ, {"BUFFER_API_KEY": "buffer-test-key"})
    @patch("aiscalper.social.requests.post")
    def test_explicit_buffer_mutation_error_is_blocked(self, mocked_post) -> None:
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "data": {"createPost": {"message": "Channel posting limit reached"}}
        }
        mocked_post.return_value = response
        status, post_id, due_at = post_buffer_trade(self.closed_trade())
        self.assertEqual(status, "blocked")
        self.assertIsNone(post_id)
        self.assertIsNone(due_at)


if __name__ == "__main__":
    unittest.main()
