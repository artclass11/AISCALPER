from __future__ import annotations

import hashlib
import html
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from typing import Any

MAX_NEWS_AGE_HOURS = 24
MIN_IMPACT_SCORE = 8

PRIMARY_DOMAINS = {
    "sec.gov", "fda.gov", "justice.gov", "ftc.gov", "federalreserve.gov",
    "bls.gov", "bea.gov", "treasury.gov", "cftc.gov", "occ.gov",
    "federalregister.gov", "supremecourt.gov", "europa.eu", "ec.europa.eu",
    "gov.uk", "bankofengland.co.uk", "ecb.europa.eu", "bis.org",
}
NEWS_DOMAINS = {
    "reuters.com", "apnews.com", "bloomberg.com", "cnbc.com", "wsj.com",
    "ft.com", "marketwatch.com", "barrons.com", "finance.yahoo.com",
    "yahoo.com", "benzinga.com", "businesswire.com", "prnewswire.com",
    "morningstar.com", "investing.com", "nasdaq.com", "foxbusiness.com",
    "thefly.com", "seekingalpha.com",
}
STOP_WORDS = {
    "the", "and", "for", "with", "from", "after", "before", "amid", "over",
    "under", "into", "its", "their", "this", "that", "company", "shares",
    "stock", "stocks", "says", "said", "update", "what", "why", "how",
    "will", "could", "would", "has", "have", "had", "are", "was", "were",
    "new", "report", "reports", "reported", "market", "markets",
}

IMPACT_RULES = [
    ("earnings", 9, re.compile(
        r"\b(earnings|quarterly results|quarter results|eps|revenue)\b.{0,100}"
        r"\b(beat|beats|miss|misses|surprise|surpasses|fell short)\b"
        r"|\b(beat|beats|miss|misses|surpasses|fell short)\b.{0,100}"
        r"\b(earnings|estimates|eps|revenue|quarter)\b", re.I | re.S)),
    ("guidance", 9, re.compile(
        r"\b(guidance|outlook|forecast)\b.{0,100}"
        r"\b(raises|raised|lifts|lifted|cuts|cut|lowers|lowered|withdraws|withdrawn)\b"
        r"|\b(raises|raised|cuts|cut|lowers|lowered|withdraws|withdrawn)\b.{0,100}"
        r"\b(guidance|outlook|forecast)\b", re.I | re.S)),
    ("merger_acquisition", 10, re.compile(
        r"\b(definitive merger|merger agreement|to be acquired|acquisition agreement|"
        r"takeover offer|buyout offer|deal terminated|deal collapses)\b", re.I)),
    ("fda_or_clinical", 10, re.compile(
        r"\b(fda approves|fda approval|fda rejects|fda rejection|phase 3 trial|"
        r"phase iii trial|clinical trial meets|clinical trial fails|complete response letter)\b",
        re.I)),
    ("insolvency_or_fraud", 10, re.compile(
        r"\b(bankruptcy|chapter 11|defaulted on|debt default|accounting fraud|"
        r"financial fraud|restatement of financial results|material weakness in controls)\b",
        re.I)),
    ("regulatory_or_court", 9, re.compile(
        r"\b(sec charges|doj charges|regulator blocks|court blocks|court overturns|"
        r"antitrust ruling|major regulatory approval|regulatory investigation|"
        r"criminal investigation|major settlement)\b", re.I)),
    ("contract_or_recall", 8, re.compile(
        r"\b(major contract|multi.?billion contract|government contract|"
        r"contract awarded|contract terminated|contract cancelled|product recall|"
        r"nationwide recall|production halted)\b", re.I)),
]

POSITIVE = re.compile(
    r"\b(beat|beats|surpassed|surpasses|above expectations|raises guidance|"
    r"raised guidance|lifts guidance|fda approves|approved by fda|cleared by fda|"
    r"phase 3 trial succeeds|meets primary endpoint|wins contract|contract awarded|"
    r"record profit|deal at a premium|to be acquired at a premium)\b", re.I)
NEGATIVE = re.compile(
    r"\b(miss|misses|fell short|below expectations|cuts guidance|cut guidance|"
    r"lowers guidance|withdraws guidance|fda rejects|rejected by fda|"
    r"trial fails|misses primary endpoint|bankruptcy|chapter 11|default|"
    r"fraud|restatement|investigation|charged by|regulator blocks|court blocks|"
    r"contract terminated|contract cancelled|product recall|production halted)\b", re.I)


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def clean_html(value: str) -> str:
    value = re.sub(r"<script\b[^>]*>.*?</script>", " ", value or "", flags=re.I | re.S)
    value = re.sub(r"<style\b[^>]*>.*?</style>", " ", value, flags=re.I | re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value))).strip()


def extract_urls(value: str) -> set[str]:
    value = value or ""
    matches = set(re.findall(r"""href\s*=\s*["'](https?://[^"']+)["']""", value, re.I))
    matches.update(re.findall(r"https?://[^\s<>\"']+", html.unescape(value)))
    return {u.rstrip(".,);]") for u in matches}


def host_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def domain_matches(host: str, domains: set[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def is_primary_url(url: str) -> bool:
    host = host_of(url)
    if domain_matches(host, PRIMARY_DOMAINS):
        return True
    first = host.split(".")[0] if host else ""
    return first in {"ir", "investor", "investors", "newsroom", "press", "media"}


def reputable_news_domain(url: str) -> bool:
    return domain_matches(host_of(url), NEWS_DOMAINS)


def event_direction(text: str, category: str) -> str | None:
    # Buyer and target react differently; skip M&A until ticker roles are parsed.
    if category == "merger_acquisition":
        return None
    positive, negative = bool(POSITIVE.search(text)), bool(NEGATIVE.search(text))
    if positive == negative:
        return None
    return "long" if positive else "short"


def _score_article_with_reason(
    article: dict[str, Any], now: datetime | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    now = now or datetime.now(timezone.utc)
    published = parse_time(article.get("created_at") or article.get("updated_at"))
    if published is None:
        return None, "missing_or_invalid_timestamp"
    if now - published > timedelta(hours=MAX_NEWS_AGE_HOURS):
        return None, "article_older_than_24h"
    if published > now + timedelta(minutes=5):
        return None, "future_dated_article"

    title = clean_html(str(article.get("headline", "")))
    summary = clean_html(str(article.get("summary", "")))
    text = " ".join((title, summary))
    if not title:
        return None, "missing_headline"
    raw_symbols = article.get("symbols", [])
    if not raw_symbols:
        return None, "missing_symbols"

    matched = [
        (category, score)
        for category, score, pattern in IMPACT_RULES
        if pattern.search(text)
    ]
    if not matched:
        return None, "no_high_impact_pattern"
    category, score = max(matched, key=lambda item: item[1])
    direction = event_direction(text, category)
    if direction is None:
        return None, "ambiguous_or_unsupported_direction"
    if score < MIN_IMPACT_SCORE:
        return None, "impact_score_below_minimum"

    symbols = [
        str(symbol).upper()
        for symbol in raw_symbols
        if re.fullmatch(r"[A-Z][A-Z0-9.\\-]{0,9}", str(symbol).upper())
    ]
    if not symbols:
        return None, "no_valid_ticker_symbols"

    urls = extract_urls(str(article.get("content", "")))
    if article.get("url"):
        urls.add(str(article["url"]))
    return {
        "category": category,
        "score": score,
        "direction": direction,
        "headline": title,
        "summary": summary,
        "published_at": published.isoformat(),
        "symbols": symbols,
        "source_domain": host_of(str(article.get("url") or "")),
        "urls": sorted(urls),
    }, None


def score_article(article: dict[str, Any], now: datetime | None = None) -> dict[str, Any] | None:
    """Return an article only when it passes the unchanged impact and direction gates."""
    scored, _reason = _score_article_with_reason(article, now)
    return scored

def _tokens(row: dict[str, Any]) -> set[str]:
    words = re.findall(r"[a-z0-9]{3,}", (row["headline"] + " " + row["summary"]).lower())
    return {word for word in words if word not in STOP_WORDS}


def _similar_event(a: dict[str, Any], b: dict[str, Any]) -> bool:
    left, right = _tokens(a), _tokens(b)
    if not left or not right:
        return False
    overlap = len(left & right)
    return overlap >= 2 and overlap / max(1, min(len(left), len(right))) >= 0.25


def high_impact_candidates(
    articles: list[dict[str, Any]],
    now: datetime | None = None,
    diagnostics: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return corroborated candidates and optionally report why articles/events were rejected."""
    report: dict[str, Any] = {
        "articles_screened": len(articles),
        "articles_scored": 0,
        "article_rejections": {},
        "event_clusters": 0,
        "cluster_rejections": {},
        "candidates": 0,
    }
    clusters: list[dict[str, Any]] = []
    for article in articles:
        scored, reason = _score_article_with_reason(article, now)
        if not scored:
            key = reason or "unknown_article_rejection"
            bucket = report["article_rejections"]
            bucket[key] = bucket.get(key, 0) + 1
            continue
        report["articles_scored"] += 1
        for symbol in scored["symbols"]:
            row = {**scored, "symbol": symbol}
            target = None
            for group in clusters:
                same_key = (
                    group["symbol"], group["category"], group["direction"]
                ) == (symbol, row["category"], row["direction"])
                if same_key and any(_similar_event(row, old) for old in group["articles"]):
                    target = group
                    break
            if target is None:
                target = {
                    "symbol": symbol,
                    "category": row["category"],
                    "direction": row["direction"],
                    "articles": [],
                }
                clusters.append(target)
            target["articles"].append(row)

    output = []
    report["event_clusters"] = len(clusters)
    for group in clusters:
        rows = group["articles"]
        news_domains = {
            row["source_domain"] for row in rows
            if row["source_domain"] and reputable_news_domain("https://" + row["source_domain"])
        }
        primary_urls = sorted({
            url for row in rows for url in row["urls"] if is_primary_url(url)
        })
        # Preserve the exact original fail-closed rule; count both failed conditions.
        rejected = False
        if len(news_domains) < 2:
            bucket = report["cluster_rejections"]
            bucket["fewer_than_two_independent_reputable_publishers"] = (
                bucket.get("fewer_than_two_independent_reputable_publishers", 0) + 1
            )
            rejected = True
        if not primary_urls:
            bucket = report["cluster_rejections"]
            bucket["missing_primary_source_url"] = (
                bucket.get("missing_primary_source_url", 0) + 1
            )
            rejected = True
        if rejected:
            continue

        latest = max(rows, key=lambda row: row["published_at"])
        source_urls = sorted({url for row in rows for url in row["urls"]})
        event_id = hashlib.sha256(
            f'{group["symbol"]}|{group["category"]}|{group["direction"]}|{latest["published_at"][:10]}'.encode()
        ).hexdigest()[:16]
        output.append({
            "event_id": event_id,
            "symbol": group["symbol"],
            "direction": group["direction"],
            "category": group["category"],
            "score": max(row["score"] for row in rows),
            "headline": latest["headline"],
            "published_at": latest["published_at"],
            "news_domains": sorted(news_domains),
            "primary_sources": primary_urls,
            "source_urls": source_urls,
            "articles_count": len(rows),
        })

    output = sorted(output, key=lambda row: (row["score"], row["published_at"]), reverse=True)
    report["candidates"] = len(output)
    if diagnostics is not None:
        diagnostics.clear()
        diagnostics.update(report)
    return output
