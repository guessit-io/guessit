#!/usr/bin/env python
"""Shared helpers for the cross-parser tests (``test_cross_parser.py``).

The vendored datasets under ``guessit/test/cross_parser/*.json`` hold
(release_name -> expected guessit fields) pairs derived from other release-name
parsers (see ``scripts/import_cross_parser_tests.py``). Both the importer (when
it computes the ``baseline.json`` manifest of current disagreements) and the test
itself compare guessit's output against those expectations — they MUST use the
exact same comparison, otherwise a field could be baselined yet read as a
regression. That single comparison lives here.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

DATA_DIR = Path(__file__).resolve().parent / "cross_parser"
BASELINE_PATH = DATA_DIR / "baseline.json"

Baseline = dict[str, dict[str, dict[str, Any]]]

CRASH = "<exception>"

log = logging.getLogger(__name__)

# ``\W`` is Unicode-aware for ``str``, so accented, Cyrillic, CJK… letters are
# kept (only punctuation/spacing is collapsed) — an ASCII-only class would erase
# whole non-Latin titles to "" and make every such comparison vacuously equal.
_TITLE_NON_WORD = re.compile(r"\W+")
_WS = re.compile(r"\s+")


def normalize_title(value: Any) -> str:
    """Case/punctuation-insensitive title key, so ``Mr. Robot`` == ``Mr Robot``."""
    text = _TITLE_NON_WORD.sub(" ", str(value).casefold())
    return _WS.sub(" ", text).strip()


def comparable(field: str, value: Any) -> Any:
    """Reduce a field's value to what the comparison looks at, as plain JSON data.

    Two values that compare equal have the same comparable form:

    >>> comparable("title", "Mr. Robot")
    'mr robot'
    >>> comparable("episode", [2, 1]), comparable("episode", [3])
    ([1, 2], 3)
    """
    if value is None:
        return None
    if field == "title":
        return normalize_title(value)
    if field in ("season", "episode"):
        numbers = sorted(set(value)) if isinstance(value, list) else [value]
        return numbers if len(numbers) > 1 else numbers[0]
    if isinstance(value, list):
        return [str(item) for item in value]
    return value if isinstance(value, int) else str(value)


def compared_value(result: dict[str, Any], field: str) -> Any:
    """The comparable form of what guessit returns for ``field``, ``None`` for nothing."""
    got = result.get(field)
    if field == "year" and got is None:
        # guessit folds a full air date into `date` (no separate `year`); other
        # parsers only keep the year, so accept the date's year as a match.
        got = getattr(result.get("date"), "year", None)
    return comparable(field, got)


def divergences(guess: Callable[[str], dict[str, Any]], name: str, expected: dict[str, Any]) -> dict[str, Any]:
    """Map each field of ``expected`` that guessit does not satisfy to the value it returns.

    A crash is reported as the single field ``<exception>``, and its traceback is logged.
    """
    try:
        result = guess(name)
    except Exception as exc:
        log.exception("guessit crashed on %s", name)
        cause = exc.__cause__ or exc  # GuessitException's own message holds a traceback, which is not stable
        return {CRASH: f"{type(cause).__name__}: {cause}"}
    values = {field: compared_value(result, field) for field in expected}
    return {field: got for field, got in values.items() if got is None or got != comparable(field, expected[field])}


def iter_cases() -> list[tuple[str, str, dict[str, Any]]]:
    """Yield ``(source, release_name, expected)`` for every vendored entry."""
    out: list[tuple[str, str, dict[str, Any]]] = []
    for path in sorted(DATA_DIR.glob("*.json")):
        if path.name == "baseline.json":
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        source = doc.get("_source", path.stem)
        for entry in doc["entries"]:
            out.append((source, entry["release_name"], entry["expected"]))
    return out


def load_baseline() -> Baseline:
    """Load the ``{parser: {release_name: {field: accepted value}}}`` manifest."""
    if not BASELINE_PATH.exists():
        return {}
    baseline: Baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    return baseline


def write_baseline(baseline: Baseline) -> None:
    """Write the manifest sorted, one field a line, so that its diff reads as a list of changes."""
    BASELINE_PATH.write_text(_render(baseline) + "\n", encoding="utf-8")


def _render(node: Any, indent: str = "") -> str:
    if not isinstance(node, dict) or not node:
        return json.dumps(node, ensure_ascii=False)
    inner = indent + "  "
    lines = (f"{inner}{json.dumps(key, ensure_ascii=False)}: {_render(node[key], inner)}" for key in sorted(node))
    return "{\n" + ",\n".join(lines) + f"\n{indent}}}"


def baseline_drift(
    guess: Callable[[str], dict[str, Any]],
    cases: list[tuple[str, dict[str, Any]]],
    accepted: dict[str, dict[str, Any]],
) -> list[str]:
    """Describe every difference between one parser's divergences and its ``accepted`` ones."""
    drift: list[str] = []
    for name, expected in cases:
        actual = divergences(guess, name, expected)
        known = accepted.get(name, {})
        for field, got in actual.items():
            if field not in known:
                wanted = f"expected {expected[field]!r}, " if field in expected else ""
                drift.append(f"  {name}\n    {field}: new divergence, {wanted}got {got!r}")
            elif got != known[field]:
                drift.append(f"  {name}\n    {field}: the baseline accepts {known[field]!r}, got {got!r}")
        if CRASH not in actual:
            drift.extend(
                f"  {name}\n    {field}: stale entry, no longer diverges" for field in known if field not in actual
            )
    names = {name for name, _ in cases}
    drift.extend(f"  {name}\n    stale entry, not in the dataset" for name in accepted if name not in names)
    return drift
