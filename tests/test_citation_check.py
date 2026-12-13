import pytest

from agents.citation_check import (
    normalize,
    quote_in_source,
    value_in_text,
    check_figures,
    match_rate,
    compare_arms,
    check_note,
)

SOURCE = (
    "Product revenue was $1,491.9 million, up 37% year-over-year.\n"
    "Product revenue 1,491,860 1,090,000 Non-GAAP operating margin 15% Net loss per share (0.55)\n"
    "Remaining performance obligations were $9.0 billion, up 30%."
)


def test_normalize_collapses_whitespace_and_smart_punctuation():
    assert normalize("Net  loss’s\n– total") == "Net loss's - total"


def test_quote_in_source_ignores_whitespace_around_hyphens_from_line_wrapping():
    assert quote_in_source("Non-GAAP operating margin 15%", "Non- GAAP operating margin 15%")
    assert quote_in_source("Non- GAAP operating margin 15%", "Non-GAAP operating margin 15%")


def test_quote_in_source_ignores_wrapping_whitespace():
    assert quote_in_source("up 37% year-over-year. Product revenue", SOURCE)
    assert not quote_in_source("up 38% year-over-year", SOURCE)


def test_value_in_text_matches_millions_directly():
    assert value_in_text(1491.9, "was $1,491.9 million")


def test_value_in_text_matches_thousands_table_scaled_to_millions():
    assert value_in_text(1491.86, "Product revenue 1,491,860 1,090,000")


def test_value_in_text_matches_billions_scaled_to_millions():
    assert value_in_text(9000, "were $9.0 billion")


def test_value_in_text_matches_parenthesized_negative_by_magnitude():
    assert value_in_text(-0.55, "Net loss per share (0.55)")


def test_value_in_text_rejects_less_precise_number():
    assert not value_in_text(15.3, "operating margin 15%")


def _figure(fid, value, quote, doc="current"):
    return {"id": fid, "label": fid, "basis": "GAAP", "doc": doc, "value": value, "unit": "USD_millions", "quote": quote}


def test_check_figures_flags_fabricated_quote_and_value_not_in_quote():
    extracted = {"figures": [
        _figure("ok", 1491.9, "Product revenue was $1,491.9 million, up 37% year-over-year."),
        _figure("bad_quote", 1491.9, "Product revenue was $1,491.9 million, up 99% year-over-year."),
        _figure("bad_value", 1500.0, "Product revenue was $1,491.9 million, up 37% year-over-year."),
    ]}

    results = {r["id"]: r for r in check_figures(extracted, {"current": SOURCE})}

    assert results["ok"]["ok"] is True
    assert results["bad_quote"]["quote_found"] is False and results["bad_quote"]["ok"] is False
    assert results["bad_value"]["quote_found"] is True
    assert results["bad_value"]["value_in_quote"] is False and results["bad_value"]["ok"] is False


def test_match_rate_counts_ok_over_total():
    assert match_rate([{"ok": True}, {"ok": True}, {"ok": False}, {"ok": True}]) == (3, 4, 0.75)
    assert match_rate([]) == (0, 0, 0.0)


def test_compare_arms_finds_disagreements_and_unshared_ids():
    a = {"figures": [_figure("rev", 100.0, "q"), _figure("gm", 70.0, "q"), _figure("only_a", 1.0, "q")]}
    b = {"figures": [_figure("rev", 100.0, "q"), _figure("gm", 71.0, "q"), _figure("only_b", 2.0, "q")]}

    diff = compare_arms(a, b)

    assert [d["id"] for d in diff["disagree"]] == ["gm"]
    assert diff["agree"] == 1
    assert diff["only_in_a"] == [("only_a", "current")]
    assert diff["only_in_b"] == [("only_b", "current")]


def test_check_note_matches_cited_figures_and_reports_unmatched():
    note = (
        "## Executive Summary\n\n"
        "Product revenue grew 37% to $1,491.9 million [1]. "
        "The beat was 5.1% versus guidance [1].\n\n"
        "## Sources\n\n[1] Press release.\n"
    )

    results = check_note(note, {1: SOURCE})
    by_figure = {r["figure"]: r["matched"] for r in results}

    assert by_figure["37%"] is True
    assert by_figure["$1,491.9 million"] is True
    assert by_figure["5.1%"] is False


def test_check_note_ignores_sentences_without_citations_and_non_unit_numbers():
    note = "In Q2 FY27 revenue rose 12%.\n\nGrowth hit 37% [1] in fiscal 2027.\n\n## Sources\n"

    results = check_note(note, {1: SOURCE})

    assert [r["figure"] for r in results] == ["37%"]


def test_check_note_expands_citation_ranges():
    note = "RPO grew 30% [1-2].\n\n## Sources\n"

    results = check_note(note, {1: "unrelated", 2: SOURCE})

    assert results[0]["matched"] is True


def test_check_note_binds_markers_after_the_full_stop_to_the_preceding_sentence():
    # Notes put markers after the period ("... 37%. [1] Next ..."); each marker
    # belongs to the sentence before it, not the one after.
    note = (
        "Product revenue grew 37% to $1,491.9 million. [1] "
        "RPO grew 30%. [2] Margin was 5.1%. [1][2]\n\n## Sources\n"
    )

    results = check_note(note, {1: SOURCE, 2: "RPO grew 30% year-over-year"})
    by_figure = {r["figure"]: (r["cites"], r["matched"]) for r in results}

    assert by_figure["37%"] == ([1], True)
    assert by_figure["$1,491.9 million"] == ([1], True)
    assert by_figure["30%"] == ([2], True)
    assert by_figure["5.1%"] == ([1, 2], False)


def test_check_note_still_splits_sentences_without_markers_between_them():
    note = "Growth hit 37% [1]. Revenue was $1,491.9 million [1].\n\n## Sources\n"

    results = check_note(note, {1: SOURCE})

    assert [r["sentence"] for r in results] == [
        "Growth hit 37% [1].",
        "Revenue was $1,491.9 million [1].",
    ]
