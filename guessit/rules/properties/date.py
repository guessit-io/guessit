#!/usr/bin/env python
"""
date, week and year properties
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from rebulk import Rebulk, RemoveMatch, Rule

from ...reutils import build_or_pattern
from ..common import dash, seps
from ..common.date import has_single_separator, search_date, valid_week, valid_year
from ..common.pattern import is_disabled
from ..common.priorities import LATE_VALIDATION, MAIN, VALIDATION
from ..common.validators import and_, seps_surround

if TYPE_CHECKING:
    from rebulk.match import Match, Matches


_LONE_DIGIT_RE = re.compile(r"(?<!\d)\d(?!\d)")


def _is_consistent(date: str) -> bool:
    """Whether a date names its month, or splits all its numbers with the same separator."""
    return any(char.isalpha() for char in date) or has_single_separator(date)


def date(config: dict[str, Any], year_config: dict[str, Any]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :param year_config: year rule configuration
    :type year_config: dict
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    min_year: int = year_config["min"]
    max_year: int = year_config["max"]

    rebulk = Rebulk().defaults(validator=seps_surround)

    rebulk.regex(
        r"\d{4}",
        name="year",
        formatter=int,
        disabled=lambda context: is_disabled(context, "year"),
        conflict_solver=lambda match, other: (
            other if other.name in ("episode", "season") and len(other.raw) < len(match.raw) else "__default__"
        ),
        validator=lambda match: seps_surround(match) and valid_year(match.value, min_year=min_year, max_year=max_year),
    )

    def is_valid_year_match(match: Match) -> bool:
        return valid_year(int(match.value), min_year=min_year, max_year=max_year)

    rebulk.chain(
        tags=["year-range"],
        flags=re.IGNORECASE,
        children=True,
        private_parent=True,
        validate_all=True,
        validator={"__parent__": and_(seps_surround, _is_ascending_year_range), "year": is_valid_year_match},
        formatter={"year": int},
        conflict_solver=lambda match, other: (
            other if other.name in ("episode", "season") and len(other.raw) <= len(match.raw) else "__default__"
        ),
        disabled=lambda context: is_disabled(context, "year"),
    ).defaults(tags=["year-range"], validator=None, private_parent=True).regex(r"(?P<year>\d{4})").regex(
        _year_range_separator_pattern(config["year_range_separators"]) + r"(?P<year>\d{4})"
    )

    rebulk.regex(
        build_or_pattern(config["week_words"]) + r"-?(?P<week>\d{1,2})",
        formatter={"week": int},
        disabled=lambda context: is_disabled(context, "week"),
        children=True,
        private_parent=True,
        validate_all=True,
        flags=re.IGNORECASE,
        abbreviations=[dash],
        conflict_solver=lambda match, other: (
            other if other.name in ("episode", "season") and len(other.raw) < len(match.raw) else "__default__"
        ),
        validator={"__parent__": seps_surround, "week": lambda match: valid_week(match.value)},
    )

    def date_functional(string: str, context: dict[str, Any]) -> list[tuple[int, int, dict[str, Any]]]:
        """
        Search for the date in the string.

        A lone digit takes no number from the date that ends right before it: "5-12-2012 5.1", "5-12-20 6ch".
        """
        found = search_dates(string, context)
        for digit in _LONE_DIGIT_RE.finditer(string):
            if any(start < digit.end() and digit.start() < end for start, end, _ in found):
                before = search_dates(string[: digit.start()], context)
                if any(
                    _is_consistent(string[start:end]) and not string[end : digit.start()].strip(seps)
                    for start, end, _ in before
                ):
                    return before
        return found

    def search_dates(string: str, context: dict[str, Any]) -> list[tuple[int, int, dict[str, Any]]]:
        """
        Search for the date in the string.

        A date whose separators differ comes with the one that starts at its second number, when a single
        separator splits that one: "2 5-12" and "5-12-2012" in "Season 2 5-12-2012".
        """

        def search(start: int) -> tuple[int, int, dict[str, Any]] | None:
            ret = search_date(
                string[start:],
                context.get("date_year_first"),
                context.get("date_day_first"),
                context.get("type") == "movie",
                min_year=min_year,
                max_year=max_year,
            )
            return (start + ret[0], start + ret[1], {"value": ret[2]}) if ret else None

        found = search(0)
        if not found:
            return []
        start, end, _ = found
        if has_single_separator(string[start:end]):
            return [found]
        first_number = re.match(r"\d+", string[start:end])
        inner = search(start + first_number.end()) if first_number else None
        if inner and inner[0] < end and has_single_separator(string[inner[0] : inner[1]]):
            return [found, inner]
        return [found]

    rebulk.functional(
        date_functional,
        name="date",
        properties={"date": [None]},
        disabled=lambda context: is_disabled(context, "date"),
        conflict_solver=lambda match, other: other if other.name in ("episode", "season", "crc32") else "__default__",
    )

    rebulk.rules(
        KeepMarkedYearInFilepart,
        AbsorbWeekdayPrefix(config["weekday_words"]),
        PreferLeadingYearAsEpisodeTitle,
        PreferLeadingDateAsEpisodeTitle,
    )

    return rebulk


def _year_range_separator_pattern(separators: list[str]) -> str:
    word_separators = [separator for separator in separators if separator.isalpha()]
    symbol_separators = [separator for separator in separators if not separator.isalpha()]
    padding = "[ ._]"
    alternatives = []
    if symbol_separators:
        alternatives.append(padding + "*" + build_or_pattern(symbol_separators, escape=True) + padding + "*")
    if word_separators:
        alternatives.append(padding + "+" + build_or_pattern(word_separators, escape=True) + padding + "+")
    return "(?:" + "|".join(alternatives) + ")"


def _is_ascending_year_range(match: Match) -> bool:
    years = [int(year.value) for year in match.children.named("year")]
    return len(years) == 2 and years[0] < years[1]


class AbsorbWeekdayPrefix(Rule):
    """
    Absorb a weekday word glued to a date into the ``date`` match (upstream #794).

    ``A.Place.in.the.Sun.S2025E01.Thu.2.Jan.2025.Mar.Menor.Spain...`` parses ``2 Jan 2025`` as the
    air date but the leading "Thu" is the broadcast weekday, not the title. The interior date splits
    the title hole in two, so ``EpisodeTitleFromPosition`` fills the first hole ("Thu") and drops the
    real title after the date ("Mar Menor Spain"). Growing the date span to cover the adjacent weekday
    removes that first hole, so the title after the date is reclaimed instead.

    Only a weekday directly preceding the date (separators only between, and not already claimed by
    another match) is absorbed; the parsed date value is unchanged.
    """

    priority = MAIN
    consequence = RemoveMatch

    def __init__(self, weekday_words: list[str]) -> None:
        super().__init__()
        seps_class = "[" + re.escape(seps) + "]"
        self.weekday_re = re.compile(
            r"(?:^|" + seps_class + r")(" + build_or_pattern(weekday_words) + r")" + seps_class + r"*$",
            re.IGNORECASE,
        )

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "date")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""
        ret: list[tuple[Match, int]] = []
        for date_match in matches.named("date"):
            filepart = matches.markers.at_match(date_match, lambda m: m.name == "path", 0)
            lower = filepart.start if filepart else 0
            weekday = self.weekday_re.search(input_string[lower : date_match.start])
            if not weekday:
                continue
            new_start = lower + weekday.start(1)
            # Only absorb a free weekday word; never swallow a token already claimed by a match.
            if matches.range(new_start, date_match.start, predicate=lambda m: not m.private):
                continue
            ret.append((date_match, new_start))
        return ret

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> None:
        for date_match, new_start in when_response:
            matches.remove(date_match)
            date_match.start = new_start
            matches.append(date_match)


class KeepMarkedYearInFilepart(Rule):
    """
    Keep first years marked with [](){} in filepart, or if no year is marked, ensure it won't override titles.

    The two years of a ``YYYY-YYYY`` range count as a single year: they are kept or removed together,
    and a range is never released to the title.
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "year")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []
        if len(matches.named("year")) > 1:
            for filepart in matches.markers.named("path"):
                years = matches.range(filepart.start, filepart.end, lambda match: match.name == "year")
                units = _year_units(years)
                if len(units) > 1:
                    group_units: list[list[Match]] = []
                    ungroup_units: list[list[Match]] = []
                    for unit in units:
                        if any(matches.markers.at_match(year, lambda marker: marker.name == "group") for year in unit):
                            group_units.append(unit)
                        else:
                            ungroup_units.append(unit)
                    if group_units and ungroup_units:
                        removed_units = ungroup_units + group_units[1:]  # Keep the first year in marker.
                    elif not group_units and len(ungroup_units[0]) > 1:
                        removed_units = ungroup_units[1:]  # A leading range is never released to the title.
                    elif not group_units:
                        removed_units = [ungroup_units[0], *ungroup_units[2:]]  # Keep first year for title.
                    else:
                        removed_units = []
                    ret.extend(year for unit in removed_units for year in unit)
        return ret


def _year_units(years: list[Match]) -> list[list[Match]]:
    units: list[list[Match]] = []
    ranges: dict[int, list[Match]] = {}
    for year in years:
        chain = _root_parent(year) if "year-range" in year.tags else None
        if chain is None:
            units.append([year])
        elif id(chain) in ranges:
            ranges[id(chain)].append(year)
        else:
            ranges[id(chain)] = [year]
            units.append(ranges[id(chain)])
    return units


def _root_parent(match: Match) -> Match | None:
    root = match.parent
    while root is not None and root.parent is not None:
        root = root.parent
    return root


def _lone_leading_before_episode(matches: Matches, prop_name: str) -> list[Match]:
    """Return lone leading ``prop_name`` matches that sit immediately before an episode marker."""
    to_remove: list[Match] = []
    for filepart in matches.markers.named("path"):
        candidates = matches.range(filepart.start, filepart.end, lambda match: match.name == prop_name)
        if len(candidates) != 1:
            continue
        candidate = candidates[0]
        if candidate.start != filepart.start:
            continue
        episode_markers = matches.range(filepart.start, filepart.end, lambda match: match.name in ("episode", "season"))
        if not episode_markers:
            continue
        first_marker = min(episode_markers, key=lambda match: match.start)
        if first_marker.start <= candidate.end:
            continue
        # allow the leading part of the episode marker's own token
        # (e.g. the 'S' of S01E01), which no match covers by itself
        input_string = matches.input_string or ""
        token_start = first_marker.start
        while token_start > candidate.end and input_string[token_start - 1] not in seps:
            token_start -= 1
        # the candidate must be the only content before the episode token
        if any(match is not candidate for match in matches.range(filepart.start, token_start)):
            continue
        if any(char not in seps for char in input_string[candidate.end : token_start]):
            continue
        to_remove.append(candidate)
    return to_remove


class PreferLeadingYearAsEpisodeTitle(Rule):
    """
    Prefer a lone leading year-range number as the title of episode files.

    A filename like 1923.S01E01.mkv is an episode of a show titled "1923":
    with an episode marker present, a lone number leading the filepart is
    more likely the title than the year. 1883 and 24 already parse that way
    only because they fall outside the year range. Release the year match so
    the title rules can pick the number up.

    Runs after :class:`KeepMarkedYearInFilepart`, which leaves the one year to look at, and before
    :class:`TitleFromPosition`, which reads the freed number.
    """

    priority = LATE_VALIDATION
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        # with date parsing excluded, a leading number followed by 2-digit
        # groups is more likely a date's year component than a title
        return (
            not is_disabled(context, "year") and not is_disabled(context, "date") and not is_disabled(context, "title")
        )

    def when(self, matches: Matches, context: dict[str, Any] | None) -> list[Match]:
        return _lone_leading_before_episode(matches, "year")


def _has_parent_title(matches: Matches, filepart: Match) -> bool:
    """Whether any parent directory filepart holds uncovered non-group text that can provide a title."""
    group_markers = [marker for marker in matches.markers.named("group") if marker.end < filepart.start]
    for parent in matches.markers.named("path"):
        if parent.end >= filepart.start:
            continue
        for hole in matches.holes(parent.start, parent.end, predicate=lambda m: (m.raw or "").strip(seps)):
            if any((chunk.raw or "").strip(seps) for chunk in hole.crop(group_markers)):
                return True
    return False


class PreferLeadingDateAsEpisodeTitle(Rule):
    """Prefer a lone leading 2-digit-year date-like token as the title of episode files.

    A filename like 12.12.12.S01E01.mkv is an episode of a show titled "12.12.12":
    with an episode marker present, no parent directory able to provide a title,
    and no other title before it, a leading 2-digit-year date match is more likely
    the title than a broadcast date. Full 4-digit-year forms (e.g.
    2012.12.12.S01E01, 20.12.2012.S01E01) and files under a titled parent
    directory (e.g. Show/12.12.12.S01E01.mkv) are preserved as broadcast dates.
    """

    priority = LATE_VALIDATION
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "date") and not is_disabled(context, "title")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> list[Match]:
        to_remove: list[Match] = []
        for match in _lone_leading_before_episode(matches, "date"):
            if re.search(r"\d{4}", match.raw or ""):
                continue
            filepart = matches.markers.at_match(match, predicate=lambda m: m.name == "path", index=0)
            if filepart and _has_parent_title(matches, filepart):
                continue
            to_remove.append(match)
        return to_remove
