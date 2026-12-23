#!/usr/bin/env python
"""
source property
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from rebulk import AppendMatch, Rebulk, RemoveMatch, Rule
from rebulk.remodule import re

from ...config import load_config_patterns
from ...options import ConfigurationException
from ..common import dash, optional, seps
from ..common.pattern import is_disabled
from ..common.priorities import MAIN, VALIDATION
from ..common.validators import or_, seps_after, seps_before
from .audio_codec import HqConflictRule

if TYPE_CHECKING:
    from rebulk.match import Match, Matches


def _as_list(patterns: Any) -> list[Any]:
    if patterns is None:
        return []
    return patterns if isinstance(patterns, list) else [patterns]


def _literal(string: str) -> str:
    """Regex of a plain string, whose dashes are not read as the abbreviation of any separator."""
    escaped: str = re.escape(string)
    return escaped.replace(r"\-", r"\x2d")


def _rip_pattern(entry: dict[str, Any], option: str, config: dict[str, Any]) -> str:
    """Take the option out of the entry, and return the pattern of the rip words it asks for."""
    presence = entry.pop(option, None)
    if presence is None:
        return ""
    if presence not in ("required", "optional"):
        raise ConfigurationException(
            f"Configuration of a source has an unknown {option}: {presence!r}. Expected one of: optional, required."
        )
    pattern: str = config[option]
    return optional(pattern) if presence == "optional" else pattern


def source(config: dict[str, Any]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk(disabled=lambda context: is_disabled(context, "source"))
    rebulk = rebulk.regex_defaults(flags=re.IGNORECASE, abbreviations=[dash], private_parent=True, children=True)
    rebulk = rebulk.defaults(
        name="source",
        tags=["video-codec-prefix", "streaming_service.suffix"],
        validate_all=True,
        validator={"__parent__": or_(seps_before, seps_after)},
    )

    def build_source_pattern(entry: dict[str, Any]) -> dict[str, Any]:
        """Complete the patterns of an entry with the rip words it accepts, and capture its source."""
        entry = dict(entry)
        if entry.get("rip_prefix") is not None and entry.get("rip_suffix") is not None:
            raise ConfigurationException(
                f"Configuration of a source has rip_prefix and rip_suffix in one entry: {entry!r}. Split it in two."
            )
        prefix = _rip_pattern(entry, "rip_prefix", config)
        suffix = _rip_pattern(entry, "rip_suffix", config)

        patterns = [*_as_list(entry.pop("regex", None)), *map(_literal, _as_list(entry.pop("string", None)))]
        entry["regex"] = [
            prefix + (pattern if "(?P<source>" in pattern else f"({pattern})") + suffix for pattern in patterns
        ]

        if prefix or suffix:
            value = entry.get("value")
            entry["value"] = {"other": "Rip", **(value if isinstance(value, dict) else {"source": value})}
        return entry

    # In the configuration, a word that often means something else, such as LD for "Line Dubbed", requires a rip word
    # or is tagged weak.source. TS has no streaming_service.suffix tag, or "Shots" would be Showtime and a Telesync.
    load_config_patterns(rebulk, config.get("source"), prepare=build_source_pattern)

    rebulk.rules(ValidateSourcePrefixSuffix, ValidateWeakSource, UltraHdBlurayRule)

    return rebulk


class UltraHdBlurayRule(Rule):
    """
    Replace other:Ultra HD and source:Blu-ray with source:Ultra HD Blu-ray
    """

    priority = MAIN
    dependency = HqConflictRule
    consequence = [RemoveMatch, AppendMatch]

    @classmethod
    def find_ultrahd(cls, matches: Matches, start: int, end: int, index: int) -> Any:
        """Find Ultra HD match."""
        return matches.range(
            start, end, index=index, predicate=(lambda m: not m.private and m.name == "other" and m.value == "Ultra HD")
        )

    @classmethod
    def validate_range(cls, matches: Matches, start: int, end: int) -> Any:
        """Validate no holes or invalid matches exist in the specified range."""
        return not matches.holes(start, end, predicate=lambda m: m.value.strip(seps)) and not matches.range(
            start,
            end,
            predicate=(
                lambda m: (
                    not m.private
                    and (
                        m.name not in ("screen_size", "color_depth")
                        and (m.name != "other" or "uhdbluray-neighbor" not in m.tags)
                    )
                )
            ),
        )

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        to_append: list[Match] = []
        for filepart in matches.markers.named("path"):
            for match in matches.range(
                filepart.start,
                filepart.end,
                predicate=(lambda m: not m.private and m.name == "source" and m.value == "Blu-ray"),
            ):
                other = self.find_ultrahd(matches, filepart.start, match.start, -1)
                if not other or not self.validate_range(matches, other.end, match.start):
                    other = self.find_ultrahd(matches, match.end, filepart.end, 0)
                    if not other or not self.validate_range(matches, match.end, other.start):
                        if not matches.range(
                            filepart.start,
                            filepart.end,
                            predicate=(lambda m: m.name == "screen_size" and m.value == "2160p"),
                        ):
                            continue

                if other:
                    other.private = True

                new_source = copy.copy(match)
                new_source.value = "Ultra HD Blu-ray"
                to_remove.append(match)
                to_append.append(new_source)

        if to_remove or to_append:
            return to_remove, to_append
        return False


class ValidateSourcePrefixSuffix(Rule):
    """
    Validate source with source prefix, source suffix.
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []
        for filepart in matches.markers.named("path"):
            for match in matches.range(filepart.start, filepart.end, predicate=lambda m: m.name == "source"):
                match = match.initiator
                if not seps_before(match) and not matches.range(
                    match.start - 1, match.start - 2, lambda m: "source-prefix" in m.tags
                ):
                    if match.children:
                        ret.extend(match.children)
                    ret.append(match)
                    continue
                if not seps_after(match) and not matches.range(
                    match.end, match.end + 1, lambda m: "source-suffix" in m.tags
                ):
                    if match.children:
                        ret.extend(match.children)
                    ret.append(match)
                    continue

        return ret


class ValidateWeakSource(Rule):
    """
    Validate weak source
    """

    dependency = [ValidateSourcePrefixSuffix]
    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []
        for filepart in matches.markers.named("path"):
            for match in matches.range(filepart.start, filepart.end, predicate=lambda m: m.name == "source"):
                # if there are more than 1 source in this filepart, just before the year and with holes for the title
                # most likely the source is part of the title
                if (
                    "weak.source" in match.tags
                    and matches.range(match.end, filepart.end, predicate=lambda m: m.name == "source")
                    and matches.holes(filepart.start, match.start, predicate=lambda m: m.value.strip(seps), index=-1)
                ):
                    if match.children:
                        ret.extend(match.children)
                    ret.append(match)
                    continue

        return ret
