#!/usr/bin/env python
"""
Tests for the names the rules share with the configuration.

A tag or a value read by a rule but given by nothing silently disables the rule. The names are read in the source of the
rules, so that no rule has to declare them apart.
"""

from __future__ import annotations

import ast
import functools
import importlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import pytest
from rebulk.chain import Chain
from rebulk.introspector import introspect

from .. import rules
from ..api import GuessItApi
from ..options import load_config
from ..rules import rebulk_builder

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator
    from types import ModuleType

    from rebulk import Rebulk
    from rebulk.pattern import Pattern

RULES = Path(rules.__file__).parent
OPTIONS = {"no_user_config": True}


class Read(NamedTuple):
    """A tag or a value that a rule compares with the ones of a match."""

    name: str
    kind: str
    reader: str
    property_name: str | None = None
    case: Callable[[str], str] = str

    def __str__(self) -> str:
        return f"{self.kind} {self.name!r} read by {self.reader}"


_CASES: dict[str, Callable[[str], str]] = {"": str, ".lower()": str.lower, ".upper()": str.upper}


def _strings_of(value: Any) -> list[str] | None:
    if isinstance(value, str):
        return [value]
    if isinstance(value, tuple | list | set | frozenset | dict):
        return [item for item in value if isinstance(item, str)]
    return [] if value is None else None


class _Module:
    """The source of a module of rules, and the names it holds once loaded."""

    def __init__(self, name: str, source: str, names: dict[str, Any]) -> None:
        self.name = name
        self.names = names
        self.tree = ast.parse(source)
        self.parents = {child: node for node in ast.walk(self.tree) for child in ast.iter_child_nodes(node)}

    def ancestors(self, node: ast.AST) -> Iterator[ast.AST]:
        while node in self.parents:
            node = self.parents[node]
            yield node

    def reader(self, node: ast.AST) -> str:
        """The rule that holds the node, or the function outside of any rule."""
        scopes = [a for a in self.ancestors(node) if isinstance(a, ast.ClassDef | ast.FunctionDef)]
        scope = next((s.name for s in scopes if isinstance(s, ast.ClassDef)), scopes[0].name if scopes else "module")
        return f"{scope} ({self.name}:{getattr(node, 'lineno', 0)})"

    def strings(self, node: ast.AST) -> list[str] | None:
        """The strings that an expression can be, ``None`` when the source does not tell."""
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, str) else []
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            found = [self.strings(item) for item in node.elts]
            return None if None in found else [name for names in found for name in names or ()]
        if isinstance(node, ast.Starred):
            return self.strings(node.value)
        if isinstance(node, ast.Name):
            for ancestor in self.ancestors(node):
                for loop in [*getattr(ancestor, "generators", ()), ancestor]:
                    if isinstance(loop, ast.comprehension | ast.For) and ast.unparse(loop.target) == node.id:
                        return self.strings(loop.iter)
        found = [_strings_of(value) for value in self._loaded(node)]
        return None if not found or None in found else list({name: None for names in found for name in names or ()})

    def _loaded(self, node: ast.AST) -> list[Any]:
        """What a constant, or an attribute of a rule and of the ones that extend it, is in the loaded module."""
        path = ast.unparse(node).split(".")
        if not isinstance(node, ast.Name | ast.Attribute):
            return []
        holders: list[Any] = [self.names]
        if path[0] == "self":
            scope = next((a.name for a in self.ancestors(node) if isinstance(a, ast.ClassDef)), "")
            rule = self.names.get(scope, object)
            holders = [c for c in self.names.values() if isinstance(c, type) and issubclass(c, rule)]
            path = path[1:]
        elif path[0] in self.names:
            holders, path = [self.names[path[0]]], path[1:]
        else:
            return []
        for name in path:
            holders = [getattr(holder, name) for holder in holders if hasattr(holder, name)]
        return holders

    def property_of(self, node: ast.AST, match: str) -> str | None:
        """The property whose value is compared, when the same condition or the selection of the match says it."""
        for ancestor in self.ancestors(node):
            if isinstance(ancestor, ast.BoolOp) and isinstance(ancestor.op, ast.And):
                tests = [value for value in ancestor.values if isinstance(value, ast.Compare)]
                names = [t for t in tests if ast.unparse(t.left) == f"{match}.name" and isinstance(t.ops[0], ast.Eq)]
                found = self.strings(names[0].comparators[0]) if names else None
            elif isinstance(ancestor, ast.Call) and ast.unparse(ancestor.func).endswith(".named"):
                predicates = [*ancestor.args[1:], *(keyword.value for keyword in ancestor.keywords)]
                selects = any(isinstance(p, ast.Lambda) and p.args.args[0].arg == match for p in predicates)
                found = self.strings(ancestor.args[0]) if selects else None
            elif isinstance(ancestor, ast.stmt):
                return None
            else:
                continue
            if found and len(found) == 1:
                return found[0]
        return None

    def reads(self) -> Iterator[Read]:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "tagged":
                selects = [isinstance(arg, ast.Lambda) or not self.strings(arg) for arg in node.args[1:2]]
                on_matches = ast.unparse(node.func.value).endswith(("matches", ".children"))
                yield from self._tags(node, node.args[:1] if on_matches and any(selects) else node.args)
            elif isinstance(node, ast.Compare):
                yield from self._compared(node)
            elif isinstance(node, ast.comprehension | ast.For) and ast.unparse(node.iter).endswith(".tags"):
                yield from self._loop_on_tags(node)

    def _compared(self, node: ast.Compare) -> Iterator[Read]:
        operands = [node.left, *node.comparators]
        sources = [ast.unparse(operand) for operand in operands]
        if isinstance(node.ops[0], ast.In | ast.NotIn) and sources[1].endswith(".tags"):
            yield from self._tags(node, operands[:1])
            return
        for source in sources:
            match, compared, case = source.rpartition(".value")
            if not compared or case not in _CASES:
                continue
            items = [item for operand in operands for item in getattr(operand, "elts", [operand])]
            for item in items:
                for value in self.strings(item) or ():
                    yield Read(value, "value", self.reader(node), self.property_of(node, match), _CASES[case])

    def _loop_on_tags(self, loop: ast.comprehension | ast.For) -> Iterator[Read]:
        """The tags compared one by one with the ones of a match, and the beginnings of tags."""
        for node in ast.walk(self.parents[loop] if isinstance(loop, ast.comprehension) else loop):
            if not isinstance(node, ast.Name) or node.id != ast.unparse(loop.target) or node is loop.target:
                continue
            parent = self.parents[node]
            if isinstance(parent, ast.Compare):
                yield from self._tags(parent, [o for o in (parent.left, *parent.comparators) if o is not node])
            else:
                call = self.parents[parent]
                known = isinstance(parent, ast.Attribute) and parent.attr == "startswith" and isinstance(call, ast.Call)
                assert known, f"{ast.unparse(parent)}, on the tags read by {self.reader(node)}, is not understood"
                assert isinstance(call, ast.Call)
                for read in self._tags(node, call.args):
                    yield read._replace(kind="tag prefix")

    def _tags(self, node: ast.AST, operands: Iterable[ast.AST]) -> Iterator[Read]:
        for operand in operands:
            names = self.strings(operand)
            assert names is not None, f"{ast.unparse(operand)}, a tag read by {self.reader(node)}, is no constant"
            for name in names:
                yield Read(name, "tag", self.reader(node))

    def given_tags(self) -> Iterator[str]:
        """The tags that a rule gives to a match."""
        for node in ast.walk(self.tree):
            given: ast.AST | None = None
            if isinstance(node, ast.Call):
                function = ast.unparse(node.func)
                if function == "AppendTags" or function.endswith(".tags.append"):
                    given = node.args[0]
                elif function in ("Match", "self._named"):
                    given = next((keyword.value for keyword in node.keywords if keyword.arg == "tags"), None)
            elif isinstance(node, ast.Assign) and ast.unparse(node.targets[0]).endswith(".tags"):
                given = node.value
            elif isinstance(node, ast.Dict):
                keys = [key and ast.unparse(key) for key in node.keys]
                given = node.values[keys.index("'tags'")] if "'tags'" in keys else None
            for item in getattr(given, "elts", None) or ([given] if given else []):
                yield from self.strings(item) or ()


@functools.lru_cache(maxsize=1)
def _modules() -> list[_Module]:
    return [
        _Module(path.relative_to(RULES).as_posix(), path.read_text(encoding="utf-8"), vars(_load(path)))
        for path in sorted(RULES.rglob("*.py"))
    ]


def _load(path: Path) -> ModuleType:
    names = path.relative_to(RULES).with_suffix("").parts
    return importlib.import_module(".".join([rules.__name__, *(name for name in names if name != "__init__")]))


def _patterns(rebulk: Rebulk) -> Iterator[Pattern]:
    patterns = list(rebulk.effective_patterns())
    while patterns:
        pattern = patterns.pop()
        yield pattern
        if isinstance(pattern, Chain):
            patterns.extend(part.pattern for part in pattern.parts)


def _missing(modules: list[_Module], advanced_config: dict[str, Any]) -> list[str]:
    """The tags and values that the rules read, and that nothing gives with the configuration."""
    rebulk = rebulk_builder(advanced_config)
    tags = {tag for pattern in _patterns(rebulk) for tag in pattern.tags}
    tags.update(*(module.given_tags() for module in _modules()))
    properties = introspect(rebulk).properties
    every_value = {str(value) for values in properties.values() for value in values}
    private_names = {name for pattern in _patterns(rebulk) for name in _names(pattern)} - set(properties)

    def is_given(read: Read) -> bool:
        if read.kind == "tag":
            return read.name in tags
        if read.kind == "tag prefix":
            return any(tag.startswith(read.name) for tag in tags)
        if read.property_name is None:
            return read.name in map(read.case, every_value)
        values = properties.get(read.property_name, ())
        return (
            read.property_name in private_names
            or None in values
            or read.name in (read.case(str(value)) for value in values)
        )

    return [str(read) for module in modules for read in module.reads() if not is_given(read)]


def _names(pattern: Pattern) -> Iterator[str]:
    if pattern.name:
        yield pattern.name
    for expression in getattr(pattern, "patterns", ()):
        yield from getattr(expression, "groupindex", ())


def test_every_name_the_rules_read_is_given() -> None:
    assert _missing(_modules(), load_config(OPTIONS)["advanced_config"]) == []


def _without(value: Any, name: str) -> Any:
    """The configuration without the tag or the value."""
    if isinstance(value, dict):
        return {key: _without(item, name) for key, item in value.items() if name not in (key, item)}
    if isinstance(value, list):
        return [_without(item, name) for item in value if item != name]
    return value


@pytest.mark.parametrize(
    ("name", "kind", "rule"),
    [
        ("weak-audio_channels", "tag", "AudioChannelsValidatorRule"),
        ("title-word", "tag", "TitleWordAtTitlePosition"),
        ("streaming_service.prefix", "tag", "ValidateStreamingService"),
        ("Special", "value", "other_if_special_episode_details"),
        ("Comedy Central", "value", "ValidateStreamingService"),
        ("DTS-HD", "value", "AudioProfileRule"),
        ("Camera", "value", "ReclaimCameraEpisodeTitle"),
    ],
)
def test_name_missing_from_the_configuration_is_reported_with_its_rule(name: str, kind: str, rule: str) -> None:
    config = _without(load_config(OPTIONS)["advanced_config"], name)

    missing = _missing(_modules(), config)

    assert any(read.startswith(f"{kind} {name!r} read by {rule} ") for read in missing), missing
    assert all(f" {name!r} " in read for read in missing), missing


@pytest.mark.parametrize(
    ("condition", "missing"),
    [
        ('"zorg" in match.tags', "tag 'zorg' read by Probe (probe.py:8)"),
        ('match.tagged("expected", "zorg")', "tag 'zorg' read by Probe (probe.py:8)"),
        ('any(tag in match.tags for tag in ("expected", "zorg"))', "tag 'zorg' read by Probe (probe.py:8)"),
        ("match.tagged(*ZORG)", "tag 'zorg' read by Probe (probe.py:8)"),
        ('match.value in ("DTS", "zorg")', "value 'zorg' read by Probe (probe.py:8)"),
        ('match.name == "source" and match.value == "DTS"', "value 'DTS' read by Probe (probe.py:8)"),
        ('matches.named("source", lambda m: m.value == "DTS")', "value 'DTS' read by Probe (probe.py:8)"),
        ('matches.named("source", predicate=lambda m: m.value == "DTS")', "value 'DTS' read by Probe (probe.py:8)"),
        ('match.name == "sorce" and match.value == "DTS"', "value 'DTS' read by Probe (probe.py:8)"),
        ('match.value.lower() == "zorg"', "value 'zorg' read by Probe (probe.py:8)"),
        ("match.value == self.extended", "value 'zorg' read by Probe (probe.py:8)"),
        ("match.value == self.mixed", "value 'zorg' read by Probe (probe.py:8)"),
        ("match.value == self.inherited", "value 'zorg' read by Probe (probe.py:8)"),
        ('match.value in ("zorg", other.value)', "value 'zorg' read by Probe (probe.py:8)"),
        ("match.value in TYPED", "value 'zorg' read by Probe (probe.py:8)"),
        ('any(tag == "zorg" for tag in match.tags)', "tag 'zorg' read by Probe (probe.py:8)"),
        ('any(tag.startswith("zorg-") for tag in match.tags)', "tag prefix 'zorg-' read by Probe (probe.py:8)"),
        ('match.children.tagged("zorg", lambda m: m)', "tag 'zorg' read by Probe (probe.py:8)"),
    ],
)
def test_wrong_name_in_a_rule_is_reported(condition: str, missing: str) -> None:
    assert _missing([_probe(condition)], load_config(OPTIONS)["advanced_config"]) == [missing]


@pytest.mark.parametrize(
    "condition",
    [
        'match.name == "source" and other.value == "DTS"',
        'match.name == "release_group" and match.value == "GRP"',
        'matches.named("seasonSeparator", lambda m: m.value == "-")',
        'match.children.tagged("weak-episode", lambda m: m)',
        'matches.tagged("weak-episode", None, 0)',
        "match.value == self.codec",
        'match.name == "audio_codec" and match.value.lower() == "dts"',
    ],
)
def test_right_name_in_a_rule_is_accepted(condition: str) -> None:
    assert _missing([_probe(condition)], load_config(OPTIONS)["advanced_config"]) == []


def _probe(condition: str) -> _Module:
    return _module_of(
        "from guessit.rules.properties import other as module",
        "from guessit.rules.properties.other import VR_CONTEXT_VALUES as IMPORTED",
        'ZORG = ("zorg",); TYPED: tuple[str, ...] = ("zorg",)',
        "class Base:",
        '    inherited = "zorg"',
        "class Probe(Base):",
        "    def when(self, matches, match, other):",
        f"        return {condition}",
        "class ProbeOfDts(Probe):",
        '    codec = "DTS"',
        '    extended = "zorg"',
        "class Unrelated:",
        '    codec = "zorg"',
        "class Mixin:",
        '    mixed = "zorg"',
        "class Mixed(Probe, Mixin): pass",
    )


def _module_of(*lines: str) -> _Module:
    source = "\n".join(lines)
    names: dict[str, Any] = {}
    exec(source, names)
    return _Module("probe.py", source, names)


@pytest.mark.parametrize("constant", ["IMPORTED", "module.VR_CONTEXT_VALUES"])
def test_constant_of_another_module_is_read(constant: str) -> None:
    assert {read.name for read in _probe(f"match.value in {constant}").reads()} == {"Virtual Reality", "3D"}


def test_tag_added_to_the_ones_of_a_match_is_given() -> None:
    assert list(_Module("probe.py", 'match.tags = [*match.tags, "zorg"]', {}).given_tags()) == ["zorg"]


@pytest.mark.parametrize("tag", ["other", "self.computed"])
def test_tag_that_the_source_does_not_tell_is_refused(tag: str) -> None:
    with pytest.raises(AssertionError, match=rf"{tag}, a tag read by Probe \(probe.py:8\), is no constant"):
        list(_probe(f"{tag} in match.tags").reads())


@pytest.mark.parametrize("name", ["Comedy Central", "DTS-HD", "Special", "weak-audio_channels"])
def test_configuration_without_a_name_the_rules_read_still_loads(name: str, tmp_path: Path) -> None:
    config = load_config(OPTIONS)
    config["advanced_config"] = _without(config["advanced_config"], name)
    path = tmp_path / "options.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    guess = GuessItApi().guessit(
        "Show.S01E02.1080p.WEB-DL.DD5.1.x264-GRP.mkv", {**OPTIONS, "no_default_config": True, "config": [str(path)]}
    )

    assert (guess["title"], guess["season"], guess["episode"]) == ("Show", 1, 2)
