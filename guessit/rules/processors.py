#!/usr/bin/env python
"""
Processors
"""

from __future__ import annotations

import copy
from collections import defaultdict
from functools import reduce
from typing import TYPE_CHECKING, Any

from rebulk import AppendMatch, CustomRule, Rebulk, RemoveMatch, Rule
from rebulk.remodule import re

from .common import seps_no_groups
from .common.comparators import marker_sorted, marker_weight
from .common.counter import COUNTER_MAX_DIGITS
from .common.date import valid_year
from .common.formatters import cleanup
from .common.pattern import is_disabled
from .common.priorities import BEFORE_CONFLICT_SOLVER, CONFLICT_SOLVER, POST_PROCESSING, RESULT_FILTER
from .common.words import iter_words

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from rebulk.match import Match, Matches


class RemoveOversizedCounters(Rule):
    """
    Remove the matches of a pattern that reads a number of more than ``COUNTER_MAX_DIGITS`` digits.

    Runs before the conflict solver, so that they do not take the place of the other matches.
    """

    priority = BEFORE_CONFLICT_SOLVER
    consequence = RemoveMatch

    oversized_re = re.compile(rf"\d{{{COUNTER_MAX_DIGITS + 1}}}")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        oversized = {
            match.initiator
            for match in matches
            if len(match) > COUNTER_MAX_DIGITS
            and self.oversized_re.search(match.raw or "")
            and not isinstance(match.value, str)
        }
        return [match for match in matches if match.initiator in oversized] if oversized else False


class EnlargeGroupMatches(CustomRule):
    """
    Enlarge matches that are starting and/or ending group to include brackets in their span.
    """

    priority = CONFLICT_SOLVER

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        starting: list[Match] = []
        ending: list[Match] = []

        for group in matches.markers.named("group"):
            for match in matches.starting(group.start + 1):
                starting.append(match)

            for match in matches.ending(group.end - 1):
                ending.append(match)

        if starting or ending:
            return starting, ending
        return False

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> None:
        starting, ending = when_response
        for match in starting:
            matches.remove(match)
            match.start -= 1
            match.raw_start += 1
            matches.append(match)

        for match in ending:
            matches.remove(match)
            match.end += 1
            match.raw_end -= 1
            matches.append(match)


class RemoveJoinedQuantity(Rule):
    """
    Remove a decimal size or bit rate whose whole part ends another property.

    Both also match without decimals, so "H.264.700MB" holds "264.700MB" and "700MB". The conflict
    solver would keep the longest one, and lose the video codec with the real size.
    """

    priority = BEFORE_CONFLICT_SOLVER
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        for name in ("size", "audio_bit_rate"):
            for quantity in matches.named(name):
                whole, dot, _ = (quantity.raw or "").partition(".")
                if dot and matches.ending(
                    quantity.start + len(whole), lambda match: self._is_reliable(matches, match), 0
                ):
                    to_remove.append(quantity)
        return to_remove

    @staticmethod
    def _is_reliable(matches: Matches, match: Match) -> bool:
        if match.name == "audio_channels":
            # The size is 1.4GB in "Rocky.5.1.4GB" and "DD5 1.4GB", and 51.2GB in "AC3.51.2GB":
            # only trust channels written with a dot, right after their codec.
            return "." in (match.raw or "") and bool(
                matches.range(
                    match.start - 2, match.start, lambda other: other.name in ("audio_codec", "audio_profile")
                )
            )
        return match.name in ("year", "video_codec", "audio_codec")


class EquivalentHoles(Rule):
    """
    Creates equivalent matches for holes that have same values than existing (case insensitive)

    Runs after rebulk's ``PrivateRemover``, so that no private match takes a hole, and before
    :class:`RemoveAmbiguous`, which also sorts out the matches added here.
    """

    priority = POST_PROCESSING
    consequence = AppendMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        new_matches: list[Match] = []
        same_texts = {name: self._by_text(matches.named(name)) for name in matches.names}  # type: ignore[arg-type]

        for filepath in marker_sorted(matches.markers.named("path"), matches):
            holes = matches.holes(start=filepath.start, end=filepath.end, formatter=cleanup)
            for name, by_text in same_texts.items():
                for hole in list(holes):
                    for current_match in by_text.get(hole.value.lower(), ()):
                        # A release group keeps the casing of the actual match (typically the
                        # scene tag at the end of the filename); a parent folder with a different
                        # casing must not override it (upstream #776). _preferred_string favours
                        # lower-case over upper-case, which is right for titles but wrong here.
                        new_value = (
                            current_match.value
                            if name == "release_group"
                            else _preferred_string(hole.value, current_match.value)
                        )
                        if hole.value != new_value:
                            hole.value = new_value
                        if current_match.value != new_value:
                            current_match.value = new_value
                        hole.name = name
                        hole.tags = ["equivalent"]
                        new_matches.append(hole)
                        if hole in holes:
                            holes.remove(hole)

        for new_match in new_matches:
            if new_match.name != "release_group":
                self._share_preferred_value(
                    [
                        match
                        for match in [*matches.named(new_match.name or ""), *new_matches]
                        if match.name == new_match.name
                        and "equivalent-ignore" not in match.tags
                        and isinstance(match.value, str)
                        and match.value.lower() == new_match.value.lower()
                    ]
                )

        return new_matches

    @staticmethod
    def _by_text(candidates: Iterable[Match]) -> dict[str, list[Match]]:
        """The matches that a hole can repeat, by the text of their value whatever its casing."""
        by_text: dict[str, list[Match]] = {}
        for candidate in candidates:
            if isinstance(candidate.value, str) and "equivalent-ignore" not in candidate.tags:
                by_text.setdefault(candidate.value.lower(), []).append(candidate)
        return by_text

    @staticmethod
    def _share_preferred_value(same_texts: list[Match]) -> None:
        preferred = reduce(_preferred_string, [match.value for match in same_texts])
        for match in same_texts:
            match.value = preferred


class RemoveAmbiguous(Rule):
    """
    If multiple matches are found with same name and different values, keep the one in the most valuable filepart.
    Also keep others match with same name and values than those kept ones.

    Runs after :class:`RemoveLessSpecificSeasonEpisode`, whose choice of season and episode
    prevails.
    """

    priority = POST_PROCESSING
    consequence = RemoveMatch

    def __init__(
        self, sort_function: Callable[..., Any] = marker_sorted, predicate: Callable[[Match], bool] | None = None
    ) -> None:
        super().__init__()
        self.sort_function = sort_function
        self.predicate = predicate

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        fileparts = self.sort_function(matches.markers.named("path"), matches)

        previous_fileparts_names: set[Any] = set()
        values: defaultdict[Any, list[Any]] = defaultdict(list)

        to_remove: list[Match] = []
        for filepart in fileparts:
            filepart_matches = matches.range(filepart.start, filepart.end, predicate=self.predicate)

            filepart_names: set[Any] = set()
            for match in filepart_matches:
                filepart_names.add(match.name)
                if match.name in previous_fileparts_names:
                    if match.value not in values[match.name]:
                        to_remove.append(match)
                else:
                    if match.value not in values[match.name]:
                        values[match.name].append(match.value)

            previous_fileparts_names.update(filepart_names)

        return to_remove


def _is_sxx_exx_season_episode(match: Match) -> bool:
    return match.name in ("season", "episode") and "SxxExx" in match.tags


class RemoveLessSpecificSeasonEpisode(RemoveAmbiguous):
    """
    If multiple season/episodes matches are found with different values, keep the ones of the
    filepart carrying the most complete SxxExx season/episode.

    Between equally complete SxxExx fileparts, the filename wins over its parent directories, so a
    file is not overridden by the season-pack directory holding it (#961, #983). A companion file of
    a release (``companion-file`` tag, e.g. a sample clip, set on the file or on a directory below
    the closest SxxExx one) loses that tie to a single-episode directory, which names the real
    episode, but not to a multi-episode pack. Without any SxxExx, the generic RemoveAmbiguous decides.
    """

    def __init__(self, name: str) -> None:
        super().__init__(sort_function=_season_episode_fileparts_sorted, predicate=lambda match: match.name == name)

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        if not matches.range(predicate=_is_sxx_exx_season_episode, index=0):
            return []
        return super().when(matches, context)


def _season_episode_fileparts_sorted(markers: list[Match], matches: Matches) -> list[Match]:
    priorities: list[tuple[int, bool, int]] = []
    companion_scope_start = 0
    under_episode_directory = False
    for index, marker in enumerate(markers):
        weight = marker_weight(matches, marker, _is_sxx_exx_season_episode)
        companion = under_episode_directory and bool(
            matches.range(companion_scope_start, marker.end, lambda match: "companion-file" in match.tags, 0)
        )
        priorities.append((-weight, companion, -index))
        if weight:
            companion_scope_start = marker.end
            episodes = {match.value for match in matches.range(marker.start, marker.end, lambda m: m.name == "episode")}
            under_episode_directory = len(episodes) <= 1

    return [marker for _, marker in sorted(zip(priorities, markers, strict=True), key=lambda pair: pair[0])]


def _preferred_string(value1: str, value2: str) -> str:
    """
    Retrieves preferred title from both values.
    :param value1:
    :type value1: str
    :param value2:
    :type value2: str
    :return: The preferred title
    :rtype: str
    """
    if value1 == value2:
        return value1
    if value1.istitle() and not value2.istitle():
        return value1
    if not value1.isupper() and value2.isupper():
        return value1
    if not value1.isupper() and value1[0].isupper() and not value2[0].isupper():
        return value1
    if _count_title_words(value1) > _count_title_words(value2):
        return value1
    return value2


def _count_title_words(value: str) -> int:
    """
    Count only many words are titles in value.
    :param value:
    :type value:
    :return:
    :rtype:
    """
    ret = 0
    for word in iter_words(value):
        if word.value.istitle():
            ret += 1
    return ret


class SeasonYear(Rule):
    """
    If a season is a valid year and no year was found, create an match with year.
    """

    priority = POST_PROCESSING
    consequence = AppendMatch

    def __init__(self, min_year: int, max_year: int) -> None:
        super().__init__()
        self.min_year = min_year
        self.max_year = max_year

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []
        if not matches.named("year"):
            for season in matches.named("season"):
                if valid_year(season.value, min_year=self.min_year, max_year=self.max_year):
                    year = copy.copy(season)
                    year.name = "year"
                    ret.append(year)
        return ret


class Processors(CustomRule):
    """
    Empty rule for ordering post_processing properly.
    """

    priority = POST_PROCESSING

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        pass

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> None:  # pragma: no cover
        pass


class StripSeparators(CustomRule):
    """
    Strip separators from matches. Keep separators if they are from acronyms, like in ".S.H.I.E.L.D."
    """

    priority = POST_PROCESSING

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        return matches

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> None:  # pragma: no cover
        for match in matches:
            assert match.raw is not None
            for _ in range(len(match.span)):
                if (
                    match.raw
                    and match.raw[0] in seps_no_groups
                    and (len(match.raw) < 3 or match.raw[2] not in seps_no_groups)
                ):
                    match.raw_start += 1

            for _ in reversed(range(len(match.span))):
                if (
                    match.raw
                    and match.raw[-1] in seps_no_groups
                    and (len(match.raw) < 3 or match.raw[-3] not in seps_no_groups)
                ):
                    match.raw_end -= 1


class RemoveDisabledProperties(Rule):
    """
    Remove the matches of the properties that ``includes`` and ``excludes`` leave out of the result.

    A property can be matched by the pattern of another one ("DVDRip" gives a source and an ``other``) or
    deduced from it, so switching off its own patterns is not enough.
    """

    priority = RESULT_FILTER
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return bool(context and (context.get("includes") or context.get("excludes")))

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        return [match for match in matches if is_disabled(context, match.name or "")]


def processors(config: dict[str, Any], year_config: dict[str, Any]) -> Rebulk:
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

    return Rebulk().rules(
        RemoveOversizedCounters,
        RemoveJoinedQuantity,
        EnlargeGroupMatches,
        EquivalentHoles,
        RemoveLessSpecificSeasonEpisode("season"),
        RemoveLessSpecificSeasonEpisode("episode"),
        RemoveAmbiguous,
        SeasonYear(min_year=min_year, max_year=max_year),
        Processors,
        StripSeparators,
        RemoveDisabledProperties,
    )
