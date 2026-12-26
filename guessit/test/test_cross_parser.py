#!/usr/bin/env python
"""Cross-parser tests (opt-in), one test per external parser.

Thousands of (release_name -> expected field) assertions derived from the test
fixtures of other, permissively-licensed release-name parsers. Each parser gets
its own test:

* ``ptt``     — dreulavelle/PTT (MIT)
* ``anitomy`` — erengy/anitomy (MPL-2.0, anime)
* ``thcolin`` — thcolin/scene-release-parser-php (MIT)
* ``ptn``     — divijbindlish/parse-torrent-name (MIT)
* ``go-ptn``  — razsteinmetz/go-ptn (MIT)

See ``scripts/import_cross_parser_tests.py`` for how the datasets are imported and
mapped into the guessit vocabulary, and ``guessit/test/cross_parser/NOTICE.md``
for attribution.

These tests are **excluded from the default run** (marked ``cross_parser``;
``pyproject.toml`` adds ``-m 'not cross_parser'``). Run them explicitly with::

    uv run pytest -m cross_parser

Independent parsers legitimately disagree (and guessit is sometimes the more
correct one), so these tests do **not** try to make guessit match every external
label. Every field guessit does not currently satisfy is recorded in
``cross_parser/baseline.json`` with the value guessit returns for it; a parser's
test fails when a new divergence appears, when a recorded value changes, and when
a recorded field no longer diverges. After an intentional behaviour change,
regenerate the baseline, which needs no network, and review its diff::

    uv run python scripts/import_cross_parser_tests.py --baseline-only
"""

from __future__ import annotations

import collections

import pytest

from .. import guessit
from ._cross_parser import baseline_drift, iter_cases, load_baseline

# Group the vendored entries by parser once, at import time.
_BY_PARSER: dict[str, list[tuple[str, dict[str, object]]]] = collections.defaultdict(list)
for _parser, _name, _expected in iter_cases():
    _BY_PARSER[_parser].append((_name, _expected))

_BASELINE = load_baseline()


@pytest.mark.cross_parser
@pytest.mark.parametrize("parser", sorted(_BY_PARSER.keys() | _BASELINE.keys()))
def test_cross_parser(parser: str) -> None:
    """Run guessit over every case of one parser; its divergences must be the recorded ones."""
    drift = baseline_drift(guessit, _BY_PARSER.get(parser, []), _BASELINE.get(parser, {}))

    assert not drift, (
        f"{len(drift)} difference(s) between guessit's divergences vs {parser} and cross_parser/baseline.json "
        f"(regenerate with `uv run python scripts/import_cross_parser_tests.py --baseline-only` if intentional):\n"
        + "\n".join(drift[:50])
    )
