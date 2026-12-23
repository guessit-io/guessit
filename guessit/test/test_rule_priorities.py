#!/usr/bin/env python
"""Tests for the priority bands of the rules (guessit.rules.common.priorities)."""

from __future__ import annotations

import ast
import inspect
import textwrap
from typing import TYPE_CHECKING, Any

from rebulk import CustomRule, RemoveMatch, Rule
from rebulk.utils import is_iterable

from ..api import GuessItApi
from ..rules.common import priorities

if TYPE_CHECKING:
    from collections.abc import Iterator

BANDS: dict[str, int] = {name: getattr(priorities, name) for name in priorities.__annotations__}


def _subclasses(rule: type[Any]) -> Iterator[type[Any]]:
    for subclass in rule.__subclasses__():
        yield subclass
        yield from _subclasses(subclass)


def _guessit_rules() -> list[type[Any]]:
    GuessItApi().configure({})  # some rules are only defined once their builder runs
    rules = {rule for rule in _subclasses(CustomRule) if rule.__module__.startswith("guessit.rules.")}
    return sorted(rules, key=lambda rule: (rule.__module__, rule.__qualname__))


def _unnamed_priority(rule: type[Any]) -> str | None:
    """Describe the priority of the rule when it is not written as one of the constants."""
    class_def = ast.parse(textwrap.dedent(inspect.getsource(rule))).body[0]
    assert isinstance(class_def, ast.ClassDef)
    for node in class_def.body:
        targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
        if any(isinstance(target, ast.Name) and target.id == "priority" for target in targets):
            value = ast.unparse(node.value)  # type: ignore[attr-defined]
            if value not in BANDS:
                return f"{rule.__qualname__}: priority = {value}"
    declaring = next(base for base in rule.__mro__ if "priority" in vars(base))
    if declaring is CustomRule:
        return f"{rule.__qualname__}: no priority"
    if rule.priority not in BANDS.values():
        return f"{rule.__qualname__}: priority {rule.priority}"
    return None


def _inert_dependencies(rule: type[Any]) -> list[str]:
    """Describe the dependencies of the rule that rebulk ignores, being on a rule of another priority."""
    dependencies = rule.dependency if is_iterable(rule.dependency) else [rule.dependency]
    return [
        f"{rule.__qualname__} ({rule.priority}) -> {dependency.__qualname__} ({dependency.priority})"
        for dependency in dependencies
        if dependency and dependency.priority != rule.priority
    ]


def test_every_rule_priority_is_a_named_band() -> None:
    unnamed = [described for rule in _guessit_rules() if (described := _unnamed_priority(rule))]
    assert not unnamed, "\n".join(unnamed)


def test_every_dependency_is_inside_its_band() -> None:
    inert = [described for rule in _guessit_rules() for described in _inert_dependencies(rule)]
    assert not inert, "\n".join(inert)


def test_bands_are_listed_in_the_order_they_run() -> None:
    values = list(BANDS.values())
    assert values == sorted(set(values), reverse=True)


class _LiteralPriority(Rule):
    priority = 64
    consequence = RemoveMatch


class _UnknownPriority(Rule):
    priority = priorities.VALIDATION + 1
    consequence = RemoveMatch


class _NoPriority(Rule):
    consequence = RemoveMatch


class _InertDependency(Rule):
    dependency = (_LiteralPriority, _UnknownPriority)
    priority = 64
    consequence = RemoveMatch


def test_a_priority_that_is_not_a_constant_names_the_rule() -> None:
    assert _unnamed_priority(_LiteralPriority) == "_LiteralPriority: priority = 64"
    assert _unnamed_priority(_UnknownPriority) == "_UnknownPriority: priority = priorities.VALIDATION + 1"


def test_a_rule_without_a_priority_is_named() -> None:
    assert _unnamed_priority(_NoPriority) == "_NoPriority: no priority"


def test_a_dependency_across_bands_names_both_rules() -> None:
    assert _inert_dependencies(_InertDependency) == ["_InertDependency (64) -> _UnknownPriority (65)"]
