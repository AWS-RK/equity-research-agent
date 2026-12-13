import re
from datetime import date, timedelta
from urllib.parse import urlparse

import requests

SEARCH_URL = "https://api.exa.ai/search"
# Priority order: earlier entries are preferred when several sites have the call.
TRANSCRIPT_DOMAINS = ["fool.com", "capedge.com", "gurufocus.com"]
# A full call runs ~40-60k chars; anything far shorter is a stub or excerpt.
MIN_TRANSCRIPT_CHARS = 15000
WINDOW_DAYS = 14


def _published_date(result: dict) -> date | None:
    published = result.get("publishedDate")
    if not published:
        return None
    try:
        return date.fromisoformat(published[:10])
    except ValueError:
        return None


def _is_valid(result: dict, ticker: str, earnings_date: date) -> bool:
    title = result.get("title")
    text = result.get("text")
    if not title or not text:
        return False
    # Exa's includeDomains already filters server-side; checking again here means
    # a lookalike host (e.g. notafool.com) can never be saved even if one slips through.
    if _domain_rank(result) == len(TRANSCRIPT_DOMAINS):
        return False
    token = re.escape(ticker.upper())
    if not re.search(rf"(?<![A-Za-z0-9]){token}(?![A-Za-z0-9])", title):
        return False
    if "Operator" not in text or len(text) < MIN_TRANSCRIPT_CHARS:
        return False
    published = _published_date(result)
    if published is None:
        return False
    return earnings_date <= published <= earnings_date + timedelta(days=WINDOW_DAYS)


def _domain_rank(result: dict) -> int:
    host = (urlparse(result.get("url") or "").hostname or "").lower()
    for index, domain in enumerate(TRANSCRIPT_DOMAINS):
        if host == domain or host.endswith("." + domain):
            return index
    return len(TRANSCRIPT_DOMAINS)


def search_earnings_transcript(
    ticker: str, company_name: str, api_key: str, earnings_date: date
) -> dict:
    end = earnings_date + timedelta(days=WINDOW_DAYS)
    body = {
        "query": f"{company_name} ({ticker.upper()}) earnings call transcript",
        "numResults": 5,
        "includeDomains": TRANSCRIPT_DOMAINS,
        "startPublishedDate": f"{earnings_date.isoformat()}T00:00:00.000Z",
        "endPublishedDate": f"{end.isoformat()}T23:59:59.999Z",
        "contents": {"text": True},
    }
    try:
        response = requests.post(
            SEARCH_URL, headers={"x-api-key": api_key}, json=body, timeout=30
        )
        response.raise_for_status()
        results = response.json().get("results", [])
    except requests.exceptions.RequestException:
        return {}

    valid = [r for r in results if _is_valid(r, ticker, earnings_date)]
    if not valid:
        return {}
    best = sorted(valid, key=_domain_rank)[0]
    published = best["publishedDate"]
    return {
        "source": "exa",
        "url": best.get("url"),
        "title": best["title"],
        "publishedDate": published,
        "date": published[:10],
        "earnings_date": earnings_date.isoformat(),
        "transcript": best["text"],
    }
