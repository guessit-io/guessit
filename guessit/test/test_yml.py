#!/usr/bin/env python
from __future__ import annotations

import io
import logging
import os
from collections.abc import Hashable
from typing import TYPE_CHECKING, Any

import babelfish
import pytest
import yaml
from rebulk.remodule import re
from rebulk.utils import is_iterable

from .. import guessit
from ..options import load_config, parse_options
from ..rules.properties.country import GuessitCountryConverter
from ..rules.properties.language import GuessitConverter
from ..schema_generated import GUESSIT_SCHEMA
from ..yamlutils import OrderedDictYAMLLoader

if TYPE_CHECKING:
    from collections import OrderedDict
    from collections.abc import Callable
    from pathlib import Path

logger = logging.getLogger(__name__)

__location__ = os.path.realpath(os.path.join(os.getcwd(), os.path.dirname(__file__)))

_DEFAULTS = load_config({"no_user_config": True})["advanced_config"]
_LANGUAGES = GuessitConverter(_DEFAULTS["language"]["synonyms"])
_COUNTRIES = GuessitCountryConverter(_DEFAULTS["country"]["synonyms"])


class EntryResult:
    def __init__(self, string: str, negates: bool = False) -> None:
        self.string = string
        self.negates = negates
        self.valid: list[Any] = []
        self.missing: list[Any] = []
        self.different: list[Any] = []
        self.extra: list[Any] = []
        self.others: list[Any] = []

    @property
    def ok(self) -> Any:
        if self.negates:
            return self.missing or self.different
        return not self.missing and not self.different and not self.extra and not self.others

    @property
    def warning(self) -> Any:
        if self.negates:
            return False
        return not self.missing and not self.different and self.extra

    @property
    def error(self) -> Any:
        if self.negates:
            return not self.missing and not self.different and not self.others
        return self.missing or self.different or self.others

    def __repr__(self) -> str:
        if self.ok:
            return self.string + ": OK!"
        neg = "-" if self.negates else ""
        if self.warning:
            return f"{neg}{self.string}: WARNING! (valid={len(self.valid)}, extra={self.extra})"
        head = f"valid={len(self.valid)}, extra={self.extra}, missing={self.missing}"
        tail = f"different={self.different}, others={self.others}"
        if self.error:
            return f"{neg}{self.string}: ERROR! ({head}, {tail})"
        return f"{neg}{self.string}: UNKOWN! ({head}, {tail})"

    @property
    def details(self) -> list[str]:
        ret: list[str] = []
        if self.valid:
            ret.append("valid=" + str(len(self.valid)))
        for valid in self.valid:
            ret.append(" " * 4 + str(valid))
        if self.missing:
            ret.append("missing=" + str(len(self.missing)))
        for missing in self.missing:
            ret.append(" " * 4 + str(missing))
        if self.different:
            ret.append("different=" + str(len(self.different)))
        for different in self.different:
            ret.append(" " * 4 + str(different))
        if self.extra:
            ret.append("extra=" + str(len(self.extra)))
        for extra in self.extra:
            ret.append(" " * 4 + str(extra))
        if self.others:
            ret.append("others=" + str(len(self.others)))
        for other in self.others:
            ret.append(" " * 4 + str(other))
        return ret


class Results(list[EntryResult]):
    def assert_ok(self) -> None:
        errors = [entry for entry in self if entry.error]
        assert not errors


def files_and_ids(predicate: Callable[[str], bool] | None = None) -> tuple[list[str], list[str]]:
    files: list[str] = []
    ids: list[str] = []

    for dirpath, _, filenames in os.walk(__location__):
        if os.path.split(dirpath)[-1] == "config":
            continue
        dirpath_rel = "" if dirpath == __location__ else os.path.relpath(dirpath, __location__)
        for filename in filenames:
            name, ext = os.path.splitext(filename)
            filepath = os.path.join(dirpath_rel, filename)
            if ext in [".yml", ".yaml"] and (not predicate or predicate(filepath)):
                files.append(filepath)
                ids.append(os.path.join(dirpath_rel, name))

    return files, ids


class UniqueKeyYAMLLoader(OrderedDictYAMLLoader):
    """Refuse a mapping that holds the same key twice, instead of keeping the last value."""

    def construct_mapping(self, node: Any, deep: bool = False) -> OrderedDict[Any, Any]:
        seen = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, Hashable):
                break
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark, f"found duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _load_entries(stream: Any) -> list[tuple[Any, Any]]:
    """
    Load the top-level entries of a yaml test file as a list of pairs.

    Loading them into a mapping would keep only the last of the entries that share an input
    string, so the others would silently never run.
    """
    loader = UniqueKeyYAMLLoader(stream)
    try:
        node = loader.get_single_node()
        if node is None:
            return []
        return [
            (loader.construct_object(key, deep=True), loader.construct_object(value, deep=True))
            for key, value in node.value
        ]
    finally:
        loader.dispose()


def test_load_entries_keeps_duplicate_inputs() -> None:
    stream = io.StringIO("? Foo\n: title: First\n\n? Foo\n: title: Second\n")

    assert _load_entries(stream) == [
        ("Foo", {"title": "First"}),
        ("Foo", {"title": "Second"}),
    ]


def test_load_entries_refuses_duplicate_keys(tmp_path: Path) -> None:
    path = tmp_path / "sample.yml"
    path.write_text("? Foo\n: title: Foo\n  year: 2000\n  title: Bar\n", encoding="utf-8")

    with path.open(encoding="utf-8") as stream, pytest.raises(yaml.constructor.ConstructorError) as error:
        _load_entries(stream)

    assert "duplicate key 'title'" in str(error.value)
    assert f'"{path}", line 4' in str(error.value)


def test_with_default_leaves_negated_entries_alone() -> None:
    default = {"type": "movie", "year": 2000}

    assert TestYml.with_default("Foo", {"year": 1999}, default) == {"type": "movie", "year": 1999}
    assert TestYml.with_default("-Foo", {"year": 1999}, default) == {"year": 1999}


def test_load_entries_locates_unhashable_keys() -> None:
    with pytest.raises(yaml.constructor.ConstructorError, match=r"unacceptable key[\s\S]*line 3"):
        _load_entries(io.StringIO("? Foo\n: title: Foo\n  [other]: Rip\n"))


def test_load_entries_accepts_merge_keys() -> None:
    stream = io.StringIO("? Foo\n: &foo\n  title: Foo\n  year: 2000\n\n? Bar\n: <<: *foo\n  title: Bar\n")

    assert _load_entries(stream) == [
        ("Foo", {"title": "Foo", "year": 2000}),
        ("Bar", {"title": "Bar", "year": 2000}),
    ]


@pytest.mark.parametrize(
    ("string", "expected"),
    [
        ("Movie.2000.avi", {"cd": None}),
        ("Movie.2000.avi", {"-year": None}),
        ("Movie.2000.avi", {"year": 2000}),
        ("Movie.2000.avi", {"-year": [1999]}),
        ("Movie.Ita.Eng.avi", {"language": ["it", "en"]}),
        ("Movie.Ita.Eng.avi", {"-language": "fr"}),
        ("Movie.Ita.Eng.avi", {"-language": ["it"]}),
        ("-Movie.Ita.Eng.avi", {"language": "it"}),
    ],
)
def test_entry_accepts(string: str, expected: dict[str, Any]) -> None:
    TestYml().test_entry(("sample.yml", string, expected))


@pytest.mark.parametrize(
    ("string", "expected"),
    [
        pytest.param("Movie.2000.avi", {"year": None}, id="null-but-found"),
        pytest.param("Movie.2000.avi", {"-cd": None}, id="negated-null-but-not-found"),
        pytest.param("Movie.2000.avi", {"year": [2000]}, id="list-for-scalar"),
        pytest.param("Movie.Ita.Eng.avi", {"language": "it"}, id="scalar-for-list"),
        pytest.param("Movie.Ita.Eng.avi", {"language": ["en", "it"]}, id="other-order"),
        pytest.param("Movie.Ita.Eng.avi", {"-language": "en"}, id="forbidden-value-in-list"),
        pytest.param("Movie.Ita.Eng.avi", {"-language": ["en", "it"]}, id="negated-other-order"),
        pytest.param("-Movie.Ita.Eng.avi", {"language": ["en", "it"]}, id="negated-entry-other-order"),
        pytest.param("Movie.2000.avi", {"-year": [2000]}, id="negated-list-for-scalar"),
    ],
)
def test_entry_refuses(string: str, expected: dict[str, Any]) -> None:
    assert TestYml().check(string, expected).error


@pytest.mark.parametrize(
    ("string", "expected"),
    [
        pytest.param("Movie.2000.avi", {"yaer": 2000}, id="unknown-key"),
        pytest.param("Movie.2000.avi", {"yaer": None}, id="unknown-null-key"),
        pytest.param("Movie.2000.avi", {"-yaer": 2000}, id="unknown-negated-key"),
        pytest.param("-Movie.2000.avi", {"yaer": 2000}, id="unknown-key-of-negated-entry"),
    ],
)
def test_entry_refuses_unknown_keys(string: str, expected: dict[str, Any]) -> None:
    with pytest.raises(AssertionError, match="not in the schema"):
        TestYml().test_entry(("sample.yml", string, expected))


def test_negated_property_is_not_extra() -> None:
    entry = TestYml().check("Movie.2000.avi", {"-year": 1999})

    assert "year" not in dict(entry.extra)
    assert "title" in dict(entry.extra)


class TestYml:
    """
    Run tests from yaml files.
    Multiple input strings having same expected results can be chained.
    Use - marker to check inputs that should not match results, or properties that should not have a value.
    A null value means the property must not be found.
    """

    options_re = re.compile(r"^([ +-]+)(.*)")

    def _get_unique_id(self, collection: set[str], base_id: str) -> str:
        ret = base_id
        i = 2
        while ret in collection:
            suffix = "-" + str(i)
            ret = base_id + suffix
            i += 1
        return ret

    def pytest_generate_tests(self, metafunc: Any) -> None:
        if "yml_test_case" in metafunc.fixturenames:
            entries: list[Any] = []
            entry_ids: list[str] = []
            entry_set: set[str] = set()

            for filename, _ in zip(*files_and_ids(), strict=False):
                with open(os.path.join(__location__, filename), encoding="utf-8") as infile:
                    data = _load_entries(infile)

                last_expected = None
                for index in reversed(range(len(data))):
                    string, expected = data[index]
                    if expected is None:
                        data[index] = (string, last_expected)
                    else:
                        last_expected = expected

                default = None
                for string, expected in data:
                    if string == "__default__":
                        default = expected
                data = [(string, expected) for string, expected in data if string != "__default__"]

                for string, expected in data:
                    string = TestYml.fix_encoding(string)
                    expected = TestYml.with_default(string, expected, default)

                    entries.append((filename, string, expected))
                    unique_id = self._get_unique_id(entry_set, "[" + filename + "] " + str(string))
                    entry_set.add(unique_id)
                    entry_ids.append(unique_id)

            metafunc.parametrize("yml_test_case", entries, ids=entry_ids)

    @classmethod
    def with_default(cls, string: str, expected: Any, default: Any) -> Any:
        """
        Complete the expected properties with the defaults of the file.

        A negated entry passes as soon as one property differs, so it only gets its own.
        """
        negates, _, _ = cls.parse_token_options(string)
        return expected if negates else {**(default or {}), **expected}

    @classmethod
    def fix_encoding(cls, string: Any) -> str:
        return string if isinstance(string, str) else str(string)

    def test_entry(self, yml_test_case: Any) -> None:
        filename, string, expected = yml_test_case
        unknown = self.unknown_properties(expected)
        assert not unknown, f"[{filename}] {string}: not in the schema: {unknown}"
        result = self.check_data(filename, string, expected)
        assert not result.error

    def unknown_properties(self, expected: Any) -> list[str]:
        keys = [str(key) for key in expected if key != "options"]
        return [key for key in keys if self.parse_token_options(key)[2] not in GUESSIT_SCHEMA]

    def check_data(self, filename: str, string: str, expected: Any) -> EntryResult:
        entry = self.check(string, expected)
        if entry.ok:
            logger.debug("[%s] %s", filename, entry)
        elif entry.warning:
            logger.warning("[%s] %s", filename, entry)
        elif entry.error:
            logger.error("[%s] %s", filename, entry)
            for line in entry.details:
                logger.error("[%s] %s", filename, " " * 4 + line)
        return entry

    def check(self, string: str, expected: Any) -> EntryResult:
        negates, global_, string = self.parse_token_options(string)

        options = expected.get("options")
        if options is None:
            options = {}
        if not isinstance(options, dict):
            options = parse_options(options)
        try:
            result = guessit(string, options)
        except Exception as exc:
            logger.error("[%s] Exception: %s", string, exc)
            raise exc

        entry = EntryResult(string, negates)

        if global_:
            self.check_global(string, result, entry)

        self.check_expected(result, expected, entry)

        return entry

    @classmethod
    def parse_token_options(cls, string: str) -> tuple[bool, bool, str]:
        matches = cls.options_re.search(string)
        negates = False
        global_ = False
        if matches:
            string = matches.group(2)
            for opt in matches.group(1):
                if "-" in opt:
                    negates = True
                if "+" in opt:
                    global_ = True
        return negates, global_, string

    def check_global(self, string: str, result: Any, entry: EntryResult) -> None:
        global_span: list[int] = []
        for result_matches in result.matches.values():
            for result_match in result_matches:
                if not global_span:
                    global_span = list(result_match.span)
                else:
                    if global_span[0] > result_match.span[0]:
                        global_span[0] = result_match.span[0]
                    if global_span[1] < result_match.span[1]:
                        global_span[1] = result_match.span[1]
        if global_span and global_span[1] - global_span[0] < len(string):
            entry.others.append("Match is not global")

    def is_same(self, value: Any, expected: Any, strict: bool = True, *, forbidden: bool = False) -> bool:
        """
        Compare a guessed value with the expected one.

        Strict, a scalar differs from a list and a list from the same one in another order.
        A forbidden scalar matches any occurrence in the guessed values.
        """
        if strict and is_iterable(value) != is_iterable(expected):
            return False
        values = list(value) if is_iterable(value) else [value]
        expecteds = list(expected) if is_iterable(expected) else [expected]
        if values and isinstance(values[0], babelfish.Language):
            expecteds = [babelfish.Language(*_LANGUAGES.reverse(item)) for item in expecteds]
        elif values and isinstance(values[0], babelfish.Country):
            expecteds = [babelfish.Country(_COUNTRIES.reverse(item)) for item in expecteds]
        if forbidden and not is_iterable(expected):
            return expecteds[0] in values
        return values == expecteds if strict else set(values) == set(expecteds)

    def check_expected(self, result: Any, expected: Any, entry: EntryResult) -> None:
        listed: set[str] = set()
        for expected_key, expected_value in expected.items():
            if expected_key == "options":
                continue
            negates_key, _, result_key = self.parse_token_options(expected_key)
            listed.add(result_key)
            found = result_key in result
            if expected_value is None:
                same = not found
            elif found:
                # What must not match is compared loosely: strictness would let more values through.
                same = self.is_same(
                    result[result_key], expected_value, strict=negates_key == entry.negates, forbidden=negates_key
                )
            else:
                same = False

            if same != negates_key:
                entry.valid.append((expected_key, expected_value))
            elif found:
                entry.different.append((expected_key, expected_value, result[result_key]))
            else:
                entry.missing.append((expected_key, expected_value))

        for result_key, result_value in result.items():
            if result_key not in listed:
                entry.extra.append((result_key, result_value))
