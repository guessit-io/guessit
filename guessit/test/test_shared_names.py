#!/usr/bin/env python
"""
Tests for the names the rules share with the configuration.

A tag or a value read by a rule but given by nothing silently disables the rule. The names are read in the source of the
rules, so that no rule has to declare them apart.
"""

from __future__ import annotations

import ast
import functools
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
    from collections.abc import Iterable, Iterator

    from rebulk import Rebulk

RULES = Path(rules.__file__).parent
OPTIONS = {"no_user_config": True}


class Read(NamedTuple):
    """A tag or a value that a rule compares with the ones of a match."""

    name: str
    kind: str
    reader: str
    property_name: str | None = None

    def __str__(self) -> str:
        return f"{self.kind} {self.name!r} read by {self.reader}"


class _Module:
    """The source of a module of rules."""

    def __init__(self, name: str, source: str) -> None:
        self.name = name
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
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "frozenset" and node.args:
            return self.strings(node.args[0])
        if isinstance(node, ast.Name | ast.Attribute):
            return self._assigned(node)
        return None

    def _assigned(self, node: ast.Name | ast.Attribute) -> list[str] | None:
        """The strings given to a constant of the module, a class attribute or the variable of a loop."""
        name = node.id if isinstance(node, ast.Name) else node.attr
        if isinstance(node, ast.Attribute) and ast.unparse(node.value) != "self":
            return None
        if isinstance(node, ast.Name):
            for ancestor in self.ancestors(node):
                for loop in [*getattr(ancestor, "generators", ()), ancestor]:
                    if isinstance(loop, ast.comprehension | ast.For) and ast.unparse(loop.target) == name:
                        return self.strings(loop.iter)
        scope = ast.Module if isinstance(node, ast.Name) else ast.ClassDef
        values = [
            assign.value
            for assign in ast.walk(self.tree)
            if isinstance(assign, ast.Assign)
            and isinstance(self.parents[assign], scope)
            and ast.unparse(assign.targets[0]) == name
        ]
        found = [self.strings(value) for value in values]
        return None if not found or None in found else [text for texts in found for text in texts or ()]

    def property_of(self, node: ast.AST) -> str | None:
        """The property whose value is compared, when the same condition or the selection of the match says it."""
        for ancestor in self.ancestors(node):
            if isinstance(ancestor, ast.BoolOp) and isinstance(ancestor.op, ast.And):
                tests = [value for value in ancestor.values if isinstance(value, ast.Compare)]
                names = [t for t in tests if ast.unparse(t.left).endswith(".name") and isinstance(t.ops[0], ast.Eq)]
                found = self.strings(names[0].comparators[0]) if names else None
            elif isinstance(ancestor, ast.Call) and ast.unparse(ancestor.func).endswith(".named"):
                found = self.strings(ancestor.args[0]) if len(ancestor.args) > 1 else None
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
                on_a_match = ast.unparse(node.func.value) != "matches"
                yield from self._tags(node, node.args if on_a_match else node.args[:1])
            elif isinstance(node, ast.Compare):
                operands = [node.left, *node.comparators]
                sources = [ast.unparse(operand) for operand in operands]
                if isinstance(node.ops[0], ast.In | ast.NotIn) and sources[1].endswith(".tags"):
                    yield from self._tags(node, operands[:1])
                elif any(source.endswith(".value") for source in sources):
                    for operand in operands:
                        for value in self.strings(operand) or ():
                            yield Read(value, "value", self.reader(node), self.property_of(node))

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
            yield from (self.strings(given) if given else None) or ()


@functools.lru_cache(maxsize=1)
def _modules() -> list[_Module]:
    return [
        _Module(path.relative_to(RULES).as_posix(), path.read_text(encoding="utf-8"))
        for path in sorted(RULES.rglob("*.py"))
    ]


def _pattern_tags(rebulk: Rebulk) -> set[str]:
    tags: set[str] = set()
    patterns = list(rebulk.effective_patterns())
    while patterns:
        pattern = patterns.pop()
        tags.update(pattern.tags)
        if isinstance(pattern, Chain):
            patterns.extend(part.pattern for part in pattern.parts)
    return tags


def _missing(modules: list[_Module], advanced_config: dict[str, Any]) -> list[str]:
    """The tags and values that the rules read, and that nothing gives with the configuration."""
    rebulk = rebulk_builder(advanced_config)
    tags = _pattern_tags(rebulk).union(*(module.given_tags() for module in _modules()))
    values = {name: set(map(str, given)) for name, given in introspect(rebulk).properties.items()}
    every_value = set().union(*values.values())
    return [
        str(read)
        for module in modules
        for read in module.reads()
        if read.name not in (tags if read.kind == "tag" else values.get(read.property_name or "", every_value))
    ]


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
        ('"zorg" in match.tags', "tag 'zorg' read by Probe (probe.py:4)"),
        ('match.tagged("expected", "zorg")', "tag 'zorg' read by Probe (probe.py:4)"),
        ('any(tag in match.tags for tag in ("expected", "zorg"))', "tag 'zorg' read by Probe (probe.py:4)"),
        ("match.tagged(*ZORG)", "tag 'zorg' read by Probe (probe.py:4)"),
        ('match.value in ("DTS", "zorg")', "value 'zorg' read by Probe (probe.py:4)"),
        ('match.name == "source" and match.value == "DTS"', "value 'DTS' read by Probe (probe.py:4)"),
        ('matches.named("source", lambda m: m.value == "DTS")', "value 'DTS' read by Probe (probe.py:4)"),
    ],
)
def test_wrong_name_in_a_rule_is_reported(condition: str, missing: str) -> None:
    source = f'ZORG = ("zorg",)\nclass Probe:\n    def when(self, matches, match):\n        return {condition}\n'

    assert _missing([_Module("probe.py", source)], load_config(OPTIONS)["advanced_config"]) == [missing]


def test_tag_that_the_source_does_not_tell_is_refused() -> None:
    with pytest.raises(AssertionError, match=r"tag, a tag read by when \(probe.py:2\), is no constant"):
        list(_Module("probe.py", "def when(match, tag):\n    return tag in match.tags\n").reads())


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
