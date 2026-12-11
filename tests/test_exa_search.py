from datetime import date
from unittest.mock import MagicMock, patch

import pytest
import requests

from agents.exa_search import SEARCH_URL, TRANSCRIPT_DOMAINS, search_earnings_transcript

EARNINGS_DATE = date(2026, 12, 2)
FOOL_URL = (
    "https://www.fool.com/earnings/call-transcripts/2026/12/03/"
    "snowflake-snow-q3-2027-earnings-call-transcript/"
)
CAPEDGE_URL = "https://www.capedge.com/transcript/snow-q3-2027"


def _result(**overrides):
    result = {
        "title": "Snowflake (SNOW) Q3 2027 Earnings Call Transcript",
        "url": FOOL_URL,
        "publishedDate": "2026-12-03T15:08:50.000Z",
        "text": "Operator: Good day.\n" + "x" * 20000,
    }
    result.update(overrides)
    return result


def _mock_response(results):
    response = MagicMock()
    response.json.return_value = {"results": results}
    return response


def _search(results):
    with patch("agents.exa_search.requests.post", return_value=_mock_response(results)):
        return search_earnings_transcript("SNOW", "Snowflake Inc.", "k", EARNINGS_DATE)


def test_search_posts_allowlist_window_and_key():
    with patch(
        "agents.exa_search.requests.post", return_value=_mock_response([_result()])
    ) as mock_post:
        search_earnings_transcript("SNOW", "Snowflake Inc.", "k", EARNINGS_DATE)

    mock_post.assert_called_once()
    args, kwargs = mock_post.call_args
    assert args[0] == SEARCH_URL
    assert kwargs["headers"]["x-api-key"] == "k"
    body = kwargs["json"]
    assert body["includeDomains"] == TRANSCRIPT_DOMAINS
    assert body["startPublishedDate"] == "2026-12-02T00:00:00.000Z"
    assert body["endPublishedDate"] == "2026-12-16T23:59:59.999Z"
    assert body["contents"] == {"text": True}
    assert "SNOW" in body["query"]
    assert "Snowflake Inc." in body["query"]
    assert "timeout" in kwargs


def test_search_returns_first_valid_result():
    result = _result()
    out = _search([result])
    assert out["source"] == "exa"
    assert out["date"] == "2026-12-03"
    assert out["earnings_date"] == "2026-12-02"
    assert out["url"] == result["url"]
    assert out["title"] == result["title"]
    assert out["publishedDate"] == result["publishedDate"]
    assert out["transcript"] == result["text"]


def test_search_rejects_title_without_ticker():
    assert _search([_result(title="Datadog Q3 2026 Earnings Call Transcript")]) == {}


@pytest.mark.parametrize("ticker", ["T", "NOW"])
def test_search_rejects_ticker_that_is_only_a_substring_of_title(ticker):
    with patch("agents.exa_search.requests.post", return_value=_mock_response([_result()])):
        assert search_earnings_transcript(ticker, "Some Co", "k", EARNINGS_DATE) == {}


def test_search_accepts_whole_token_ticker():
    assert _search([_result()]) != {}


def test_search_rejects_text_without_operator():
    assert _search([_result(text="y" * 20000)]) == {}


def test_search_rejects_short_text():
    assert _search([_result(text="Operator: hi")]) == {}


def test_search_rejects_missing_published_date():
    assert _search([_result(publishedDate=None)]) == {}


@pytest.mark.parametrize(
    "published", ["2026-09-03T00:00:00.000Z", "2026-12-20T00:00:00.000Z"]
)
def test_search_rejects_published_outside_window(published):
    assert _search([_result(publishedDate=published)]) == {}


def test_search_rejects_missing_text_or_title_without_crashing():
    bad_text = _result()
    del bad_text["text"]
    bad_title = _result()
    del bad_title["title"]
    assert _search([bad_text, bad_title]) == {}


def test_search_prefers_allowlist_order():
    out = _search([_result(url=CAPEDGE_URL), _result(url=FOOL_URL)])
    assert out["url"] == FOOL_URL


@pytest.mark.parametrize(
    "error", [requests.exceptions.HTTPError("500"), requests.exceptions.Timeout("slow")]
)
def test_search_returns_empty_on_http_error(error):
    with patch("agents.exa_search.requests.post", side_effect=error):
        assert (
            search_earnings_transcript("SNOW", "Snowflake Inc.", "k", EARNINGS_DATE) == {}
        )


def test_search_skips_invalid_then_accepts_next():
    invalid = _result(text="y" * 20000, url=CAPEDGE_URL)
    valid = _result()
    out = _search([invalid, valid])
    assert out["url"] == FOOL_URL


@pytest.mark.parametrize(
    "url",
    [
        "https://notafool.com/earnings/snowflake-snow-q3-2027-transcript/",
        "https://www.fool.com.evil.example/snowflake-snow-q3-2027-transcript/",
        "https://www.seekingalpha.com/article/snowflake-snow-q3-2027-transcript",
    ],
)
def test_search_rejects_hosts_outside_the_allowlist(url):
    assert _search([_result(url=url)]) == {}


def test_search_accepts_bare_allowlisted_host():
    url = "https://capedge.com/company/1640147/transcripts/2027/q3"
    assert _search([_result(url=url)])["url"] == url
