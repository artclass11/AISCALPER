from datetime import datetime, timezone

from aiscalper.public_brief import build_public_brief


def test_public_brief_contains_only_paper_safe_research_and_journal_fields():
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
        positions=[{"symbol": "ABC"}],
        orders=[{
            "client_order_id": "aiscalper-entry-example",
            "filled_qty": "5",
        }],
        state={"closed_trades": []},
        now=datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc),
        ledger_available=True,
    )

    assert report["paper_only"] is True
    assert report["screened_headlines"] == 50
    assert report["passed_news_gate"] == 1
    assert report["candidates"][0]["impact_score"] == 9
    assert report["journal"]["filled_entries_today"] == 1
    assert report["journal"]["open_positions"] == 1
    assert "equity" not in report["journal"]
    assert "cash" not in report["journal"]
    assert "buying_power" not in report["journal"]
    assert "account_id" not in report
