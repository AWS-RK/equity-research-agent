# Exa transcript fallback (M1) — short design

## Intent

M1 almost never gets the current quarter's earnings call transcript. API
Ninjas' transcript endpoint is premium-only, and Alpha Vantage's transcripts
lag one to two quarters. Without the call, the note can't cite management's
verbal guidance and color. Add Exa search as a third fallback inside
`retrieval_agent.run()`, so M1 stays a standalone, scriptable step.

**The transcript must be for the call on the latest earnings date** (user
decision, 2026-12-11). Today `run()` picks the quarter from the latest 10-Q,
which files days after results. Right after earnings, that points at the
previous quarter. The whole transcript step now keys off the earnings date
instead.

## Goals / non-goals / anti-goals

- **Goal:** save the transcript of the call held on the latest earnings date,
  with its source URL, title and publish date, so the analysis step can cite
  "speaker + quote" and footnote the URL.
- **Goal:** all three transcript sources (API Ninjas, Alpha Vantage, Exa) ask for
  the same quarter, the one tied to that earnings date.
- **Non-goal:** revenue consensus or CFLT multiples via Exa (later, separately).
- **Non-goal:** splitting the text into speaker turns. Claude reads the raw text
  in session, same as the press releases.
- **Anti-goal:** saving a transcript from a different call (an earlier quarter,
  a different company), or from a site that copies other publishers' content.
  No transcript is better than a wrong one: save the miss, same as today.

## Approaches considered

- **A. Fixed allowlist of trusted transcript sites (chosen by the user).**
  Stricter source quality fits the project's citation-credibility rule.
  Trade-off: tickers these sites don't cover get no transcript.
- **B. Open web search + code-based validation.** Covers more tickers, but the
  source is less certain and copying sites showed up in recon.
- **C. `exa-py` SDK vs plain `requests`.** Plain `requests` was chosen (Claude's
  call) to match every other API module in `agents/` and avoid a new dependency.

## Design

### The earnings date

- **Earnings date** = the latest 8-K Item 2.02's `reportDate` (the event date
  SEC records, i.e. the day results were released and the call was held).
  Falls back to its `filingDate` if `reportDate` is blank.
- If no Item 2.02 8-K is found, the transcript step is skipped and records
  `{"error": "no earnings 8-K found"}`. It no longer falls back to the 10-Q.
- **File name:** `{TICKER}_transcript_{earnings_date}.json` (e.g.
  `SNOW_transcript_2026-12-02.json`). This matches the date-named 8-K
  files, and the file name now always says which call it is.

### Each source, keyed to the earnings date

- **API Ninjas:** `year`/`quarter` derived from the earnings date minus 30
  days (the fiscal period it reports on ended about a month before the call).
  It's still premium-gated. This only keeps it consistent.
- **Alpha Vantage:** `derive_fiscal_quarter_guess(earnings_date - 30 days)`.
  Checked against SNOW's last four calls (Feb 25, May 27, Sep 2, Dec 2 → 2026Q4,
  2027Q1, 2027Q2, 2027Q3). All four match. The January-FYE caveat is unchanged.
- **Exa (new), `agents/exa_search.py`:**
  `search_earnings_transcript(ticker, company_name, api_key, earnings_date) -> dict`.
  POSTs to Exa's `/search` with `includeDomains` = the allowlist,
  `startPublishedDate` = `earnings_date`, `endPublishedDate` = `earnings_date + 14
  days`, `contents.text` on, and a query like "{company} ({ticker}) earnings
  call transcript". Returns the first result passing validation, as
  `{"source": "exa", "url", "title", "publishedDate", "date": "YYYY-MM-DD",
  "earnings_date", "transcript": <text>}`, or `{}`.
  - The 14-day window: Motley Fool's Q2 FY2027 transcript was posted 7 days
    after the call. The window can't reach the next quarter's call (about 90
    days later).
  - **Allowlist** (module constant, priority order): `fool.com`, `capedge.com`,
    `gurufocus.com`. Recon on 2026-12-11 found full SNOW Q3 FY2027 transcripts
    on all three. Seeking Alpha is excluded because it's paywalled.
  - **Validation (deterministic):** title contains the ticker; text has an
    "Operator" line; text long enough to be a full call; publish date inside
    the window. Results with no publish date are rejected, because they
    can't be tied to the earnings date.
- **Order in `run()`:** API Ninjas → Alpha Vantage → Exa, first success wins.
  Exa is tried only if the other two fail and `EXA_API_KEY` is set.
- **Freshness:** the existing check uses the earnings date for the
  transcript row (it's the date of the call), regardless of which source supplied it.

### Downstream

- `extraction_agent.read_current_transcript_text()` takes the newest file by
  name. Old `…_transcript_2026Q3.json` names would sort after the new
  date names (`Q` > `-`). The reader will only match the new date pattern
  `{TICKER}_transcript_YYYY-MM-DD.json`. The stale SNOW file on disk is
  left alone; it's just ignored.

### Config, tests, docs

- `EXA_API_KEY` is **optional**. If it's missing, Exa is skipped and runs
  behave as before. Added to `.env.example`.
- Tests (mocked HTTP, matching the existing style): earnings-date choice
  (`reportDate`, fallback to `filingDate`, no 8-K → skip); the API Ninjas /
  Alpha Vantage quarter derived from the earnings date; Exa request shape and
  window; each validation reject; happy path; no-key skip; file naming;
  the extraction reader ignoring old-style names. Existing retrieval tests
  that expect `SNOW_transcript_2026Q3.json` get updated.
- Update CLAUDE.md (Known gaps transcript entry, Environment).

## Left to the builder

- The exact text-length threshold (set from the real SNOW transcript).
- Number of Exa results requested (small, e.g. 5).

## Not in this change

- `prompts/writing.md` still tells the note writer the transcript is
  unavailable. Once a transcript is actually being saved, that line needs to
  become conditional. That's a separate edit to the writing step.
