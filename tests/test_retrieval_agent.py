import json
from datetime import date, timedelta

import requests

from agents.retrieval_agent import derive_year_quarter, derive_fiscal_quarter_guess, derive_earnings_date


def test_derive_year_quarter_q3_boundary():
    assert derive_year_quarter(date(2026, 7, 31)) == (2026, 3)


def test_derive_year_quarter_q1():
    assert derive_year_quarter(date(2026, 2, 15)) == (2026, 1)


def test_derive_year_quarter_q4():
    assert derive_year_quarter(date(2025, 12, 31)) == (2025, 4)


def test_derive_fiscal_quarter_guess_matches_snow_q2_fy2027():
    # Confirmed live against Alpha Vantage: SNOW's own "Second Quarter of
    # Fiscal 2027" press release covers the period ended July 31, 2026.
    assert derive_fiscal_quarter_guess(date(2026, 7, 31)) == "2027Q2"


def test_derive_fiscal_quarter_guess_matches_snow_q4_fy2026():
    # Confirmed live: SNOW's "Fourth Quarter and Full-Year of Fiscal 2026"
    # covers the period ended January 31, 2026.
    assert derive_fiscal_quarter_guess(date(2026, 1, 31)) == "2026Q4"


def test_derive_fiscal_quarter_guess_matches_snow_q1_fy2027():
    assert derive_fiscal_quarter_guess(date(2026, 4, 30)) == "2027Q1"


def test_derive_earnings_date_uses_report_date():
    assert derive_earnings_date({"reportDate": "2026-12-02", "filingDate": "2026-12-03"}) == date(2026, 12, 2)


def test_derive_earnings_date_falls_back_to_filing_date():
    assert derive_earnings_date({"reportDate": "", "filingDate": "2026-12-03"}) == date(2026, 12, 3)


def test_fiscal_quarter_from_earnings_date_matches_snow_calls():
    for earnings_date, label in [
        (date(2026, 2, 25), "2026Q4"),
        (date(2026, 5, 27), "2027Q1"),
        (date(2026, 9, 2), "2027Q2"),
        (date(2026, 12, 2), "2027Q3"),
    ]:
        assert derive_fiscal_quarter_guess(earnings_date - timedelta(days=30)) == label


from unittest.mock import patch

from agents.retrieval_agent import run


FIXTURE_SUBMISSIONS = {
    "name": "Snowflake Inc.",
    "filings": {
        "recent": {
            "form": ["10-Q", "8-K"],
            "filingDate": ["2026-09-04", "2026-09-02"],
            "reportDate": ["2026-07-31", "2026-09-02"],
            "accessionNumber": ["0001640147-26-000037", "0001640147-26-000033"],
            "items": ["", "2.02,9.01"],
            "primaryDocument": ["snow-20260731.htm", "snow-20260902.htm"],
        }
    }
}

FIXTURE_INDEX_HTML = """
<tr><td>1</td><td>8-K</td><td><a href="/Archives/edgar/data/1640147/000164014726000033/snow-20260902.htm">snow-20260902.htm</a></td><td>8-K</td></tr>
<tr><td>2</td><td>EX-99.1</td><td><a href="/Archives/edgar/data/1640147/000164014726000033/fy2027q2earnings.htm">fy2027q2earnings.htm</a></td><td>EX-99.1</td></tr>
"""

FIXTURE_TRANSCRIPT = {"ticker": "SNOW", "date": "2026-09-02", "transcript": "..."}

FIXTURE_EARNINGS = {
    "symbol": "SNOW",
    "quarterlyEarnings": [
        {"fiscalDateEnding": "2026-07-31", "reportedDate": "2026-09-02", "reportedEPS": "0.35"}
    ],
}


def test_run_saves_all_documents_and_builds_freshness_report(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setenv("API_NINJAS_KEY", "test-ninjas-key")
    monkeypatch.setenv("ALPHA_VANTAGE_KEY", "test-av-key")
    monkeypatch.setenv("EXA_API_KEY", "")  # empty, not unset: load_dotenv would refill an unset var from .env

    with patch("agents.retrieval_agent.get_cik_for_ticker", return_value=1640147) as mock_cik, \
         patch("agents.retrieval_agent.get_submissions", return_value=FIXTURE_SUBMISSIONS), \
         patch("agents.retrieval_agent.download_document", return_value="<html>doc</html>") as mock_download, \
         patch("agents.retrieval_agent.get_filing_index_html", return_value=FIXTURE_INDEX_HTML), \
         patch("agents.retrieval_agent.get_transcript", return_value=FIXTURE_TRANSCRIPT) as mock_transcript, \
         patch("agents.retrieval_agent.get_earnings", return_value=FIXTURE_EARNINGS):

        freshness_report = run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_cik.assert_called_once_with("SNOW", "Test User test@example.com")
    mock_transcript.assert_called_once_with("SNOW", "test-ninjas-key", year=2026, quarter=3)
    assert mock_download.call_count == 2

    data_dir = tmp_path / "SNOW"
    saved_files = {p.name for p in data_dir.iterdir()}
    assert "SNOW_10-Q_2026-09-04.htm" in saved_files
    assert "SNOW_8K_EX99.1_2026-09-02.htm" in saved_files
    assert "SNOW_transcript_2026-09-02.json" in saved_files
    assert "SNOW_earnings_alphavantage.json" in saved_files

    documents_reported = {entry["document"] for entry in freshness_report}
    assert documents_reported == set(saved_files)
    for entry in freshness_report:
        assert "is_fresh" in entry
        assert "age_days" in entry


def test_run_continues_when_transcript_endpoint_is_gated(tmp_path, monkeypatch):
    # Discovered live against the real API Ninjas free tier: the earnings
    # transcript endpoint returns 400 with an error body for accounts without
    # a paid subscription. A gated/unavailable transcript must not crash the
    # whole run -- every other independent data source should still complete.
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setenv("API_NINJAS_KEY", "test-ninjas-key")
    monkeypatch.setenv("ALPHA_VANTAGE_KEY", "test-av-key")
    monkeypatch.setenv("EXA_API_KEY", "")  # empty, not unset: load_dotenv would refill an unset var from .env

    http_error = requests.exceptions.HTTPError("400 Client Error: Bad Request")

    with patch("agents.retrieval_agent.get_cik_for_ticker", return_value=1640147), \
         patch("agents.retrieval_agent.get_submissions", return_value=FIXTURE_SUBMISSIONS), \
         patch("agents.retrieval_agent.download_document", return_value="<html>doc</html>"), \
         patch("agents.retrieval_agent.get_filing_index_html", return_value=FIXTURE_INDEX_HTML), \
         patch("agents.retrieval_agent.get_transcript", side_effect=http_error), \
         patch("agents.retrieval_agent.get_earnings_call_transcript", return_value={}) as mock_fallback, \
         patch("agents.retrieval_agent.get_earnings", return_value=FIXTURE_EARNINGS) as mock_earnings:

        freshness_report = run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_earnings.assert_called_once_with("SNOW", "test-av-key")
    mock_fallback.assert_called_once_with("SNOW", "test-av-key", "2027Q2")

    data_dir = tmp_path / "SNOW"
    transcript_path = data_dir / "SNOW_transcript_2026-09-02.json"
    assert transcript_path.exists()
    saved = json.loads(transcript_path.read_text(encoding="utf-8"))
    assert "error" in saved

    documents_reported = {entry["document"] for entry in freshness_report}
    assert transcript_path.name not in documents_reported
    assert "SNOW_earnings_alphavantage.json" in documents_reported


def test_run_uses_alpha_vantage_fallback_when_it_has_the_transcript(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setenv("API_NINJAS_KEY", "test-ninjas-key")
    monkeypatch.setenv("ALPHA_VANTAGE_KEY", "test-av-key")
    monkeypatch.setenv("EXA_API_KEY", "")  # empty, not unset: load_dotenv would refill an unset var from .env

    http_error = requests.exceptions.HTTPError("400 Client Error: Bad Request")
    fallback_transcript = {
        "symbol": "SNOW",
        "quarter": "2027Q2",
        "transcript": [{"speaker": "Sridhar Ramaswamy", "title": "CEO", "content": "Thanks, everyone."}],
    }

    with patch("agents.retrieval_agent.get_cik_for_ticker", return_value=1640147), \
         patch("agents.retrieval_agent.get_submissions", return_value=FIXTURE_SUBMISSIONS), \
         patch("agents.retrieval_agent.download_document", return_value="<html>doc</html>"), \
         patch("agents.retrieval_agent.get_filing_index_html", return_value=FIXTURE_INDEX_HTML), \
         patch("agents.retrieval_agent.get_transcript", side_effect=http_error), \
         patch("agents.retrieval_agent.get_earnings_call_transcript", return_value=fallback_transcript), \
         patch("agents.retrieval_agent.get_earnings", return_value=FIXTURE_EARNINGS):

        run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    data_dir = tmp_path / "SNOW"
    transcript_path = data_dir / "SNOW_transcript_2026-09-02.json"
    saved = json.loads(transcript_path.read_text(encoding="utf-8"))
    assert "error" not in saved
    assert saved == fallback_transcript


def _failing_sources_patches():
    http_error = requests.exceptions.HTTPError("400 Client Error: Bad Request")
    return [
        patch("agents.retrieval_agent.get_cik_for_ticker", return_value=1640147),
        patch("agents.retrieval_agent.get_submissions", return_value=FIXTURE_SUBMISSIONS),
        patch("agents.retrieval_agent.download_document", return_value="<html>doc</html>"),
        patch("agents.retrieval_agent.get_filing_index_html", return_value=FIXTURE_INDEX_HTML),
        patch("agents.retrieval_agent.get_transcript", side_effect=http_error),
        patch("agents.retrieval_agent.get_earnings", return_value=FIXTURE_EARNINGS),
    ]


def test_run_reports_transcript_freshness_by_earnings_date(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setenv("API_NINJAS_KEY", "test-ninjas-key")
    monkeypatch.setenv("ALPHA_VANTAGE_KEY", "test-av-key")
    monkeypatch.setenv("EXA_API_KEY", "")  # empty, not unset: load_dotenv would refill an unset var from .env
    transcript_without_date = {"ticker": "SNOW", "transcript": "..."}

    with patch("agents.retrieval_agent.get_cik_for_ticker", return_value=1640147), \
         patch("agents.retrieval_agent.get_submissions", return_value=FIXTURE_SUBMISSIONS), \
         patch("agents.retrieval_agent.download_document", return_value="<html>doc</html>"), \
         patch("agents.retrieval_agent.get_filing_index_html", return_value=FIXTURE_INDEX_HTML), \
         patch("agents.retrieval_agent.get_transcript", return_value=transcript_without_date), \
         patch("agents.retrieval_agent.get_earnings", return_value=FIXTURE_EARNINGS):

        freshness_report = run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    rows = {e["document"]: e for e in freshness_report}
    assert rows["SNOW_transcript_2026-09-02.json"]["document_date"] == "2026-09-02"


def test_run_uses_exa_when_other_sources_fail(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setenv("API_NINJAS_KEY", "test-ninjas-key")
    monkeypatch.setenv("ALPHA_VANTAGE_KEY", "test-av-key")
    monkeypatch.setenv("EXA_API_KEY", "exa-key")
    exa_result = {"source": "exa", "date": "2026-09-09", "transcript": "Operator: ..."}

    p = _failing_sources_patches()
    with p[0], p[1], p[2], p[3], p[4], p[5], \
         patch("agents.retrieval_agent.get_earnings_call_transcript", return_value={}), \
         patch("agents.retrieval_agent.search_earnings_transcript", return_value=exa_result) as mock_exa:

        freshness_report = run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_exa.assert_called_once_with("SNOW", "Snowflake Inc.", "exa-key", date(2026, 9, 2))
    saved = json.loads((tmp_path / "SNOW" / "SNOW_transcript_2026-09-02.json").read_text(encoding="utf-8"))
    assert saved == exa_result
    assert "SNOW_transcript_2026-09-02.json" in {e["document"] for e in freshness_report}


def test_run_skips_exa_without_key(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setenv("API_NINJAS_KEY", "test-ninjas-key")
    monkeypatch.setenv("ALPHA_VANTAGE_KEY", "test-av-key")
    monkeypatch.setenv("EXA_API_KEY", "")  # empty, not unset: load_dotenv would refill an unset var from .env

    p = _failing_sources_patches()
    with p[0], p[1], p[2], p[3], p[4], p[5], \
         patch("agents.retrieval_agent.get_earnings_call_transcript", return_value={}), \
         patch("agents.retrieval_agent.search_earnings_transcript") as mock_exa:

        freshness_report = run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_exa.assert_not_called()
    saved = json.loads((tmp_path / "SNOW" / "SNOW_transcript_2026-09-02.json").read_text(encoding="utf-8"))
    assert "error" in saved
    assert "SNOW_transcript_2026-09-02.json" not in {e["document"] for e in freshness_report}


def test_run_skips_exa_when_alpha_vantage_succeeds(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setenv("API_NINJAS_KEY", "test-ninjas-key")
    monkeypatch.setenv("ALPHA_VANTAGE_KEY", "test-av-key")
    monkeypatch.setenv("EXA_API_KEY", "exa-key")

    p = _failing_sources_patches()
    with p[0], p[1], p[2], p[3], p[4], p[5], \
         patch("agents.retrieval_agent.get_earnings_call_transcript", return_value={"transcript": [{"content": "hi"}]}), \
         patch("agents.retrieval_agent.search_earnings_transcript") as mock_exa:

        run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_exa.assert_not_called()


def test_run_without_earnings_8k_saves_unavailable_transcript(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setenv("API_NINJAS_KEY", "test-ninjas-key")
    monkeypatch.setenv("ALPHA_VANTAGE_KEY", "test-av-key")
    monkeypatch.setenv("EXA_API_KEY", "exa-key")
    only_10q = {
        "name": "Snowflake Inc.",
        "filings": {
            "recent": {
                "form": ["10-Q"],
                "filingDate": ["2026-09-04"],
                "reportDate": ["2026-07-31"],
                "accessionNumber": ["0001640147-26-000037"],
                "items": [""],
                "primaryDocument": ["snow-20260731.htm"],
            }
        },
    }

    with patch("agents.retrieval_agent.get_cik_for_ticker", return_value=1640147), \
         patch("agents.retrieval_agent.get_submissions", return_value=only_10q), \
         patch("agents.retrieval_agent.download_document", return_value="<html>doc</html>"), \
         patch("agents.retrieval_agent.get_transcript") as mock_ninjas, \
         patch("agents.retrieval_agent.get_earnings_call_transcript") as mock_av, \
         patch("agents.retrieval_agent.search_earnings_transcript") as mock_exa, \
         patch("agents.retrieval_agent.get_earnings", return_value=FIXTURE_EARNINGS):

        freshness_report = run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_ninjas.assert_not_called()
    mock_av.assert_not_called()
    mock_exa.assert_not_called()
    data_dir = tmp_path / "SNOW"
    saved = json.loads((data_dir / "SNOW_transcript_unavailable.json").read_text(encoding="utf-8"))
    assert saved == {"error": "no earnings 8-K found"}
    assert (data_dir / "SNOW_earnings_alphavantage.json").exists()
    assert "SNOW_transcript_unavailable.json" not in {e["document"] for e in freshness_report}


def _env(monkeypatch, exa_key):
    monkeypatch.setenv("SEC_USER_AGENT", "Test User test@example.com")
    monkeypatch.setenv("API_NINJAS_KEY", "test-ninjas-key")
    monkeypatch.setenv("ALPHA_VANTAGE_KEY", "test-av-key")
    monkeypatch.setenv("EXA_API_KEY", exa_key)  # setenv, not delenv: load_dotenv would refill from .env


def test_run_falls_through_when_api_ninjas_returns_empty_body(tmp_path, monkeypatch):
    _env(monkeypatch, "")
    av = {"transcript": [{"content": "hi"}]}
    with patch("agents.retrieval_agent.get_cik_for_ticker", return_value=1640147), \
         patch("agents.retrieval_agent.get_submissions", return_value=FIXTURE_SUBMISSIONS), \
         patch("agents.retrieval_agent.download_document", return_value="<html>doc</html>"), \
         patch("agents.retrieval_agent.get_filing_index_html", return_value=FIXTURE_INDEX_HTML), \
         patch("agents.retrieval_agent.get_transcript", return_value={}), \
         patch("agents.retrieval_agent.get_earnings", return_value=FIXTURE_EARNINGS), \
         patch("agents.retrieval_agent.get_earnings_call_transcript", return_value=av) as mock_av:
        run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_av.assert_called_once()
    saved = json.loads((tmp_path / "SNOW" / "SNOW_transcript_2026-09-02.json").read_text(encoding="utf-8"))
    assert saved == av


def test_run_skips_fallbacks_when_api_ninjas_succeeds(tmp_path, monkeypatch):
    _env(monkeypatch, "exa-key")
    with patch("agents.retrieval_agent.get_cik_for_ticker", return_value=1640147), \
         patch("agents.retrieval_agent.get_submissions", return_value=FIXTURE_SUBMISSIONS), \
         patch("agents.retrieval_agent.download_document", return_value="<html>doc</html>"), \
         patch("agents.retrieval_agent.get_filing_index_html", return_value=FIXTURE_INDEX_HTML), \
         patch("agents.retrieval_agent.get_transcript", return_value=FIXTURE_TRANSCRIPT), \
         patch("agents.retrieval_agent.get_earnings", return_value=FIXTURE_EARNINGS), \
         patch("agents.retrieval_agent.get_earnings_call_transcript") as mock_av, \
         patch("agents.retrieval_agent.search_earnings_transcript") as mock_exa:
        run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_av.assert_not_called()
    mock_exa.assert_not_called()


def test_run_saves_error_when_every_source_misses(tmp_path, monkeypatch):
    _env(monkeypatch, "exa-key")
    p = _failing_sources_patches()
    with p[0], p[1], p[2], p[3], p[4], p[5], \
         patch("agents.retrieval_agent.get_earnings_call_transcript", return_value={}), \
         patch("agents.retrieval_agent.search_earnings_transcript", return_value={}) as mock_exa:
        freshness_report = run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_exa.assert_called_once()
    saved = json.loads((tmp_path / "SNOW" / "SNOW_transcript_2026-09-02.json").read_text(encoding="utf-8"))
    assert "error" in saved
    assert "SNOW_transcript_2026-09-02.json" not in {e["document"] for e in freshness_report}


def test_run_falls_through_when_api_ninjas_has_a_network_error(tmp_path, monkeypatch):
    _env(monkeypatch, "")
    av = {"transcript": [{"content": "hi"}]}
    with patch("agents.retrieval_agent.get_cik_for_ticker", return_value=1640147), \
         patch("agents.retrieval_agent.get_submissions", return_value=FIXTURE_SUBMISSIONS), \
         patch("agents.retrieval_agent.download_document", return_value="<html>doc</html>"), \
         patch("agents.retrieval_agent.get_filing_index_html", return_value=FIXTURE_INDEX_HTML), \
         patch("agents.retrieval_agent.get_transcript",
               side_effect=requests.exceptions.ConnectionError("connection reset")), \
         patch("agents.retrieval_agent.get_earnings", return_value=FIXTURE_EARNINGS) as mock_earnings, \
         patch("agents.retrieval_agent.get_earnings_call_transcript", return_value=av):
        run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    mock_earnings.assert_called_once()
    saved = json.loads((tmp_path / "SNOW" / "SNOW_transcript_2026-09-02.json").read_text(encoding="utf-8"))
    assert saved == av


def test_run_tries_exa_when_alpha_vantage_times_out(tmp_path, monkeypatch):
    _env(monkeypatch, "exa-key")
    exa_result = {"source": "exa", "date": "2026-09-09", "transcript": "Operator: ..."}
    p = _failing_sources_patches()
    with p[0], p[1], p[2], p[3], p[4], p[5], \
         patch("agents.retrieval_agent.get_earnings_call_transcript",
               side_effect=requests.exceptions.Timeout("slow")), \
         patch("agents.retrieval_agent.search_earnings_transcript", return_value=exa_result):
        run("SNOW", base_dir=str(tmp_path), max_age_days=95)

    saved = json.loads((tmp_path / "SNOW" / "SNOW_transcript_2026-09-02.json").read_text(encoding="utf-8"))
    assert saved == exa_result
