import math
import re
import unicodedata

_SCALES = (1, 1e-3, 1e-6, 1e3, 1e6)
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_FIGURE_RE = re.compile(
    r"(?:\(?\$\(?\d[\d,]*(?:\.\d+)?\)?(?:\s?(?:million|billion))?)"
    r"|(?:\d[\d,]*(?:\.\d+)?%)"
    r"|(?:\d[\d,]*(?:\.\d+)?x\b)"
)
_CITE_RE = re.compile(r"\[(\d+)(?:-(\d+))?\]")
# Split after sentence-ending punctuation or after a citation marker, when the
# next sentence starts. Never split right before a "[": in "... 37%. [1] Next"
# the marker closes the previous sentence, so the split comes after it.
_SENTENCE_SPLIT_RE = re.compile(r"(?:(?<=[.!?])|(?<=\]))\s+(?=[A-Z\(\$])")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    for old, new in (("‘", "'"), ("’", "'"), ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-")):
        text = text.replace(old, new)
    return " ".join(text.split())


def _match_key(text: str) -> str:
    # Line wrapping can split a hyphenated word, so spacing around hyphens is
    # ignored on both sides of the comparison.
    return re.sub(r"\s*-\s*", "-", normalize(text))


def quote_in_source(quote: str, source: str) -> bool:
    return _match_key(quote) in _match_key(source)


def _numbers(text: str) -> list[float]:
    return [float(m.rstrip(",").replace(",", "")) for m in _NUMBER_RE.findall(text)]


def value_in_text(value: float, text: str) -> bool:
    # Sign is ignored (a loss may print as "(0.55)"), and unit scaling is
    # tried in both directions so a $M figure matches a table in thousands.
    target = abs(value)
    for number in _numbers(text):
        for scale in _SCALES:
            if math.isclose(number * scale, target, rel_tol=2e-4, abs_tol=1e-9):
                return True
    return False


def check_figures(extracted: dict, sources: dict[str, str]) -> list[dict]:
    results = []
    for figure in extracted.get("figures", []):
        source = sources.get(figure.get("doc"), "")
        quote = figure.get("quote", "")
        quote_found = bool(quote) and quote_in_source(quote, source)
        value_ok = isinstance(figure.get("value"), (int, float)) and value_in_text(figure["value"], quote)
        results.append({
            "id": figure.get("id"),
            "doc": figure.get("doc"),
            "value": figure.get("value"),
            "quote_found": quote_found,
            "value_in_quote": value_ok,
            "ok": quote_found and value_ok,
        })
    return results


def match_rate(results: list[dict]) -> tuple[int, int, float]:
    total = len(results)
    ok = sum(1 for r in results if r["ok"])
    return ok, total, (ok / total if total else 0.0)


def compare_arms(a: dict, b: dict) -> dict:
    index_a = {(f["id"], f["doc"]): f for f in a.get("figures", [])}
    index_b = {(f["id"], f["doc"]): f for f in b.get("figures", [])}
    shared = [key for key in index_a if key in index_b]
    disagree = []
    agree = 0
    for key in shared:
        va, vb = index_a[key].get("value"), index_b[key].get("value")
        same = (
            isinstance(va, (int, float)) and isinstance(vb, (int, float))
            and math.isclose(va, vb, rel_tol=1e-3, abs_tol=1e-9)
        ) or va == vb
        if same:
            agree += 1
        else:
            disagree.append({"id": key[0], "doc": key[1], "a": va, "b": vb})
    return {
        "agree": agree,
        "disagree": disagree,
        "only_in_a": [key for key in index_a if key not in index_b],
        "only_in_b": [key for key in index_b if key not in index_a],
    }


def _cited_numbers(markers: list[tuple[str, str | None]]) -> list[int]:
    cited = []
    for start, end in markers:
        cited.extend(range(int(start), int(end or start) + 1))
    return cited


def check_note(note_text: str, sources: dict[int, str]) -> list[dict]:
    body = note_text.split("\n## Sources")[0]
    results = []
    for line in body.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        units = [line] if line.lstrip().startswith("|") else _SENTENCE_SPLIT_RE.split(line)
        for sentence in units:
            markers = _CITE_RE.findall(sentence)
            if not markers:
                continue
            cited = _cited_numbers(markers)
            cited_text = " ".join(sources.get(n, "") for n in cited)
            clean = _CITE_RE.sub("", sentence)
            for token in _FIGURE_RE.findall(clean):
                number = _numbers(token)
                if not number:
                    continue
                results.append({
                    "sentence": sentence.strip(),
                    "cites": cited,
                    "figure": token.strip(),
                    "matched": value_in_text(number[0], cited_text),
                })
    return results
