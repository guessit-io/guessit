"""Tests of the cross-parser baseline itself: what it records, when it fails, how it is regenerated."""

from __future__ import annotations

import datetime
import difflib
import importlib.util
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from . import _cross_parser
from ._cross_parser import baseline_drift, divergences, load_baseline, write_baseline

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[2]

NAME = "Show.S01E02.mkv"


def _guess(**result: Any) -> Callable[[str], dict[str, Any]]:
    return lambda _name: result


def _crash(_name: str) -> dict[str, Any]:
    raise ValueError("boom")


@pytest.mark.parametrize(
    ("field", "expected", "got"),
    [
        ("title", "Mr Robot", "mr. robot"),
        ("year", 2011, 2011),
        ("season", 1, [1]),
        ("episode", [2, 1], [1, 2]),
        ("source", "Web", "Web"),
    ],
)
def test_equal_values_do_not_diverge(field: str, expected: Any, got: Any) -> None:
    assert divergences(_guess(**{field: got}), NAME, {field: expected}) == {}


def test_year_is_read_from_the_date() -> None:
    guess = _guess(date=datetime.date(2011, 5, 4))
    assert divergences(guess, NAME, {"year": 2011}) == {}
    assert divergences(guess, NAME, {"year": 2012}) == {"year": 2011}


@pytest.mark.parametrize(
    ("field", "expected", "got", "recorded"),
    [
        ("title", "Show", "The.Show", "the show"),
        ("title", "Show", None, None),
        ("episode", 1, [3, 2], [2, 3]),
        ("audio_codec", "AAC", ["AAC", "DTS"], ["AAC", "DTS"]),
    ],
)
def test_divergence_records_the_compared_value(field: str, expected: Any, got: Any, recorded: Any) -> None:
    assert divergences(_guess(**{field: got}), NAME, {field: expected}) == {field: recorded}


def test_recorded_divergence_is_accepted() -> None:
    assert baseline_drift(_guess(episode=3), [(NAME, {"episode": 2})], {NAME: {"episode": 3}}) == []


def test_changed_value_fails_and_shows_both() -> None:
    (message,) = baseline_drift(_guess(episode=4), [(NAME, {"episode": 2})], {NAME: {"episode": 3}})
    assert NAME in message
    assert "episode: the baseline accepts 3, got 4" in message


def test_matching_field_fails_as_stale() -> None:
    (message,) = baseline_drift(_guess(episode=2), [(NAME, {"episode": 2})], {NAME: {"episode": 3}})
    assert NAME in message
    assert "episode: stale entry" in message


def test_new_divergence_fails() -> None:
    (message,) = baseline_drift(_guess(episode=3), [(NAME, {"episode": 2})], {})
    assert "episode: new divergence, expected 2, got 3" in message


def test_new_crash_fails_alone() -> None:
    (message,) = baseline_drift(_crash, [(NAME, {"episode": 2})], {NAME: {"episode": 3}})
    assert "<exception>: new divergence, got 'ValueError: boom'" in message


def test_crash_logs_its_traceback(caplog: pytest.LogCaptureFixture) -> None:
    divergences(_crash, NAME, {"episode": 2})
    assert NAME in caplog.text
    assert "in _crash" in caplog.text


def test_entry_out_of_the_dataset_fails_as_stale() -> None:
    (message,) = baseline_drift(_guess(), [], {NAME: {"episode": 3}})
    assert "stale entry, not in the dataset" in message


def test_changed_values_are_one_line_each_in_the_diff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "baseline.json"
    monkeypatch.setattr(_cross_parser, "BASELINE_PATH", path)

    def written(baseline: _cross_parser.Baseline) -> list[str]:
        write_baseline(baseline)
        assert load_baseline() == baseline
        return path.read_text(encoding="utf-8").splitlines()

    before = written({"b": {NAME: {"title": "é", "episode": [1, 2]}}, "a": {NAME: {"year": None, "season": 1}}})
    after = written({"a": {NAME: {"season": 1, "year": 2011}}, "b": {NAME: {"episode": [1, 2, 3], "title": "é"}}})

    changed = [line for line in difflib.ndiff(before, after) if line[0] in "+-"]
    assert changed == [
        '-       "year": null',
        '+       "year": 2011',
        '-       "episode": [1, 2],',
        '+       "episode": [1, 2, 3],',
    ]


def test_baseline_is_regenerated_without_network(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "path", [*sys.path])
    script = ROOT / "scripts" / "import_cross_parser_tests.py"
    spec = importlib.util.spec_from_file_location("import_cross_parser_tests", script)
    assert spec is not None
    assert spec.loader is not None
    importer = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, importer)
    spec.loader.exec_module(importer)

    fetched: list[str] = []

    def record_fetch(url: str) -> bytes:
        fetched.append(url)
        return b"{}"

    monkeypatch.setattr(importer, "fetch", record_fetch)
    monkeypatch.setattr(importer, "DATA_DIR", tmp_path)
    monkeypatch.setattr(_cross_parser, "DATA_DIR", tmp_path)
    monkeypatch.setattr(_cross_parser, "BASELINE_PATH", tmp_path / "baseline.json")
    monkeypatch.setattr(sys, "argv", [str(script), "--baseline-only"])

    dataset = tmp_path / "ptt.json"
    entries = [{"release_name": NAME, "expected": {"title": "Show", "season": 1, "episode": 3}}]
    dataset.write_text(json.dumps({"_source": "ptt", "entries": entries}), encoding="utf-8")
    vendored = dataset.read_bytes()

    importer.main()

    assert fetched == []
    assert load_baseline() == {"ptt": {NAME: {"episode": 2}}}
    assert dataset.read_bytes() == vendored
    assert sorted(path.name for path in tmp_path.iterdir()) == ["baseline.json", "ptt.json"]
