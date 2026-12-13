# Exa Transcript Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** M1 saves the transcript of the call held on the latest earnings date, falling back to an Exa search of trusted transcript sites when API Ninjas and Alpha Vantage have nothing.

**Architecture:** A new `agents/exa_search.py` (plain `requests`, like the other API modules) searches an allowlist of transcript sites inside a 14-day window after the earnings date and validates results deterministically. `retrieval_agent.run()` derives one earnings date from the latest Item 2.02 8-K and keys all three transcript sources, the file name, and the freshness row to it. The extraction reader only picks up the new date-named files.

**Tech Stack:** Python 3, `requests`, `python-dotenv`, `pytest` with `unittest.mock.patch`.

**Spec:** `docs/superpowers/specs/2026-12-11-exa-transcript-fallback-design.md`

## Global Constraints

- No new runtime dependency (no `exa-py`); call Exa with `requests`.
- `EXA_API_KEY` is optional; when unset, behavior is identical to today apart from the earnings-date keying.
- Allowlist, in priority order: `fool.com`, `capedge.com`, `gurufocus.com`. Seeking Alpha excluded.
- Exa window: `startPublishedDate` = earnings date, `endPublishedDate` = earnings date + 14 days.
- Earnings date = latest Item 2.02 8-K `reportDate`, else its `filingDate`.
- Transcript file name: `{TICKER}_transcript_{YYYY-MM-DD}.json` using the earnings date.
- Never save a transcript that fails validation; a miss is saved as an error/empty result, never guessed.
- Run tests with `python -m pytest`.

## Review Focus

1. **Exa HTTP failure (bad key 401, quota 429, timeout)** — must not crash `run()`; treated as a miss. Test in Task 1 (`test_search_returns_empty_on_http_error`).
2. **Exa result with no `publishedDate`** (CapEdge/GuruFocus pages often lack one) — rejected, since it can't be tied to the earnings date. Test in Task 1.
3. **A different company's transcript that mentions our ticker in the body** — rejected because the title must contain the ticker. Test in Task 1.
4. **Stale old-style file `SNOW_transcript_2026Q3.json` still on disk** — the extraction reader must not pick it over the new date-named file. Test in Task 2.
5. **8-K with blank `reportDate`** — falls back to `filingDate` rather than crashing or skipping. Test in Task 2.

Known consequence, not a bug: GuruFocus titles omit the ticker ("Q3 2027 Snowflake Inc Earnings Call Transcript") and pages had no publish date in recon, so in practice GuruFocus will rarely pass validation. It stays on the allowlist per the spec.

---

### Task 1: Exa transcript search module

**Files:**
- Create: `agents/exa_search.py`
- Test: `tests/test_exa_search.py`

**Interfaces:**
- Produces:
  - `TRANSCRIPT_DOMAINS: list[str] = ["fool.com", "capedge.com", "gurufocus.com"]`
  - `SEARCH_URL = "https://api.exa.ai/search"`
  - `MIN_TRANSCRIPT_CHARS = 15000` (a full call runs ~40–60k chars; the SNOW Q3 FY2027 Motley Fool text in recon was well above this)
  - `WINDOW_DAYS = 14`
  - `search_earnings_transcript(ticker: str, company_name: str, api_key: str, earnings_date: date) -> dict` — returns `{"source": "exa", "url", "title", "publishedDate", "date", "earnings_date", "transcript"}` (`date` = `publishedDate[:10]`, `earnings_date` = ISO string) for the first valid result **in allowlist priority order** (stable on Exa's ranking within a domain), else `{}`.

- [ ] **Step 1: Write the failing tests** in `tests/test_exa_search.py`, patching `agents.exa_search.requests.post`. Shared helper `_result(**overrides)` builds a valid result: `title="Snowflake (SNOW) Q3 2027 Earnings Call Transcript"`, `url="https://www.fool.com/earnings/call-transcripts/2026/12/03/snowflake-snow-q3-2027-earnings-call-transcript/"`, `publishedDate="2026-12-03T15:08:50.000Z"`, `text="Operator: Good day.\n" + "x" * 20000`. Earnings date in all tests: `date(2026, 12, 2)`.
  - `test_search_posts_allowlist_window_and_key`: asserts `post` called once with URL `SEARCH_URL`, `headers["x-api-key"] == "k"`, and JSON body containing `includeDomains == TRANSCRIPT_DOMAINS`, `startPublishedDate == "2026-12-02T00:00:00.000Z"`, `endPublishedDate == "2026-12-16T23:59:59.999Z"`, `contents == {"text": True}`, `"SNOW" in query` and `"Snowflake Inc." in query`, `timeout` passed.
  - `test_search_returns_first_valid_result`: response `{"results": [_result()]}` → returns dict with `source == "exa"`, `date == "2026-12-03"`, `earnings_date == "2026-12-02"`, `url`/`title`/`publishedDate` copied, `transcript` == the text.
  - `test_search_rejects_title_without_ticker`: `_result(title="Datadog Q3 2026 Earnings Call Transcript")` → `{}`.
  - `test_search_rejects_text_without_operator`: `_result(text="y" * 20000)` → `{}`.
  - `test_search_rejects_short_text`: `_result(text="Operator: hi")` → `{}`.
  - `test_search_rejects_missing_published_date`: `_result(publishedDate=None)` → `{}`.
  - `test_search_rejects_published_outside_window`: `_result(publishedDate="2026-09-03T00:00:00.000Z")` and `"2026-12-20T00:00:00.000Z"` → `{}` each (defense in depth; don't trust the API filter alone).
  - `test_search_prefers_allowlist_order`: results `[capedge-url valid, fool-url valid]` → returns the fool.com one.
  - `test_search_returns_empty_on_http_error`: `post` raises `requests.exceptions.HTTPError`, and separately `requests.exceptions.Timeout` → `{}`.
  - `test_search_skips_invalid_then_accepts_next`: `[invalid (no Operator), valid]` → returns the valid one.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_exa_search.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agents.exa_search'`

- [ ] **Step 3: Implement `agents/exa_search.py`**

Request body: `{"query": f"{company_name} ({ticker.upper()}) earnings call transcript", "numResults": 5, "includeDomains": TRANSCRIPT_DOMAINS, "startPublishedDate": ..., "endPublishedDate": ..., "contents": {"text": True}}`, header `x-api-key`, `timeout=30`, `raise_for_status()`. Catch `requests.exceptions.RequestException` → `{}`. Validation in a private `_is_valid(result, ticker, earnings_date) -> bool`: ticker (uppercased) in title; `"Operator"` in text; `len(text) >= MIN_TRANSCRIPT_CHARS`; `publishedDate` present and `earnings_date <= date.fromisoformat(publishedDate[:10]) <= earnings_date + WINDOW_DAYS`. Domain ranking: index of the first `TRANSCRIPT_DOMAINS` entry contained in the URL's host; sort valid results by that index (stable).

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_exa_search.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add agents/exa_search.py tests/test_exa_search.py
git commit -m "feat: add Exa transcript search over trusted transcript sites"
```

---

### Task 2: Key the transcript step to the earnings date and wire in Exa

**Files:**
- Modify: `agents/config.py` (add optional `exa_api_key`)
- Modify: `.env.example` (add `EXA_API_KEY=` with a comment: optional, enables the Exa transcript fallback, https://dashboard.exa.ai)
- Modify: `agents/retrieval_agent.py:46-110` (`run()` transcript block)
- Modify: `agents/extraction_agent.py:45-50` (`read_current_transcript_text`)
- Test: `tests/test_config.py`, `tests/test_retrieval_agent.py`, `tests/test_extraction_agent.py`

**Interfaces:**
- Consumes: `search_earnings_transcript(ticker, company_name, api_key, earnings_date) -> dict` from Task 1.
- Produces:
  - `Config.exa_api_key: str` (default `""`; not in the missing-vars check).
  - `derive_earnings_date(eightk: dict) -> date` in `retrieval_agent.py` — `reportDate` if non-empty, else `filingDate`.
  - `PERIOD_END_OFFSET_DAYS = 30` in `retrieval_agent.py`; the fiscal period date used for API Ninjas and Alpha Vantage is `earnings_date - timedelta(days=30)`.
  - Company name for Exa: `submissions.get("name") or ticker.upper()`.

- [ ] **Step 1: Write/update the failing tests**
  - `tests/test_config.py::test_load_config_reads_optional_exa_key`: `.env` with the three vars plus `EXA_API_KEY=exa123` → `config.exa_api_key == "exa123"`. Extend `test_load_config_reads_all_three_vars` to `delenv("EXA_API_KEY")` and assert `config.exa_api_key == ""`.
    - Note: superseded by `setenv("EXA_API_KEY", "")` in commit 3a3d919 (delenv lets load_dotenv refill the key from the real `.env`).
  - `tests/test_retrieval_agent.py`:
    - `test_derive_earnings_date_uses_report_date`: `{"reportDate": "2026-12-02", "filingDate": "2026-12-03"}` → `date(2026, 12, 2)`.
    - `test_derive_earnings_date_falls_back_to_filing_date`: `{"reportDate": "", "filingDate": "2026-12-03"}` → `date(2026, 12, 3)`.
    - `test_fiscal_quarter_from_earnings_date_matches_snow_calls`: for `(date(2026,2,25),"2026Q4"), (date(2026,5,27),"2027Q1"), (date(2026,9,2),"2027Q2"), (date(2026,12,2),"2027Q3")`, `derive_fiscal_quarter_guess(d - timedelta(days=30)) == label`.
    - Update existing `run()` tests: every `"SNOW_transcript_2026Q3.json"` becomes `"SNOW_transcript_2026-09-02.json"`; keep `year=2026, quarter=3` and `"2027Q2"` assertions (they still hold via the earnings date); add `monkeypatch.delenv("EXA_API_KEY", raising=False)` to each.
    - `test_run_reports_transcript_freshness_by_earnings_date`: in the happy-path test, `FIXTURE_TRANSCRIPT` without a `"date"` key still yields a freshness row for `SNOW_transcript_2026-09-02.json`.
    - `test_run_uses_exa_when_other_sources_fail`: `EXA_API_KEY=exa-key`; API Ninjas raises `HTTPError`, AV returns `{}`, patched `agents.retrieval_agent.search_earnings_transcript` returns `{"source": "exa", "date": "2026-09-09", "transcript": "Operator: ..."}` → asserted called once with `("SNOW", "Snowflake Inc.", "exa-key", date(2026, 9, 2))` (add `"name": "Snowflake Inc."` to `FIXTURE_SUBMISSIONS`); saved file equals the Exa dict.
    - `test_run_skips_exa_without_key`: no `EXA_API_KEY`, other sources fail → `search_earnings_transcript` not called; saved file has `"error"`; no freshness row for the transcript.
    - `test_run_skips_exa_when_alpha_vantage_succeeds`: AV returns a transcript → Exa not called.
    - `test_run_without_earnings_8k_saves_unavailable_transcript`: submissions with only the 10-Q → none of the three transcript functions called; `SNOW_transcript_unavailable.json` contains `{"error": "no earnings 8-K found"}`; run still completes and saves earnings JSON.
  - `tests/test_extraction_agent.py`:
    - Rename fixtures in the two existing tests from `SNOW_transcript_2026Q3.json` to `SNOW_transcript_2026-09-02.json`.
    - `test_read_current_transcript_text_ignores_old_style_names`: write `SNOW_transcript_2026Q3.json` `{"transcript": "old"}` and `SNOW_transcript_2026-12-02.json` `{"transcript": "new"}` → returns `"new"`.
    - `test_read_current_transcript_text_picks_latest_date`: `2026-09-02` "a" and `2026-12-02` "b" → `"b"`.
    - `test_read_current_transcript_text_ignores_unavailable_file`: only `SNOW_transcript_unavailable.json` → `None`.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_config.py tests/test_retrieval_agent.py tests/test_extraction_agent.py -v`
Expected: new/updated tests FAIL (`AttributeError: exa_api_key`, `ImportError: derive_earnings_date`, missing `SNOW_transcript_2026-09-02.json`, reader returning `"old"`).

- [ ] **Step 3: Implement**
  - `config.py`: read `EXA_API_KEY` (stripped, default `""`) into `Config.exa_api_key` (give the dataclass field a default of `""`).
  - `retrieval_agent.py`: add `derive_earnings_date`; replace the transcript block so that, when the 8-K exists, `earnings_date` drives `derive_year_quarter(period_date)` for API Ninjas, `derive_fiscal_quarter_guess(period_date)` for AV, and `search_earnings_transcript(...)` for Exa (only if API Ninjas raised, AV returned no `"transcript"`, and `config.exa_api_key` is set); file name `{TICKER}_transcript_{earnings_date.isoformat()}.json`; freshness row added with `check_freshness(earnings_date, ...)` whenever the saved dict has no `"error"` key and a truthy `"transcript"`. Without an 8-K, write `{TICKER}_transcript_unavailable.json` with the error and add no freshness row. Note: the 8-K lookup currently happens before the transcript block; reuse the `eightk` already found.
  - `extraction_agent.py`: glob `{TICKER}_transcript_*.json`, keep only names matching `rf"{TICKER}_transcript_\d{{4}}-\d{{2}}-\d{{2}}\.json"`, take the last after sorting.

- [ ] **Step 4: Run the full suite**

Run: `python -m pytest -q`
Expected: all PASS, no failures elsewhere.

- [ ] **Step 5: Commit**

```bash
git add agents/config.py .env.example agents/retrieval_agent.py agents/extraction_agent.py tests/test_config.py tests/test_retrieval_agent.py tests/test_extraction_agent.py
git commit -m "feat: key transcript retrieval to the latest earnings date, add Exa fallback"
```

---

### Task 3: Live check and docs

**Files:**
- Modify: `CLAUDE.md` (Known gaps → transcript entry; Environment `.env` block)

**Interfaces:**
- Consumes: everything above. Needs the user's own `EXA_API_KEY` in `.env`. If it isn't set, stop and ask the user to add it; do not create an Exa account.

- [ ] **Step 1: Live Exa call for SNOW's latest call**

Run: `python -c "from datetime import date; from agents.config import load_config; from agents.exa_search import search_earnings_transcript as s; r=s('SNOW','Snowflake Inc.',load_config().exa_api_key,date(2026,12,2)); print(r.get('url'), r.get('date'), len(r.get('transcript') or ''))"`
Expected: a `fool.com` URL for the Q3 2027 call, date `2026-12-03`, length above 15000. If the text length is far from the threshold either way, adjust `MIN_TRANSCRIPT_CHARS` and its test, and note why.

- [ ] **Step 2: Full M1 run**

Run: `python -m agents.retrieval_agent --ticker SNOW`
Expected: freshness report lists `SNOW_8K_EX99.1_2026-12-0*.htm` and `SNOW_transcript_2026-12-02.json` as fresh; the transcript JSON has `"source": "exa"`.

- [ ] **Step 3: Update CLAUDE.md**

In the transcript Known-gaps entry, replace the "partially mitigated" framing: Exa is now a third fallback over an allowlist (Motley Fool, CapEdge, GuruFocus), validated by ticker-in-title, "Operator" line, minimum length, and a 14-day publish window after the earnings date; transcripts are keyed to the latest 8-K Item 2.02 event date, not the 10-Q. Record the live result from Steps 1–2. Add `EXA_API_KEY=` (optional) to the Environment block, noting it is billed by Exa separately. Note the remaining follow-up: `prompts/writing.md` still says the transcript is unavailable.

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md docs/superpowers/specs/2026-12-11-exa-transcript-fallback-design.md docs/superpowers/plans/2026-12-11-exa-transcript-fallback.md
git commit -m "docs: document the Exa transcript fallback and earnings-date keying"
```
