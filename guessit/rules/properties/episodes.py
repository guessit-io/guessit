#!/usr/bin/env python
"""
episode, season, disc, episode_count, season_count and episode_details properties
"""

from __future__ import annotations

import copy
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from rebulk import AppendMatch, Rebulk, RemoveMatch, RenameMatch, Rule
from rebulk.match import Match
from rebulk.remodule import re
from rebulk.utils import is_iterable

from guessit.rules import match_processors

from ...config import load_config_patterns
from ...reutils import build_or_pattern
from ..common import alt_dash, dash, seps, seps_no_fs, seps_no_groups
from ..common.counter import COUNTER_MAX_DIGITS
from ..common.date import has_single_separator, valid_year
from ..common.formatters import strip
from ..common.keys import COUNT, EPISODE, SEASON, VERSION
from ..common.pattern import is_disabled
from ..common.priorities import (
    BEFORE_CONFLICT_SOLVER,
    MAIN,
    RANGE_EXPANSION,
    SEPARATOR_READING,
    TITLE_EXTENSION,
    VALIDATION,
    WEAK_EPISODE_REMOVAL,
)
from ..common.validators import and_, int_coercable, seps_before, seps_surround
from .title import TitleFromPosition

if TYPE_CHECKING:
    from collections.abc import Iterable

    from rebulk.match import Matches

    from ..common.numeral import CjkNumerals, Numerals


_CREDITS_VALUES = ("Opening Credits", "Ending Credits")
_EPISODE_LINK_RE = re.compile(r"(?:v\d+)?-", re.IGNORECASE)
_SEPS_RE = re.compile(rf"[{re.escape(seps)}]+")


def _split_words(entries: list[Any]) -> tuple[list[str], list[str]]:
    """Split a season/episode word config into (word-first values, number-first values).

    Each entry is either a plain string (word-first only) or a mapping
    ``{"value": str, "numfirst": bool}``. A flat list of strings stays supported
    for backward compatibility (and for user configs merged into the default one).
    """
    words: list[str] = []
    numfirst: list[str] = []
    for entry in entries:
        if isinstance(entry, dict):
            value = entry["value"]
            if entry.get("numfirst"):
                numfirst.append(value)
        else:
            value = entry
        words.append(value)
    return words, numfirst


def episodes(
    config: dict[str, Any], year_config: dict[str, Any], numerals: Numerals, cjk_numerals: CjkNumerals
) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :param year_config: year rule configuration
    :type year_config: dict
    :param numerals: the numbers to detect
    :type numerals: Numerals
    :param cjk_numerals: the numbers to detect with a CJK marker
    :type cjk_numerals: CjkNumerals
    :return: Created Rebulk object
    :rtype: Rebulk
    """

    def is_season_episode_disabled(context: dict[str, Any] | None) -> bool:
        """Whether season and episode rules should be enabled."""
        return is_disabled(context, "episode") or is_disabled(context, "season")

    def episodes_season_chain_breaker(matches: Matches) -> bool:
        """
        Break chains if there's more than 100 offset between two neighbor values.
        :param matches:
        :type matches:
        :return:
        :rtype:
        """
        eps = matches.named("episode")
        if len(eps) > 1 and abs(eps[-1].value - eps[-2].value) > episode_max_range:
            return True

        seasons = matches.named("season")
        return bool(len(seasons) > 1 and abs(seasons[-1].value - seasons[-2].value) > season_max_range)

    def season_episode_conflict_solver(match: Match, other: Match) -> Any:
        """
        Conflict solver for episode/season patterns

        :param match:
        :param other:
        :return:
        """
        if match.name != other.name:
            if match.name == "episode" and other.name == "year":
                return match
            if match.name in ("season", "episode"):
                if other.name in ("video_codec", "audio_codec", "container", "date"):
                    return match
                if (
                    other.name == "audio_channels"
                    and "weak-audio_channels" not in other.tags
                    and not match.initiator.children.named(match.name + "Marker")
                ) or (other.name == "screen_size" and (other.raw is None or not int_coercable(other.raw))):
                    return match
                if other.name in ("season", "episode") and match.initiator != other.initiator:
                    if match.initiator.name in ("weak_episode", "weak_duplicate") and other.initiator.name in (
                        "weak_episode",
                        "weak_duplicate",
                    ):
                        return "__default__"
                    for current in (match, other):
                        if "weak-episode" in current.tags or (
                            current.initiator.raw is not None and season_ep_marker_re.search(current.initiator.raw)
                        ):
                            return current
        return "__default__"

    def ordering_validator(match: Match) -> bool:
        """
        Validator for season list. They should be in natural order to be validated.

        episode/season separated by a weak discrete separator should be consecutive, unless a strong discrete separator
        or a range separator is present in the chain (1.3&5 is valid, but 1.3-5 is not valid and 1.3.5 is not valid)
        """
        values = match.children.to_dict()
        if "season" in values and is_iterable(values["season"]):
            # Season numbers must be in natural order to be validated.
            if sorted(values["season"]) != values["season"]:
                return False
        if "episode" in values and is_iterable(values["episode"]):
            # Season numbers must be in natural order to be validated.
            if sorted(values["episode"]) != values["episode"]:
                return False

        def is_consecutive(property_name: str) -> bool:
            """
            Check if the property season or episode has valid consecutive values.
            :param property_name:
            :type property_name:
            :return:
            :rtype:
            """
            previous_match: Match | None = None
            valid = True
            for current_match in match.children.named(property_name):
                if previous_match:
                    match.children.previous(current_match, lambda m: m.name == property_name + "Separator")
                    separator = match.children.previous(
                        current_match, lambda m: m.name == property_name + "Separator", 0
                    )
                    if separator:
                        sep = (separator.raw or "").lower()
                        if sep not in range_separators and sep in weak_discrete_separators:
                            if not 0 < current_match.value - previous_match.value <= max_range_gap + 1:
                                valid = False
                        if sep in strong_discrete_separators:
                            valid = True
                            break
                previous_match = current_match
            return valid

        return is_consecutive("episode") and is_consecutive("season")

    cd_re = re.compile(build_or_pattern(config["cd_words"]) + r"(?![^\W\d_])", re.IGNORECASE)

    disc_number_re = re.compile(r"-?\d{1,2}(?!\d|\.[01](?!\d))")

    def has_own_number(before: str) -> bool:
        """
        Whether the text before a season or an episode word ends with the number of that word.

        "1.Sezon.2." does, while the number of "Sezon.1." belongs to the word before it.
        """
        number = number_before_re.search(before)
        while number and number["word"]:
            number = number_before_re.search(before[: number.start("word")])
        return number is not None

    def seps_surround_or_cd(match: Match) -> bool:
        """
        Validate a match surrounded by separators, a disc number may be stuck to its end: "S01E02CD1".

        A last number that follows another one counts the discs, "S01E02.3CD", unless a range or a list word alone
        joins them and the disc has its number: "S01E02-03CD1", "S01E02&03CD1". So does the number behind a word that
        follows its own one, "1.Sezon.3CD", but not "Sezon.1.Bolum.2CD1", where that one has its own word before it.
        The match must not be a size nor a ratio: "1280x720CD1", "16x9CD1".
        """
        if seps_surround(match):
            return True
        disc = cd_re.match(match.input_string or "", match.end)
        if not disc or not seps_before(match):
            return False
        raw = match.raw or ""
        if raw[0].isdigit() and not re.match(r"\d{1,2}\D+\d{2}", raw):
            return False
        if number_first_word_re.match(raw) and has_own_number((match.input_string or "")[: match.start]):
            return False
        numbers = [child for child in match.children if child.name in ("season", "episode", "version", "count")]
        if len(numbers) < 2:
            return True
        gap = (match.input_string or "")[numbers[-2].end : numbers[-1].start].lower()
        joining_words = strong_discrete_separators + range_separators
        if gap.strip(seps) and gap.strip(seps) not in joining_words:
            return True
        return gap in joining_words and bool(disc_number_re.match(match.input_string or "", disc.end()))

    def ends_with_three_digits(match: Match) -> bool:
        """Validate a list of episodes whose last number has three digits, unless one more number follows it."""
        if re.match(r"-\d+(?![^\W_])", (match.input_string or "")[match.end :]):
            return False
        return len(match.children.named("episode")[-1].raw or "") == 3

    def validate_roman(match: Match) -> bool:
        """
        Validate a roman match if surrounded by separators
        :param match:
        :type match:
        :return:
        :rtype:
        """
        if match.raw is not None and int_coercable(match.raw):
            return True
        return bool(seps_surround(match))

    def season_word_not_year(match: Match) -> bool:
        """
        Validate a season-word number, rejecting a 4-digit year (e.g. "Season 2025").

        Only applies to the season WORD chain ("Season N"), not SxxExx, so
        "S2013E14 -> season 2013" stays unaffected (#800).
        """
        raw = match.raw or ""
        if re.match(r"^\d{4}$", raw) and valid_year(int(raw), min_year=min_year, max_year=max_year):
            return False
        return validate_roman(match)

    season_words, season_words_numfirst = _split_words(config["season_words"])
    episode_words, episode_words_numfirst = _split_words(config["episode_words"])
    ordinal_suffix = config["ordinal_suffix"]
    season_ordinal_suffixes = config["season_ordinal_suffixes"]
    of_words = config["of_words"]
    all_words = config["all_words"]
    season_extras_words = config["season_extras_words"]
    season_episode_words = config["season_episode_words"]
    season_markers = config["season_markers"]
    season_ep_markers = config["season_ep_markers"]
    disc_markers = config["disc_markers"]
    episode_markers = config["episode_markers"]
    special_markers = config["special_markers"]
    # The patterns ignore case. Apply the same rule to the later literal comparisons.
    range_separators = [sep.lower() for sep in config["range_separators"]]
    weak_discrete_separators = [sep for sep in seps_no_fs if sep not in range_separators]
    strong_discrete_separators = [sep.lower() for sep in config["discrete_separators"]]
    discrete_separators = strong_discrete_separators + weak_discrete_separators
    separators = [re.escape(separator) for separator in discrete_separators + range_separators]
    strong_separators = [re.escape(separator) for separator in strong_discrete_separators + range_separators]
    episode_max_range = config["episode_max_range"]
    season_max_range = config["season_max_range"]
    max_range_gap = config["max_range_gap"]
    max_expanded_range = config["max_expanded_range"]
    min_year: int = year_config["min"]
    max_year: int = year_config["max"]

    number_first_word_re = re.compile(
        build_or_pattern(season_words_numfirst + episode_words_numfirst) + r"(?![^\W\d_])", re.IGNORECASE
    )
    number_before_re = re.compile(
        r"(?:(?<![^\W\d_])(?P<word>"
        + build_or_pattern(season_words + episode_words)
        + r")[\W_]*)?(?<!\d)\d{1,2}"
        + ordinal_suffix
        + r"[\W_]*$",
        re.IGNORECASE,
    )
    season_ep_marker_pattern = build_or_pattern(season_ep_markers, name="episodeMarker")
    season_ep_marker_re = re.compile(build_or_pattern(season_ep_markers), re.IGNORECASE)
    optional_version = r"(?:v(?P<version>\d+))?"
    # A number is no more episode when it is a channel count ("v2-2.0") or a season ("1x01v2-1x03").
    number_after_version = (
        r"(?P<episode>\d+)(?!\d|\.[01](?!\d)|" + build_or_pattern(season_ep_markers) + r"\d)" + optional_version
    )
    asymmetric_season_ep_marker = r"(?!@" + build_or_pattern(season_ep_markers) + r"\d)"

    rebulk = (
        Rebulk()
        .regex_defaults(flags=re.IGNORECASE)
        .string_defaults(ignore_case=True)
        .chain_defaults(chain_breaker=episodes_season_chain_breaker)
        .declare_keys(SEASON, EPISODE, VERSION, COUNT)
        .defaults(
            private_names=["episodeSeparator", "seasonSeparator", "episodeMarker", "seasonMarker"],
            children=True,
            private_parent=True,
            conflict_solver=season_episode_conflict_solver,
            abbreviations=[alt_dash],
        )
    )

    # CJK episode/season markers (Japanese: upstream #671, #763; Chinese: #779).
    # The glyphs never appear in Latin tokens, so no seps-surround validation is needed.
    # Numbers may be ASCII digits or Han numerals (二 -> 2), e.g. 第二季 -> season 2.
    rebulk.regex(
        r"第(?P<episode>" + cjk_numerals.pattern + r")[話话集]",
        tags=["SxxExx"],
        formatter={"episode": cjk_numerals.parse},
        disabled=is_season_episode_disabled,
    )
    rebulk.regex(
        r"第(?P<season>" + cjk_numerals.pattern + r")季",
        tags=["SxxExx"],
        formatter={"season": cjk_numerals.parse},
        disabled=is_season_episode_disabled,
    )
    rebulk.regex(
        r"(?:シーズン|シリーズ)(?P<season>\d{1,2})(?!\d)", tags=["SxxExx"], disabled=is_season_episode_disabled
    )
    rebulk.regex(r"(?<!\d)(?P<season>\d{1,2})期", tags=["SxxExx"], disabled=is_season_episode_disabled)

    # S01E02, 01x02, S01S02S03
    rebulk.chain(
        tags=["SxxExx"],
        validate_all=True,
        validator={"__parent__": and_(seps_surround_or_cd, ordering_validator)},
        disabled=is_season_episode_disabled,
    ).defaults(tags=["SxxExx"]).regex(
        build_or_pattern(season_markers, name="seasonMarker")
        + r"(?P<season>\d+)@?"
        + build_or_pattern(episode_markers + disc_markers, name="episodeMarker")
        + r"@?(?P<episode>\d+)"
        + r"(?:v(?P<version>\d+)(?="
        + build_or_pattern(season_markers)
        + r"\d))?"
    ).repeater("+").regex(
        build_or_pattern([*episode_markers, *disc_markers, *separators], name="episodeSeparator") + r"(?P<episode>\d+)"
    ).repeater("*").regex(r"v(?P<version>\d+)").repeater("?").regex(
        build_or_pattern([*episode_markers, *disc_markers, *strong_separators], name="episodeSeparator")
        + number_after_version
    ).repeater("*")

    rebulk.chain(
        tags=["SxxExx"],
        validate_all=True,
        validator={"__parent__": and_(seps_surround_or_cd, ordering_validator)},
        disabled=is_season_episode_disabled,
    ).defaults(tags=["SxxExx"]).regex(
        # A separator before the marker requires one after it too: "1x03" and "1 x 03" are episodes,
        # while "1080.x264" is a number followed by a codec token (#933).
        r"(?P<season>\d+)" + asymmetric_season_ep_marker + r"@?" + season_ep_marker_pattern + r"@?(?P<episode>\d+)"
    ).repeater("+")

    rebulk.chain(
        tags=["SxxExx"],
        validate_all=True,
        validator={"__parent__": and_(seps_surround_or_cd, ordering_validator)},
        disabled=is_season_episode_disabled,
    ).defaults(tags=["SxxExx"]).regex(
        r"(?P<season>\d+)" + asymmetric_season_ep_marker + r"@?" + season_ep_marker_pattern + r"@?(?P<episode>\d+)"
    ).regex(
        build_or_pattern([*season_ep_markers, *separators], name="episodeSeparator") + r"(?P<episode>\d+)"
    ).repeater("*").regex(r"v(?P<version>\d+)").repeater("?").regex(
        build_or_pattern([*season_ep_markers, *strong_separators], name="episodeSeparator") + number_after_version
    ).repeater("*")

    rebulk.chain(
        tags=["SxxExx"],
        validate_all=True,
        validator={"__parent__": and_(seps_surround_or_cd, ordering_validator)},
        disabled=is_season_episode_disabled,
    ).defaults(tags=["SxxExx"]).regex(build_or_pattern(season_markers, name="seasonMarker") + r"(?P<season>\d+)").regex(
        build_or_pattern(season_extras_words, name="other"),
        name="other",
        value="Extras",
        tags=["no-release-group-prefix"],
    ).repeater("?").regex(
        build_or_pattern([*season_markers, *separators], name="seasonSeparator") + r"(?P<season>\d+)"
    ).repeater("*")

    # Compact non-English season/episode marker: "T02E22", "T01XE08" (Spanish/Portuguese).
    # Restricted to a "t" prefix immediately followed by an episode marker so a lone
    # "T1" stays a title token.
    rebulk.regex(
        r"t(?P<season>\d{1,2})@?" + build_or_pattern(episode_markers, name="episodeMarker") + r"@?(?P<episode>\d{1,4})",
        tags=["SxxExx"],
        disabled=is_season_episode_disabled,
    )

    # episode_details property
    load_config_patterns(
        rebulk,
        config["episode_details"],
        {
            None: {
                "private_parent": False,
                "children": False,
                "name": "episode_details",
                "disabled": lambda context: is_disabled(context, "episode_details"),
            },
            "regex": {"abbreviations": [dash]},
        },
    )

    rebulk.defaults(
        private_names=["episodeSeparator", "seasonSeparator", "episodeMarker", "seasonMarker"],
        validate_all=True,
        validator={"__parent__": and_(seps_surround_or_cd, ordering_validator)},
        children=True,
        private_parent=True,
        conflict_solver=season_episode_conflict_solver,
    )

    rebulk.chain(
        validate_all=True,
        conflict_solver=season_episode_conflict_solver,
        formatter={"season": numerals.parse, "count": numerals.parse},
        validator={
            "__parent__": and_(seps_surround_or_cd, ordering_validator),
            "season": season_word_not_year,
            "count": validate_roman,
        },
        disabled=lambda context: context.get("type") == "movie" or is_disabled(context, "season"),
    ).defaults(
        formatter={"season": numerals.parse, "count": numerals.parse},
        validator={"season": season_word_not_year, "count": validate_roman},
        conflict_solver=season_episode_conflict_solver,
    ).regex(
        build_or_pattern(season_words, name="seasonMarker") + "@?@?(?:(?:№|#)@?)?(?P<season>" + numerals.pattern + ")"
    ).regex(r"" + build_or_pattern(of_words) + "@?(?P<count>" + numerals.pattern + ")").repeater("?").regex(
        r"@?"
        + build_or_pattern(range_separators + discrete_separators + ["@"], name="seasonSeparator", escape=True)
        + r"@?(?P<season>\d+)"
    ).repeater("*")

    # Non-English convention where the number precedes the keyword:
    #   "1ª Temporada", "3 сезон", "5-й сезон", "2.Sezon" (season); "24 серия", "7.Bölüm" (episode).
    # An optional ordinal suffix (ª/º/°, Portuguese a/o, Russian -й/-я/…) may sit between the two,
    # and the total may follow the keyword ("5 серия из 12"), as it does in the word-first patterns.
    of_count = r"(?:@?" + build_or_pattern(of_words) + r"@?(?P<count>\d+))?"
    rebulk.regex(
        r"(?P<season>\d{1,2})"
        + ordinal_suffix
        + r"@?@?"
        + build_or_pattern(season_words_numfirst, name="seasonMarker")
        + r"(?![^\W\d_])"
        + of_count,
        tags=["SxxExx", "numfirst"],
        formatter={"season": numerals.parse},
        disabled=is_season_episode_disabled,
    )
    # "2nd Season": the suffix is what makes the number the season, whatever follows the keyword.
    rebulk.regex(
        r"(?P<season>\d{1,2})"
        + build_or_pattern(season_ordinal_suffixes)
        + r"@?@?"
        + build_or_pattern(season_words, name="seasonMarker")
        + r"(?![^\W\d_])",
        tags=["ordinal"],
        disabled=lambda context: context.get("type") == "movie" or is_disabled(context, "season"),
    )
    rebulk.regex(
        r"(?P<episode>\d{1,3})"
        + ordinal_suffix
        + r"@?@?"
        + build_or_pattern(episode_words_numfirst, name="episodeMarker")
        + r"(?![^\W\d_])"
        + of_count,
        tags=["SxxExx", "numfirst"],
        formatter={"episode": numerals.parse},
        disabled=lambda context: is_disabled(context, "episode"),
    )

    rebulk.defaults(abbreviations=[dash])

    rebulk.regex(
        build_or_pattern(episode_words, name="episodeMarker")
        + r"-?-?(?:(?:№|#)-?)?(?P<episode>\d+)"
        + r"(?:v(?P<version>\d+))?"
        + r"(?:-?"
        + build_or_pattern(of_words)
        + r"-?(?P<count>\d+))?",  # Episode 4
        disabled=lambda context: context.get("type") == "episode" or is_disabled(context, "episode"),
    )

    # A roman numeral can be read out of the letters a longer marker continues with ("Ep" then
    # "i" of "Episodio"), so the marker only counts when it ends on a word boundary. The digit
    # variant above needs no such guard: a letter can never start its number.
    rebulk.regex(
        build_or_pattern(episode_words, name="episodeMarker")
        + r"(?![^\W\d_])"
        + r"-?-?(?:(?:№|#)-?)?(?P<episode>"
        + numerals.pattern
        + ")"
        + r"(?:v(?P<version>\d+))?"
        + r"(?:-?"
        + build_or_pattern(of_words)
        + r"-?(?P<count>\d+))?",  # Episode 4
        validator={"episode": validate_roman},
        formatter={"episode": numerals.parse},
        disabled=lambda context: context.get("type") != "episode" or is_disabled(context, "episode"),
    )

    # After a bare number, a marker that is an episode word too counts the episodes: "24 ep All Subs".
    number_markers = [marker for marker in episode_markers if marker not in episode_words]
    for prefix, markers in ((build_or_pattern(season_markers), episode_markers), ("", number_markers)):
        rebulk.regex(
            prefix
            + r"(?P<season>\d+)-?"
            + build_or_pattern(markers)
            + "-?(?P<other>"
            + build_or_pattern(all_words)
            + ")",
            tags=["SxxExx"],
            formatter={"other": lambda match: "Complete"},
            properties={"season": [None], "other": ["Complete"]},
            disabled=lambda context: is_disabled(context, "season"),
        )

    # In the chains of bare numbers, the number after an "x" holds no version: "1x02v2" is a season and its episode.

    # 12, 13
    rebulk.chain(
        tags=["weak-episode"],
        disabled=lambda context: context.get("type") == "movie" or is_disabled(context, "episode"),
    ).defaults(validator=None, tags=["weak-episode"]).regex(r"(?P<episode>\d{2})").regex(r"v(?P<version>\d+)").repeater(
        "?"
    ).regex(
        r"(?P<episodeSeparator>[x-])(?P<episode>\d{2})(?:(?<!x\d{2})v(?P<version>\d+))?", abbreviations=None
    ).repeater("*")

    # 012, 013
    rebulk.chain(
        tags=["weak-episode"],
        disabled=lambda context: context.get("type") == "movie" or is_disabled(context, "episode"),
    ).defaults(validator=None, tags=["weak-episode"]).regex(r"0(?P<episode>\d{1,2})").regex(
        r"v(?P<version>\d+)"
    ).repeater("?").regex(r"(?P<episodeSeparator>[x-])0(?P<episode>\d{1,2})", abbreviations=None).repeater("*")

    # 112, 113
    rebulk.chain(
        tags=["weak-episode"],
        name="weak_episode",
        disabled=lambda context: context.get("type") == "movie" or is_disabled(context, "episode"),
    ).defaults(validator=None, tags=["weak-episode"], name="weak_episode").regex(r"(?P<episode>\d{3,4})").regex(
        r"v(?P<version>\d+)"
    ).repeater("?").regex(
        r"(?P<episodeSeparator>[x-])(?P<episode>\d{3,4})(?:(?<!x\d{3})(?<!x\d{4})v(?P<version>\d+))?",
        abbreviations=None,
    ).repeater("*")

    # 99-101: a range that goes from two to three digits. Both ends are glued to the dash: "Show 24 - 101" is not one.
    # It stays weak, unlike 101-103: "10-100" next to a year or a marked episode belongs to a title.
    rebulk.chain(
        tags=["weak-episode", "weak-range"],
        name="weak_episode",
        validator={"__parent__": and_(seps_surround, ordering_validator, ends_with_three_digits)},
        disabled=lambda context: context.get("type") == "movie" or is_disabled(context, "episode"),
    ).defaults(validator=None, tags=["weak-episode", "weak-range"], name="weak_episode").regex(
        r"(?P<episode>\d{2})"
    ).regex(r"v(?P<version>\d+)").repeater("?").regex(
        r"(?P<episodeSeparator>-)(?P<episode>\d{2,3})(?:v(?P<version>\d+))?", abbreviations=None
    ).repeater("+")

    # 1, 2, 3
    # The negative lookahead keeps a lone digit immediately glued to a "-<word>" out of the
    # episode list: that digit is the prefix of a dash-separated release group (e.g. the
    # obfuscation prefix in "x264.1-URANiME-Obfuscated", #627), not a single-digit episode.
    # A range ("1-2", digit-dash-digit) is unaffected.
    rebulk.chain(
        tags=["weak-episode"],
        disabled=lambda context: context.get("type") != "episode" or is_disabled(context, "episode"),
    ).defaults(validator=None, tags=["weak-episode"]).regex(r"(?P<episode>\d)(?!-[a-z])", abbreviations=None).regex(
        r"v(?P<version>\d+)"
    ).repeater("?").regex(
        r"(?P<episodeSeparator>[x-])(?P<episode>\d{1,2})(?:(?<!x\d)(?<!x\d{2})v(?P<version>\d+))?", abbreviations=None
    ).repeater("*")

    # 1-12, 5v2 behind a season word: NumberAfterSeasonWord removes the others.
    rebulk.chain(
        tags=["weak-episode", "after-season"],
        disabled=lambda context: context.get("type") == "movie" or is_disabled(context, "episode"),
    ).defaults(validator=None, tags=["weak-episode", "after-season"]).regex(r"(?P<episode>\d{1,2})").regex(
        r"v(?P<version>\d+)"
    ).repeater("?").regex(
        r"(?P<episodeSeparator>-)(?P<episode>\d{1,3})(?:v(?P<version>\d+))?", abbreviations=None
    ).repeater("*")

    # e112, e113, 1e18, 3e19
    rebulk.chain(
        validator={"__parent__": and_(seps_surround_or_cd, ordering_validator)},
        disabled=lambda context: is_disabled(context, "episode"),
    ).defaults(validator=None).regex(r"(?P<season>\d{1,2})?(?P<episodeMarker>e)(?P<episode>\d{1,4})").regex(
        r"v(?P<version>\d+)"
    ).repeater("?").regex(
        r"(?P<episodeSeparator>e|x|-)(?P<episode>\d{1,4})" + optional_version, abbreviations=None
    ).repeater("*")

    # ep 112, ep113, ep112, ep113
    rebulk.chain(
        validator={"__parent__": and_(seps_surround_or_cd, ordering_validator)},
        disabled=lambda context: is_disabled(context, "episode"),
    ).defaults(validator=None).regex(r"ep-?(?P<episode>\d{1,4})").regex(r"v(?P<version>\d+)").repeater("?").regex(
        r"(?P<episodeSeparator>ep|e|x|-)(?P<episode>\d{1,4})" + optional_version, abbreviations=None
    ).repeater("*")

    # EX01, EX 01, EX-01 (special markers, #1130)
    if special_markers:

        def validate_special_marker(match: Match) -> bool:
            parent = match.initiator if match.initiator else match
            if not seps_surround(parent):
                return False
            raw = parent.raw or ""
            for marker in special_markers:
                if re.match(rf"^{re.escape(marker)}\d", raw, re.IGNORECASE):
                    return True
            input_string = parent.input_string or ""
            last_slash = max(input_string.rfind("/", 0, parent.start), input_string.rfind("\\", 0, parent.start))
            filepart_start = 0 if last_slash == -1 else last_slash + 1
            before = input_string[filepart_start : parent.start]
            return bool(before.rstrip(seps.replace("-", "")).endswith("-"))

        special_markers_pattern = build_or_pattern(special_markers, name="episodeMarker")
        rebulk.chain(
            formatter={"episode_details": lambda _: "Special"},
            validator={"__parent__": validate_special_marker},
            disabled=lambda context: is_disabled(context, "episode") or is_disabled(context, "episode_details"),
        ).defaults(
            tags=["weak-episode", "special-marker"],
            validator=None,
        ).regex(
            r"(?P<episode_details>" + special_markers_pattern + r")-?(?P<episode>\d{1,4})",
        ).regex(r"v(?P<version>\d+)").repeater("?").regex(
            r"(?P<episodeSeparator>" + special_markers_pattern + r"|ep|e|x|-)(?P<episode>\d{1,4})",
            abbreviations=None,
        ).repeater("*")

    # cap 112, cap 112_114
    rebulk.chain(tags=["see-pattern"], disabled=is_season_episode_disabled).defaults(
        validator=None, tags=["see-pattern"]
    ).regex(
        build_or_pattern(season_episode_words, name="seasonMarker") + r"-?(?P<season>\d{1,2})(?P<episode>\d{2})"
    ).regex(r"(?P<episodeSeparator>-)(?P<season>\d{1,2})(?P<episode>\d{2})").repeater("?")

    # 102, 0102
    rebulk.chain(
        tags=["weak-episode", "weak-duplicate"],
        name="weak_duplicate",
        conflict_solver=season_episode_conflict_solver,
        disabled=lambda context: (
            (context.get("episode_prefer_number", False) or context.get("type") == "movie")
            or is_season_episode_disabled(context)
        ),
    ).defaults(
        tags=["weak-episode", "weak-duplicate"],
        name="weak_duplicate",
        validator=None,
        conflict_solver=season_episode_conflict_solver,
    ).regex(r"(?P<season>\d{1,2})(?P<episode>\d{2})").regex(r"v(?P<version>\d+)").repeater("?").regex(
        r"(?P<episodeSeparator>x|-)(?P<episode>\d{2})(?:(?<!x\d{2})v(?P<version>\d+))?", abbreviations=None
    ).repeater("*")

    rebulk.regex(r"v(?P<version>\d+)", disabled=lambda context: is_disabled(context, "version"))

    rebulk.defaults(private_names=["episodeSeparator", "seasonSeparator"])

    # detached of X count (season/episode)
    rebulk.regex(
        r"(?P<episode>\d+)-?"
        + build_or_pattern(of_words)
        + r"-?(?P<count>\d+)-?"
        + build_or_pattern(episode_words)
        + "?",
        pre_match_processor=match_processors.strip,
        disabled=lambda context: is_disabled(context, "episode"),
    )

    load_config_patterns(
        rebulk,
        config["episode_format"],
        {
            None: {
                "private_parent": False,
                "children": False,
                "name": "episode_format",
                "disabled": lambda context: is_disabled(context, "episode_format"),
            }
        },
    )

    rebulk.rules(
        RemoveGroupIdSeasonEpisode,
        NumberFirstConflict(seps),
        OrdinalSeasonConflict(seps, season_ordinal_suffixes, strong_discrete_separators + range_separators),
        RemoveWeakIfSeasonDisabled(season_ep_markers),
        NumberAfterSeasonWord(seps, range_separators, strong_discrete_separators, config["season_words_plural"]),
        WeakConflictSolver,
        RemoveOrdinalSeasonIfSxxExx,
        RemoveInvalidSeason,
        RemoveInvalidEpisode,
        SeePatternRange([*range_separators, "_"]),
        SeasonWordDashEpisode(range_separators),
        ParenthesizedSeasonRangeAsEpisode,
        EpisodeNumberSeparatorRange(range_separators, max_expanded_range),
        SeasonSeparatorRange(range_separators, max_expanded_range),
        RemoveWeakIfMovie(episode_words),
        RemoveMisleadingLoneDigitEpisode,
        RemoveWeakIfSxxExx,
        RemoveWeakDuplicate,
        EpisodeDetailValidator,
        RemoveDetachedEpisodeNumber,
        VersionValidator,
        RemoveWeak(episode_words, strong_discrete_separators + range_separators),
        RenameToAbsoluteEpisode,
        CountValidator,
        EpisodeSingleDigitValidator,
        RenameToDiscMatch(disc_markers),
        FansubEpisodeNumber(seps_no_groups, config["title_number_words"], config["whole_release_words"]),
    )

    return rebulk


class RemoveGroupIdSeasonEpisode(Rule):
    """
    A leading ``[0x<hex>]`` bracket (e.g. ``[0x539]``) is a release-group hex id, not season 0
    x episode (#875). Left alone, the "N x EE" marker convention matches it and wins the
    match-conflict resolution (it carries an "x" in its raw text) over a real ``S01E01``-style
    match later in the name, corrupting both the season/episode and the release group.

    Restricted to season 0 -- the hallmark of a "0x..." hex id -- and requires another
    real season/episode match elsewhere, so a genuine bracketed "0x05" used as the only
    season/episode indicator is left untouched.
    """

    priority = BEFORE_CONFLICT_SOLVER
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        for filepart in matches.markers.named("path"):
            # Closure consumed within this iteration; late binding (B023) is intentional and safe.
            group = matches.markers.range(
                filepart.start,
                filepart.end,
                lambda m: m.name == "group" and m.start == filepart.start,  # noqa: B023
                0,
            )
            if not group:
                continue
            seasons = matches.range(
                group.start,
                group.end,
                lambda m: m.name == "season" and m.value == 0 and "SxxExx" in m.tags,
            )
            if not seasons:
                continue
            other_season = matches.range(
                group.end, filepart.end, lambda m: m.name == "season" and not m.private and "SxxExx" in m.tags, 0
            )
            if not other_season:
                continue
            for season in seasons:
                initiator = season.initiator
                if initiator.start != group.start + 1 or initiator.end != group.end - 1:
                    continue
                to_remove.append(initiator)
                to_remove.extend(initiator.children)
        return to_remove


class NumberFirstConflict(Rule):
    """
    Arbitrate a number shared by a number-first keyword ("N KW2") and a
    word-first keyword ("KW1 N"), before the default conflict solver runs.

    A number sitting between two keywords binds to the following keyword only
    when the preceding word-first keyword itself owns a leading number-first
    match ("2 Sezon 7 Bölüm" -> the 7 is Bölüm's); otherwise it stays on the
    preceding keyword ("Temporada 1 Capitulo 25", "Show 2019 Сезон 1 Серия 5"
    -> the 1 is the season, the year is not a number-first marker). A
    number-first match also always wins over a weak guess on the same span.
    """

    priority = BEFORE_CONFLICT_SOLVER
    consequence = RemoveMatch

    def __init__(self, seps: str) -> None:
        super().__init__()
        self.seps = seps

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []

        def drop(match: Match) -> None:
            for item in (match.initiator, *match.initiator.children):
                if item not in to_remove:
                    to_remove.append(item)

        numfirst_matches = matches.tagged("numfirst", lambda m: m.name in ("season", "episode"))

        # A leading number-first number is a stray title number when its keyword is
        # directly followed by its own word-first number that no later keyword claims:
        # "Studio 60 Сезон 5" -> season 5, the 60 belongs to the title.
        for numfirst in numfirst_matches:
            marker = next(
                (child for child in numfirst.initiator.children if child.name in ("seasonMarker", "episodeMarker")),
                None,
            )
            if not marker:
                continue
            trailing = matches.next(
                marker,
                lambda m: (
                    m.name in ("season", "episode")
                    and not any(tag in m.tags for tag in ("numfirst", "weak-episode", "weak-duplicate"))
                ),
                index=0,
            )
            if (
                trailing
                and trailing.initiator.start <= marker.end
                and not matches.holes(marker.end, trailing.start, predicate=lambda h: (h.raw or "").strip(self.seps))
                and not matches.conflicting(trailing, lambda m: "numfirst" in m.tags or m.name == "year")
            ):
                drop(numfirst)

        # A number between two keywords binds to the following keyword only when the
        # preceding keyword owns a leading number-first match ("2 Sezon 7 Bölüm" ->
        # the 7 is Bölüm's); otherwise it stays on the preceding keyword. A
        # number-first match also always wins over a weak guess on the same span.
        for numfirst in numfirst_matches:
            if numfirst.initiator in to_remove:
                continue
            for other in matches.conflicting(
                numfirst, lambda m: m.name in ("season", "episode") and "numfirst" not in m.tags
            ):
                if other in to_remove:
                    continue
                if "weak-episode" in other.tags or "weak-duplicate" in other.tags:
                    to_remove.append(other)
                    continue
                leading = matches.previous(
                    other.initiator,
                    lambda m: m.name in ("season", "episode") and any(tag in m.tags for tag in ("numfirst", "ordinal")),
                    index=0,
                )
                keyword_owns_number = bool(
                    leading
                    and leading.initiator not in to_remove
                    and not matches.holes(
                        leading.end, other.initiator.start, predicate=lambda h: (h.raw or "").strip(self.seps)
                    )
                )
                if keyword_owns_number:
                    drop(other)
                else:
                    drop(numfirst)
                    break

        return to_remove


class RemoveWeakIfSeasonDisabled(Rule):
    """
    Remove the weak episodes joined by a season marker ("02x05") when the season is disabled.

    The pattern that reads the first number as a season is then off, and the weak one would read it as an
    episode (#1065). Runs before the conflict solver, so the text goes back to the title.
    """

    priority = BEFORE_CONFLICT_SOLVER
    consequence = RemoveMatch

    def __init__(self, season_ep_markers: list[str]) -> None:
        super().__init__()
        self.season_ep_markers = season_ep_markers

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return is_disabled(context, "season")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        return matches.tagged(
            "weak-episode",
            lambda m: any(
                (separator.raw or "").lower() in self.season_ep_markers
                for separator in m.initiator.children.named("episodeSeparator")
            ),
        )


class OrdinalSeasonConflict(Rule):
    """
    Arbitrate a season word between the ordinal before it and the number after it.

    The ordinal owns the word: in "2nd Season 24", 24 is the episode, and "2nd Season 105" is not
    season 1 either. It gives it up when the number after the word is itself followed by a marked
    episode ("The 4th Season 1 Episode 2"), and when it ends a list of ordinals, which is not
    read ("1st & 2nd Season", "1st.2nd.3rd.Season"). A single ordinal before it, with no list
    separator, belongs to the title ("August 1st 2nd Season").
    """

    priority = BEFORE_CONFLICT_SOLVER
    consequence = RemoveMatch

    def __init__(self, seps: str, suffixes: list[str], list_separators: list[str]) -> None:
        super().__init__()
        self.seps = seps
        ordinal = r"\d" + build_or_pattern(suffixes)
        any_seps = "[" + re.escape(seps_no_fs) + "]*"
        list_separator = build_or_pattern([*list_separators, ","], escape=True)
        self.list_before = re.compile(
            ordinal + any_seps + "(?:" + list_separator + "|" + r"\d?" + ordinal + ")" + any_seps + "$", re.IGNORECASE
        )

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        input_string = matches.input_string or ""
        for ordinal in matches.tagged("ordinal", lambda m: m.name == "season"):
            parent = ordinal.initiator
            word_first = [
                other.initiator
                for marker in parent.children.named("seasonMarker")
                for other in matches.at_span(marker.span, lambda m: m.name == "seasonMarker")
                if other.initiator is not parent
            ]
            if self.list_before.search(input_string[: parent.start]) or any(
                self._is_followed_by_episode(matches, other, input_string) for other in word_first
            ):
                dropped = [parent]
            else:
                other_seasons = matches.range(
                    parent.end,
                    predicate=lambda m: m.name == "season" and m.initiator.name == "weak_duplicate",
                )
                dropped = [*word_first, *(m.initiator for m in other_seasons if m.value != ordinal.value)]
            for initiator in dropped:
                to_remove.extend([initiator, *initiator.children])
        return to_remove

    def _is_followed_by_episode(self, matches: Matches, season: Match, input_string: str) -> bool:
        return any(
            not input_string[season.end : marker.start].strip(self.seps)
            for marker in matches.named("episodeMarker", lambda m: m.start >= season.end)
        )


class NumberAfterSeasonWord(Rule):
    """
    Read the number that directly follows a season word and its number as the episode.

    In "Season 2 1-12", the season is not the start of a date, "Season 2 105" is not season 1, and the
    range of "Season 1 2-12" is not one of seasons. A date whose numbers share one separator stays:
    "Season 14.03.21", "Season 2 5-12-2012".
    """

    priority = BEFORE_CONFLICT_SOLVER
    dependency = OrdinalSeasonConflict
    consequence = [RemoveMatch, AppendMatch]

    def __init__(
        self, seps: str, range_separators: list[str], list_separators: list[str], plural_words: list[str]
    ) -> None:
        super().__init__()
        self.seps = seps
        self.range_separators = range_separators
        self.list_separators = [*list_separators, ","]
        self.plural_words = plural_words

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""
        words = {
            match.initiator.span: match.initiator
            for match in matches.named("season")
            if match.initiator.children.named("seasonMarker")
            and "see-pattern" not in match.tags
            and ("SxxExx" not in match.tags or "numfirst" in match.tags)
        }.values()
        numbers = {id(m.initiator): m.initiator for m in matches.tagged("after-season")}.values()
        own_seasons = [self._own_seasons(matches, word, numbers) for word in words]

        def seasons_before(number: Match) -> set[int]:
            """The seasons of the season word right before the number."""
            return {
                value
                for seasons, end in own_seasons
                if end <= number.start and not input_string[end : number.start].strip(self.seps)
                for value in self._season_values(seasons, input_string)
            }

        to_remove: list[Match] = []
        to_append: list[Match] = []
        for word, (_, end) in zip(words, own_seasons, strict=True):
            to_remove.extend(child for child in word.children if child.start >= end)
            to_remove.extend(
                date
                for date in matches.named("date", lambda m: not has_single_separator(m.raw or ""))
                if any(season.start == date.start for season in word.children.named("season"))
            )

        dates = [
            date
            for date in matches.named("date", lambda m: has_single_separator(m.raw or ""))
            if not matches.range(date.start, date.end, self._is_other_property)
        ]
        for number in numbers:
            if (
                not self._is_range_or_version(matches, number)
                or not seasons_before(number)
                or any(self._overlap(date, number) for date in dates)
            ):
                to_remove.extend([number, *number.children])
                continue
            to_remove.extend(self._end_of_another_property(matches, number))
            if self._is_folder_of_the_episode(matches, number):
                to_remove.extend([number, *number.children])
                to_append.append(
                    Match(number.start, number.end, name="folder_range", private=True, input_string=input_string)
                )
            for other in matches.range(
                number.start, number.end, lambda m: "weak-episode" in m.tags or m.name == "date"
            ):
                if other.initiator is not number:
                    to_remove.extend([other.initiator, *other.initiator.children])

        for season in matches.named("season", lambda m: m.initiator.name == "weak_duplicate"):
            seasons = seasons_before(season.initiator)
            if seasons and season.value not in seasons:
                to_remove.extend([season.initiator, *season.initiator.children])
                if self._has_marked_episode(matches, season):
                    to_remove.extend(
                        matches.range(season.initiator.start, season.initiator.end, lambda m: "weak-episode" in m.tags)
                    )
        return (to_remove, to_append) if to_remove or to_append else False

    def _season_values(self, seasons: list[Match], input_string: str) -> set[int]:
        """The seasons, with those between the two ends of a range."""
        values = {season.value for season in seasons}
        for first, last in pairwise(seasons):
            if input_string[first.end : last.start].strip(" ._").lower() in self.range_separators:
                values.update(range(first.value, last.value))
        return values

    def _own_seasons(self, matches: Matches, word: Match, numbers: Iterable[Match]) -> tuple[list[Match], int]:
        """The seasons of the word and their end, without the range of episodes it took for seasons."""
        seasons = sorted(word.children.named("season"), key=lambda m: m.start)
        marker = word.children.named("seasonMarker", index=0)
        if len(seasons) < 2 or not marker or (marker.raw or "").lower() in self.plural_words:
            return seasons, word.end
        gap = (matches.input_string or "")[seasons[0].end : seasons[1].start].lower()
        is_split = (
            gap not in self.range_separators
            and not gap.strip(self.seps)
            and not any(separator in gap for separator in self.list_separators)
            and any(n.start == seasons[1].start and self._is_range_or_version(matches, n) for n in numbers)
            and not self._has_marked_episode(matches, word)
        )
        return (seasons[:1], seasons[0].end) if is_split else (seasons, word.end)

    @classmethod
    def _is_range_or_version(cls, matches: Matches, number: Match) -> bool:
        """
        Whether the match is more than a lone number, and not the start of a longer list such as "5-12-21".

        A number that another property reads does not make the list longer: "1-12-1080p", "1-12-5.1ch".
        """
        if (number.raw or "").isdigit():
            return False
        if not re.match(r"-\d+(?![^\W_])", (number.input_string or "")[number.end :]):
            return True
        return bool(matches.starting(number.end + 1, cls._is_other_property))

    @staticmethod
    def _is_other_property(match: Match) -> bool:
        return (
            not match.private
            and match.name not in ("episode", "season", "version", "date", "year")
            and not any(tag.startswith("weak-") for tag in match.tags)
        )

    @classmethod
    def _end_of_another_property(cls, matches: Matches, number: Match) -> list[Match]:
        """The end of the range from the number another property reads: "10" in "5v2-10-bit"."""
        for separator in sorted(number.children.named("episodeSeparator"), key=lambda m: m.start):
            if matches.starting(separator.end, cls._is_other_property):
                return [child for child in number.children if child.start >= separator.start]
        return []

    @classmethod
    def _is_folder_of_the_episode(cls, matches: Matches, number: Match) -> bool:
        """Whether the number is in a folder whose file holds its own: "Season 2 1-12/Title 05.mkv"."""
        name = matches.markers.named("path", index=-1)
        if not name or number.end > name.start:
            return False
        others = matches.range(name.start, name.end, lambda m: m.name not in ("episode", "season") and not m.private)
        return any(
            not any(cls._overlap(episode, other) for other in others)
            for episode in matches.range(name.start, name.end, lambda m: m.name == "episode")
        )

    @staticmethod
    def _overlap(match: Match, other: Match) -> bool:
        return match.start < other.end and other.start < match.end

    @classmethod
    def _has_marked_episode(cls, matches: Matches, match: Match) -> bool:
        """Whether another number of the part is marked as an episode."""
        filepart = matches.markers.at_match(match, lambda marker: marker.name == "path", 0)
        return bool(
            filepart
            and matches.range(
                filepart.start,
                filepart.end,
                lambda m: (
                    m.name == "episode"
                    and "weak-episode" not in m.tags
                    and not cls._overlap(m, match.initiator)
                    and not matches.range(m.start, m.end, cls._is_other_property)
                ),
                0,
            )
        )


class RemoveOrdinalSeasonIfSxxExx(Rule):
    """
    Leave an ordinal season in the title when a season marker gives another one: "Show 2nd Season S03E05".
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        for filepart in matches.markers.named("path"):
            seasons = matches.range(
                filepart.start, filepart.end, lambda m: m.name == "season" and "SxxExx" in m.tags and not m.private
            )
            for ordinal in matches.range(
                filepart.start, filepart.end, lambda m: m.name == "season" and "ordinal" in m.tags
            ):
                if seasons and ordinal.value not in [season.value for season in seasons]:
                    to_remove.extend([ordinal.initiator, *ordinal.initiator.children])
        return to_remove


class WeakConflictSolver(Rule):
    """
    Rule to decide whether weak-episode or weak-duplicate matches should be kept.

    If an anime is detected:
        - weak-duplicate matches should be removed, unless they give the only season and episode
        - weak-episode matches should be tagged as anime
    Otherwise:
        - weak-episode matches are removed unless they're part of an episode range match.
    """

    priority = RANGE_EXPANSION
    consequence = [RemoveMatch, AppendMatch]

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return bool(context and context.get("type") != "movie")

    @classmethod
    def is_anime(cls, matches: Matches) -> bool:
        """Return True if it seems to be an anime.

        Anime characteristics:
            - version, crc32 matches
            - opening/ending credits (NCOP/NCED…), near-exclusive to anime
            - screen_size inside brackets
            - release_group at start and inside brackets
        """
        if matches.named("version") or matches.named("crc32"):
            return True

        if matches.named("other", predicate=lambda m: m.value in _CREDITS_VALUES):
            return True

        for group in matches.markers.named("group"):
            if matches.range(group.start, group.end, predicate=lambda m: m.name == "screen_size"):
                return True
            if matches.markers.starting(group.start, predicate=lambda m: m.name == "path"):
                hole = matches.holes(group.start, group.end, index=0)
                if hole and hole.raw == group.raw:
                    return True

        return False

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        to_append: list[Match] = []
        anime_detected = self.is_anime(matches)
        for filepart in matches.markers.named("path"):
            weak_matches = matches.range(
                filepart.start, filepart.end, predicate=(lambda m: m.initiator.name == "weak_episode")
            )
            weak_dup_matches = matches.range(
                filepart.start, filepart.end, predicate=(lambda m: m.initiator.name == "weak_duplicate")
            )
            if anime_detected:
                other_episodes = matches.range(
                    filepart.start,
                    filepart.end,
                    predicate=(lambda m: m.name == "episode" and m.initiator.name != "weak_duplicate"),
                )
                if weak_matches and (other_episodes or not any(m.name == "season" for m in weak_dup_matches)):
                    to_remove.extend(weak_dup_matches)
                    for match in other_episodes:
                        episode = copy.copy(match)
                        episode.tags = [*episode.tags, "anime"]
                        to_append.append(episode)
                        to_remove.append(match)
            elif weak_dup_matches:
                episodes_in_range = matches.range(
                    filepart.start,
                    filepart.end,
                    predicate=(
                        lambda m: (
                            m.name == "episode"
                            and m.initiator.name == "weak_episode"
                            and m.initiator.children.named("episodeSeparator")
                        )
                    ),
                )
                if not episodes_in_range and not matches.range(
                    filepart.start, filepart.end, predicate=lambda m: "SxxExx" in m.tags
                ):
                    to_remove.extend(weak_matches)
                else:
                    for match in episodes_in_range:
                        if "weak-range" in match.tags:
                            continue
                        episode = copy.copy(match)
                        episode.tags = []
                        to_append.append(episode)
                        to_remove.append(match)

                if episodes_in_range:
                    to_remove.extend(weak_dup_matches)
                    weak_range = next((m for m in episodes_in_range if "weak-range" in m.tags), None)
                    if weak_range:
                        # The number before such a range ends the title: "Mob Psycho 100 - 98-102".
                        to_remove.extend(
                            weak
                            for weak in weak_matches
                            if weak.start < weak_range.start and not weak.initiator.children.named("episodeSeparator")
                        )

        if to_remove or to_append:
            return to_remove, to_append
        return False


class CountValidator(Rule):
    """
    Validate count property and rename it
    """

    priority = VALIDATION
    consequence = [RemoveMatch, RenameMatch("episode_count"), RenameMatch("season_count")]

    properties = {"episode_count": [None], "season_count": [None]}

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        episode_count: list[Match] = []
        season_count: list[Match] = []

        for count in matches.named("count"):
            numbered = self._numbered_by(matches, count)
            if numbered is None:
                to_remove.append(count)
            elif numbered.name == "episode":
                episode_count.append(count)
            else:
                season_count.append(count)
        if to_remove or episode_count or season_count:
            return to_remove, episode_count, season_count
        return False

    @staticmethod
    def _numbered_by(matches: Matches, count: Match) -> Match | None:
        """The episode or season the count belongs to: the last one its own match holds.

        Scoped to the count's match rather than to the nearest neighbour, because another property
        can sit on the linking word itself — "de" is the German language code as much as it is the
        Spanish "of" — and would then hide the number the count completes.
        """
        numbers = matches.range(
            count.initiator.start, count.start, predicate=lambda match: match.name in ("episode", "season")
        )
        return numbers[-1] if numbers else None


class SeePatternRange(Rule):
    """
    Create matches for episode range for SEE pattern. E.g.: Cap.102_104
    """

    priority = RANGE_EXPANSION
    consequence = [RemoveMatch, AppendMatch]

    def __init__(self, range_separators: list[str]) -> None:
        super().__init__()
        self.range_separators = range_separators

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        to_append: list[Match] = []

        for separator in matches.tagged("see-pattern", lambda m: m.name == "episodeSeparator"):
            previous_match = matches.previous(separator, lambda m: m.name == "episode" and "see-pattern" in m.tags, 0)
            next_match = matches.next(separator, lambda m: m.name == "season" and "see-pattern" in m.tags, 0)
            if not next_match:
                continue

            next_match = matches.next(next_match, lambda m: m.name == "episode" and "see-pattern" in m.tags, 0)
            if previous_match and next_match and (separator.value or "").lower() in self.range_separators:
                to_remove.append(next_match)

                for episode_number in range(previous_match.value + 1, next_match.value + 1):
                    match = copy.copy(next_match)
                    match.value = episode_number
                    to_append.append(match)

            to_remove.append(separator)

        if to_remove or to_append:
            return to_remove, to_append
        return False


class AbstractSeparatorRange(Rule):
    """
    Remove separator matches and create matches for season range.
    """

    priority = RANGE_EXPANSION
    consequence = [RemoveMatch, AppendMatch]

    def __init__(self, range_separators: list[str], max_expanded_range: int, property_name: str) -> None:
        super().__init__()
        self.range_separators = range_separators
        self.max_expanded_range = max_expanded_range
        self.property_name = property_name

    def _can_start_range(self, match: Match) -> bool:
        return True

    def _number_before(self, matches: Matches, separator: Match) -> Match | None:
        """The number right before the separator, or before the version that stands between them."""
        version = matches.previous(separator, lambda m: m.name == "version", 0)
        number: Match | None = matches.previous(version or separator, lambda m: m.name == self.property_name, 0)
        return number

    def _values_between(self, first: Match, last: Match) -> range:
        """
        The values a range adds between its ends.

        There are none when the ends are too far apart ("EP01-EP20231105"): the numbers are not a range
        then, and making a match for each value would hang.
        """
        if last.value - first.value > self.max_expanded_range:
            return range(0)
        return range(first.value + 1, last.value)

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        to_append: list[Match] = []

        for separator in matches.named(self.property_name + "Separator"):
            previous_match = self._number_before(matches, separator)
            next_match = matches.next(separator, lambda m: m.name == self.property_name, 0)
            initiator = separator.initiator

            if previous_match and next_match and (separator.value or "").lower() in self.range_separators:
                to_remove.append(next_match)
                for episode_number in self._values_between(previous_match, next_match):
                    match = copy.copy(next_match)
                    match.value = episode_number
                    initiator.children.append(match)
                    to_append.append(match)
                to_append.append(next_match)
            to_remove.append(separator)

        previous_match = None
        sorted_matches = sorted(matches.named(self.property_name), key=lambda x: x.span[0])
        for next_match in sorted_matches:
            if not previous_match and not self._can_start_range(next_match):
                continue
            if previous_match:
                gap = (matches.input_string or "")[previous_match.initiator.end : next_match.initiator.start].lower()
                if gap not in self.range_separators:
                    gap = strip(gap)
                if gap in self.range_separators:
                    initiator = previous_match.initiator
                    for episode_number in self._values_between(previous_match, next_match):
                        match = copy.copy(next_match)
                        match.value = episode_number
                        initiator.children.append(match)
                        to_append.append(match)
                    to_append.append(
                        Match(
                            previous_match.end,
                            next_match.start - 1,
                            name=self.property_name + "Separator",
                            private=True,
                            input_string=matches.input_string,
                        )
                    )
                to_remove.append(next_match)  # Remove and append match to support proper ordering
                to_append.append(next_match)

            previous_match = next_match

        if to_remove or to_append:
            return to_remove, to_append
        return False


class RenameToAbsoluteEpisode(Rule):
    """
    Rename episode to absolute_episodes.

    When two groups of episodes stand next to each other, the one with the higher values is renamed:
        S02E04-06 25-27
        25-27 S02E04-06
        2x04-06  25-27

    Otherwise, the number of three digits or more that starts the name is renamed:
        101-103 Show S02E05 and 101-103 S02E05-E07, but not 101-103 Show, whose range is the only one
        Show Season 2/105, but not 128. Show S02E05, whose number goes back to the title
    """

    priority = MAIN
    consequence = [RenameMatch("absolute_episode"), RemoveMatch]

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        initiators = {
            match.initiator for match in matches.named("episode") if len(match.initiator.children.named("episode")) > 1
        }
        if len(initiators) == 2:
            first, second = sorted(initiators, key=lambda item: item.end)
            if not matches.holes(
                first.end, second.start, predicate=lambda m: (m.raw or "").strip(seps)
            ) and not self._starts_name_before_marker(matches, first, second):
                return self._adjacent_ranges(matches, first, second)
        return self._leading_numbers(matches)

    @staticmethod
    def _starts_name_before_marker(matches: Matches, first: Match, second: Match) -> bool:
        """Whether a range without a marker starts the name, before one that has a marker."""
        return (
            first.name == "weak_episode"
            and second.name != "weak_episode"
            and first.end <= second.start
            and any(filepart.start == first.start for filepart in matches.markers.named("path"))
        )

    @staticmethod
    def _adjacent_ranges(matches: Matches, first: Match, second: Match) -> tuple[list[Match], list[Match]] | None:
        first_range = matches.named("episode", predicate=lambda m: m.initiator == first)
        second_range = matches.named("episode", predicate=lambda m: m.initiator == second)
        if len(first_range) == len(second_range):
            if second_range[0].value > first_range[0].value:
                return second_range, []
            if first_range[0].value > second_range[0].value:
                return first_range, []
        return None

    @staticmethod
    def _leading_numbers(matches: Matches) -> tuple[list[Match], list[Match]]:
        to_rename: list[Match] = []
        to_remove: list[Match] = []
        for filepart in matches.markers.named("path"):
            episodes_ = matches.range(filepart.start, filepart.end, predicate=lambda m: m.name == "episode")
            candidates = matches.starting(filepart.start, predicate=lambda m: m.initiator.name == "weak_episode")
            if not candidates or not episodes_:
                continue
            numbers = [episode for episode in episodes_ if episode.initiator == candidates[0].initiator]
            if len(numbers) > 1:
                if len(numbers) < len(episodes_):
                    to_rename.extend(numbers)
            elif any("SxxExx" in episode.tags for episode in episodes_):
                to_remove.extend(candidates)
            else:
                to_rename.extend(candidates)
        return to_rename, to_remove


class EpisodeNumberSeparatorRange(AbstractSeparatorRange):
    """
    Remove separator matches and create matches for episoderNumber range.

    Runs after :class:`SeePatternRange`, which needs the separators this rule removes.
    """

    def __init__(self, range_separators: list[str], max_expanded_range: int) -> None:
        super().__init__(range_separators, max_expanded_range, "episode")

    def _can_start_range(self, match: Match) -> bool:
        return "weak-episode" not in match.tags or "special-marker" in match.tags


class SeasonSeparatorRange(AbstractSeparatorRange):
    """
    Remove separator matches and create matches for season range.
    """

    def __init__(self, range_separators: list[str], max_expanded_range: int) -> None:
        super().__init__(range_separators, max_expanded_range, "season")

    def _can_start_range(self, match: Match) -> bool:
        return "weak-duplicate" not in match.tags


class AbstractSeasonSeparatorAsEpisode(Rule):
    """
    Shared machinery for reinterpreting a single-hop "season <sep> season" chain as
    season=N, episode=M rather than a season range N..M (#875).

    A subclass supplies the structural evidence (:meth:`applies`) that decides when a given
    ``seasonSeparator`` hop is really an anime "absolute/season - episode" annotation rather
    than a genuine season range/list; this base handles the shared single-hop guard and the
    season -> episode rename once that evidence holds.

    Runs before :class:`SeasonSeparatorRange`, which consumes the separators and expands the range
    these matches would wrongly make.
    """

    priority = SEPARATOR_READING
    consequence = [RemoveMatch, RenameMatch("episode")]

    def candidates(self, matches: Matches) -> Any:
        """The ``seasonSeparator`` matches this subclass cares about."""
        return matches.named("seasonSeparator")

    def applies(self, matches: Matches, separator: Match, next_season: Match) -> bool:
        """Whether this single-hop separator should be reinterpreted as season/episode."""
        raise NotImplementedError

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        to_rename: list[Match] = []
        for separator in self.candidates(matches):
            initiator = separator.initiator
            if len(initiator.children.named("season")) != 2:
                continue
            next_season = matches.next(separator, lambda m: m.name == "season", 0)
            if not next_season:
                continue
            if not self.applies(matches, separator, next_season):
                continue
            to_remove.append(separator)
            to_rename.append(next_season)
        return to_remove, to_rename


class SeasonWordDashEpisode(AbstractSeasonSeparatorAsEpisode):
    """
    Reinterpret a season-word chain's "Season N - EE" as season=N, episode=EE rather than a
    season range N..EE (#875).

    A dash glued directly to both digits ("Season.1-3") keeps reading as a genuine season
    range/list (a common box-set naming convention); a dash surrounded by real separators on
    both sides ("Season 2 - 08") is the anime convention where the number after the dash is the
    episode, not another season bound. Restricted to anime releases: this convention clashes
    with the equally common western box-set range ("The Wire Season 1 - 5"), so it only applies
    when other anime signals (see :meth:`WeakConflictSolver.is_anime`) are present (#920).
    """

    def __init__(self, range_separators: list[str]) -> None:
        super().__init__()
        self.range_separators = range_separators

    def candidates(self, matches: Matches) -> Any:
        return matches.named("seasonSeparator", lambda m: "SxxExx" not in m.tags)

    def applies(self, matches: Matches, separator: Match, next_season: Match) -> bool:
        if (separator.value or "").lower() not in self.range_separators:
            return False
        # A word separator ("to", "a") always needs surrounding separators to tokenize at
        # all ("Season 1 to 3"): it's never "tight", so it always reads as a genuine range.
        if (separator.value or "").isalpha():
            return False
        previous_season = matches.previous(separator, lambda m: m.name == "season", 0)
        if not previous_season:
            return False
        input_string = matches.input_string or ""
        if not input_string[previous_season.end : separator.start]:
            return False  # tight dash: a genuine season range/list
        if not input_string[separator.end : next_season.start]:
            return False
        return WeakConflictSolver.is_anime(matches)


class ParenthesizedSeasonRangeAsEpisode(AbstractSeasonSeparatorAsEpisode):
    """
    A parenthesized "(S<n>-<nn>)" directly after an absolute episode number is season n,
    episode nn, not a season range n..nn (#875): "87 (S4-24)" -- 24 is the per-season episode
    number annotating the absolute count 87, a convention distinct from a bracketed season-pack
    range such as "[S01-07]" (upstream keeps that one a season list).

    Restricted to round parentheses right after a bare episode-like number: a square-bracketed
    "[S01-07]" or a parenthesized range with nothing in front of it is a genuine season range.
    """

    def candidates(self, matches: Matches) -> Any:
        return matches.named("seasonSeparator", lambda m: "SxxExx" in m.tags)

    def applies(self, matches: Matches, separator: Match, next_season: Match) -> bool:
        initiator = separator.initiator
        group = matches.markers.at_match(initiator, lambda m: m.name == "group", 0)
        # EnlargeGroupMatches (processors.py) has already grown the chain match to the
        # group's own span by this priority, so the bracket-wrapped case reads as equal
        # spans rather than the raw off-by-one.
        if not group or group.start != initiator.start or group.end != initiator.end:
            return False
        if (group.raw or "")[:1] != "(" or (group.raw or "")[-1:] != ")":
            return False
        absolute_number = matches.previous(group, lambda m: not m.private and "weak-episode" in m.tags, 0)
        return bool(absolute_number and not (matches.input_string or "")[absolute_number.end : group.start].strip())


class RemoveWeakIfMovie(Rule):
    """
    Remove weak-episode tagged matches if it seems to be a movie.

    A year in the part is a movie signal strong enough to drop the weak readings, whatever the
    requested type: forcing `type=episode` must not turn the leading number of a title into an
    episode ("12.Angry.Men.1957" stays "12 Angry Men" + year 1957). Weak matches carrying an
    explicit marker ("Episodio 13") are numbered on purpose and stay (#939).
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def __init__(self, episode_words: list[str]) -> None:
        super().__init__()
        self.episode_words = episode_words

    def _is_numbered_on_purpose(self, matches: Matches, match: Match) -> bool:
        """Whether the number carries an explicit marker ("Episodio 13", "S01E02") or follows a season word."""
        if "after-season" in match.tags:
            return True
        initiator = match.initiator
        if initiator is not None and (
            initiator.children.named("episodeMarker") or initiator.children.named("seasonMarker")
        ):
            return True

        # The word must sit in the same filepart: a parent directory named "Episode" says nothing
        # about a number in the filename below it.
        filepart = matches.markers.at_match(match, lambda marker: marker.name == "path", 0)
        start = filepart.start if filepart else 0
        preceding = (match.input_string or "")[start : match.start].strip(seps)
        if not preceding:
            return False
        return _SEPS_RE.split(preceding)[-1].lower() in self.episode_words

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        to_ignore: set[Match] = set()
        remove = False
        for filepart in matches.markers.named("path"):
            year = matches.range(filepart.start, filepart.end, predicate=lambda m: m.name == "year", index=0)
            if year:
                remove = True
                next_match = matches.range(year.end, filepart.end, predicate=lambda m: m.private, index=0)
                if (
                    next_match
                    and not matches.holes(year.end, next_match.start, predicate=lambda m: (m.raw or "").strip(seps))
                    and not matches.at_match(next_match, predicate=lambda m: m.name == "year")
                ):
                    to_ignore.add(next_match.initiator)
                    to_ignore.update(
                        weak.initiator for weak in matches.starting(next_match.start, lambda m: "weak-range" in m.tags)
                    )

                to_ignore.update(
                    matches.range(
                        filepart.start,
                        filepart.end,
                        predicate=lambda m: "weak-range" not in m.tags and len(m.children.named("episode")) > 1,
                    )
                )

                to_remove.extend(matches.conflicting(year))
        if remove:
            to_remove.extend(
                matches.tagged(
                    "weak-episode",
                    predicate=(
                        lambda m: (
                            m.initiator not in to_ignore
                            and "anime" not in m.tags
                            and not self._is_numbered_on_purpose(matches, m)
                        )
                    ),
                )
            )

        return to_remove


class RemoveWeak(Rule):
    """
    Remove weak-episode matches which appears after video, source, and audio matches.

    A number with a leading zero behind a spaced dash stays, unless the part holds a year:
    "Title (DVD) - 02 [Group]".

    Runs after :class:`RemoveWeakIfMovie` and :class:`RemoveWeakIfSxxExx`: the first weak episode of
    the part decides for all of them, so it must be one that these rules kept.
    """

    priority = WEAK_EPISODE_REMOVAL
    consequence = RemoveMatch, AppendMatch

    def __init__(self, episode_words: list[str], list_separators: list[str]) -> None:
        super().__init__()
        self.episode_words = episode_words
        self.list_separators = list_separators

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        to_append: list[Match] = []
        for filepart in matches.markers.named("path"):
            weaks = matches.range(filepart.start, filepart.end, predicate=lambda m: "weak-episode" in m.tags)
            if weaks:
                weak = weaks[0]
                previous = matches.previous(
                    weak,
                    predicate=lambda m: (
                        m.name
                        in (
                            "audio_codec",
                            "screen_size",
                            "streaming_service",
                            "source",
                            "video_profile",
                            "audio_channels",
                            "audio_profile",
                        )
                    ),
                    index=0,
                )
                if previous and not matches.holes(
                    previous.end, weak.start, predicate=lambda m: (m.raw or "").strip(seps)
                ):
                    if self._is_dashed_number(matches, filepart, previous, weak):
                        to_remove.extend(self._out_of_list(matches, weaks))
                        continue
                    if (previous.raw or "").lower() in self.episode_words:
                        try:
                            episode = copy.copy(weak)
                            episode.name = "episode"
                            episode.value = int(weak.value)
                            episode.start = previous.start
                            episode.private = False
                            episode.tags = []

                            to_append.append(episode)
                        except ValueError:
                            pass

                    to_remove.extend(weaks)
        if to_remove or to_append:
            return to_remove, to_append
        return False

    def _out_of_list(self, matches: Matches, weaks: list[Match]) -> list[Match]:
        """The numbers that do not go on with the list of two-digit numbers that the first one starts."""
        input_string = matches.input_string or ""
        end = weaks[0].initiator.end
        for index, weak in enumerate(weaks):
            if weak.start < end:
                continue
            separator = input_string[end : weak.start].strip(seps_no_groups + "&,").lower()
            if (separator and separator not in self.list_separators) or not re.match(
                r"[0-9]{2}(?![0-9])", input_string[weak.start :]
            ):
                return weaks[index:]
            end = weak.initiator.end
        return []

    @staticmethod
    def _is_dashed_number(matches: Matches, filepart: Match, previous: Match, weak: Match) -> bool:
        """Whether the number is one of two digits with a leading zero, behind a spaced dash."""
        input_string = matches.input_string or ""
        return (
            bool(re.match(r"0[0-9](?![0-9])", input_string[weak.start :]))
            and bool(re.search(r"[ ._]-[ ._]", input_string[previous.end : weak.start]))
            and not matches.range(filepart.start, filepart.end, lambda m: m.name == "year", 0)
        )


class RemoveMisleadingLoneDigitEpisode(Rule):
    """
    Remove a lone digit read as an episode while it plainly numbers something else.

    Only a forced `type=episode` reads a single digit as an episode, and that pattern fires
    wherever a digit sits — including inside a release group, in a parent directory, or in the
    tail of a title — where it then evicts whatever owned that span. Such a digit is discarded
    when it cannot be part of the episode numbering: quoted in a bracketed group, sitting in a
    non-final path part, behind the dot of a decimal number, or unable to extend a marked episode
    list (a list grows rightwards from its marker and stays glued to it, as in "E01 02 03")
    (#943, #948).

    Runs before anything is carved out of the name (rebulk executes rules by decreasing priority),
    so the freed span goes back to the title instead of leaving a hole behind.
    """

    priority = BEFORE_CONFLICT_SOLVER
    dependency = NumberAfterSeasonWord
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return bool(context and context.get("type") == "episode")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        fileparts = matches.markers.named("path")
        for index, filepart in enumerate(fileparts):
            episodes_ = sorted(
                matches.range(filepart.start, filepart.end, predicate=lambda m: m.name == "episode"),
                key=lambda m: (m.start, m.end),
            )
            in_final_part = index == len(fileparts) - 1
            misplaced = [
                episode
                for episode in episodes_
                if self._is_lone_digit(episode)
                and (
                    self._numbers_something_else(matches, episode, in_final_part)
                    or self._fraction_of_a_number(matches, episode)
                )
            ]
            kept = [episode for episode in episodes_ if episode not in misplaced]
            misplaced.extend(self._detached_from_list(kept))

            for episode in misplaced:
                to_remove.extend(self._whole_match(matches, episode))

        return to_remove

    @staticmethod
    def _is_lone_digit(episode: Match) -> bool:
        return "weak-episode" in episode.tags and "after-season" not in episode.tags and len(episode.raw or "") == 1

    @staticmethod
    def _numbers_something_else(matches: Matches, episode: Match, in_final_part: bool) -> bool:
        """A digit numbering a parent directory ("/Volumes/data-1/…") or a quoted group ("[t.3.3.d]")."""
        quoted = matches.markers.at_match(episode, lambda marker: marker.name == "group", 0)
        return not in_final_part or bool(quoted)

    @staticmethod
    def _fraction_of_a_number(matches: Matches, episode: Match) -> bool:
        """A digit behind the dot of a decimal number ("02.5"): a half episode, not a second one.
        Not when the number in front of the dot belongs to a title (#966): an expected_title can
        match up to that number ("Foo.2" titled "Foo 2"), and the digit behind the dot then
        numbers the episode, not the fraction of the title's own number."""
        before = (episode.input_string or "")[: episode.start]
        if not (len(before) > 1 and before[-1] == "." and before[-2].isdigit()):
            return False
        return not matches.at_index(episode.start - 2, predicate=lambda m: m.name == "title")

    @classmethod
    def _detached_from_list(cls, episodes_: list[Match]) -> list[Match]:
        """Lone digits that cannot extend the marked episode list of their filepart."""
        anchor = next((episode for episode in episodes_ if "weak-episode" not in episode.tags), None)
        if anchor is None:
            return []

        detached: list[Match] = []
        previous = anchor
        for episode in episodes_:
            if episode.end <= anchor.start:
                if cls._is_lone_digit(episode):
                    detached.append(episode)
                continue

            between = (episode.input_string or "")[previous.end : episode.start].strip(seps)
            if between and cls._is_lone_digit(episode):
                detached.append(episode)
            else:
                previous = episode

        return detached

    @staticmethod
    def _whole_match(matches: Matches, episode: Match) -> list[Match]:
        """The match and the private ones holding its span, so the freed text becomes a hole again."""
        return matches.range(
            episode.start,
            episode.end,
            predicate=lambda m: "weak-episode" in m.tags and m.start >= episode.start and m.end <= episode.end,
        )


class RemoveWeakIfSxxExx(Rule):
    """
    Remove weak-episode tagged matches if SxxExx pattern is matched.

    Weak episodes at beginning of filepart are kept, with their range.
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        for filepart in matches.markers.named("path"):
            if matches.range(filepart.start, filepart.end, predicate=lambda m: not m.private and "SxxExx" in m.tags):
                has_explicit_episode = bool(
                    matches.range(
                        filepart.start,
                        filepart.end,
                        predicate=lambda m: not m.private and m.name == "episode" and "weak-episode" not in m.tags,
                    )
                )
                for match in matches.range(filepart.start, filepart.end, predicate=lambda m: "weak-episode" in m.tags):
                    if "special-marker" in match.tags and not has_explicit_episode:
                        continue
                    if match.initiator.start != filepart.start or match.initiator.name != "weak_episode":
                        to_remove.append(match)
        return to_remove


class RemoveInvalidSeason(Rule):
    """
    Remove invalid season matches.
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        for filepart in matches.markers.named("path"):
            strong_season = matches.range(
                filepart.start,
                filepart.end,
                index=0,
                predicate=lambda m: m.name == "season" and not m.private and "SxxExx" in m.tags,
            )
            if strong_season and strong_season.initiator.children.named("episode"):
                for season in matches.range(
                    strong_season.end, filepart.end, predicate=lambda m: m.name == "season" and not m.private
                ):
                    # remove weak season or seasons without episode matches
                    if "SxxExx" not in season.tags or not season.initiator.children.named("episode"):
                        if season.initiator:
                            to_remove.append(season.initiator)
                            to_remove.extend(season.initiator.children)
                        else:
                            to_remove.append(season)

        return to_remove


class RemoveInvalidEpisode(Rule):
    """
    Remove invalid episode matches.
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        for filepart in matches.markers.named("path"):
            strong_episode = matches.range(
                filepart.start,
                filepart.end,
                index=0,
                predicate=lambda m: m.name == "episode" and not m.private and "SxxExx" in m.tags,
            )
            if strong_episode:
                strong_ep_marker = RemoveInvalidEpisode.get_episode_prefix(matches, strong_episode)
                for episode in matches.range(
                    strong_episode.end, filepart.end, predicate=lambda m: m.name == "episode" and not m.private
                ):
                    ep_marker = RemoveInvalidEpisode.get_episode_prefix(matches, episode)
                    if strong_ep_marker and ep_marker and strong_ep_marker.value.lower() != ep_marker.value.lower():
                        if episode.initiator:
                            to_remove.append(episode.initiator)
                            to_remove.extend(episode.initiator.children)
                        else:
                            to_remove.append(ep_marker)
                            to_remove.append(episode)

        return to_remove

    @staticmethod
    def get_episode_prefix(matches: Matches, episode: Match) -> Any:
        """
        Return episode prefix: episodeMarker or episodeSeparator
        """
        return matches.previous(episode, index=0, predicate=lambda m: m.name in ("episodeMarker", "episodeSeparator"))


class RemoveWeakDuplicate(Rule):
    """
    Keep only the last season and episode number written as one, for example The 100.109

    The numbers of its range are kept with it: 105-08.
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        for filepart in matches.markers.named("path"):
            weaks = matches.range(filepart.start, filepart.end, predicate=lambda m: "weak-duplicate" in m.tags)
            last = next((weak.initiator for weak in reversed(weaks) if not weak.private), None)
            if last:
                to_remove.extend(weak for weak in weaks if weak.initiator != last)
        return to_remove


class EpisodeDetailValidator(Rule):
    """
    Validate episode_details if they are detached or next to season or episode.

    Runs before :class:`AudioValidatorRule`: a false audio match next to the detail still counts as
    the neighbour that detaches it from the season or the episode ("S01-S10 + Movies + Specials").
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []
        for detail in matches.named("episode_details"):
            if (
                not seps_surround(detail)
                and not matches.previous(detail, lambda match: match.name in ["season", "episode"])
                and not matches.next(detail, lambda match: match.name in ["season", "episode"])
            ):
                ret.append(detail)
        return ret


class RemoveDetachedEpisodeNumber(Rule):
    """
    If multiple episodes are found, remove the ones that don't belong.

    A single digit standing before every other number and not consecutive to the next one is a
    part/season digit glued to the title (Fairy Tail 2 - 16-20), not an episode.

    Two numbers linked as a range (01v2-103v2) both belong: neither check applies to them.

    Then, when exactly two isolated numbers remain and the release is anime, the larger one is
    removed: it's either a number embedded in the title (Mob Psycho 100 - 09) or a duplicated
    absolute episode count in parentheses (Fairy Tail 2 - 52 (227)). Outside anime, two isolated
    non-consecutive numbers are a legitimate two-episode list (Show 12 - 24).

    Both checks run in sequence so the result doesn't depend on whether the title digit was
    matched as an episode, which only happens when the type is forced to episode.

    A number glued to the title and followed by a dash then a creditless opening/ending marker
    ends the title (86 - NCOP01, Mob Psycho 100 - NCED01): the marker holds the episode slot, so
    the number has no episode to number. A number behind its own dash (Show - 12 - NCED) keeps
    the episode slot.
    """

    priority = VALIDATION
    consequence = RemoveMatch
    dependency = [RemoveWeakIfSxxExx, RemoveWeakDuplicate]

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []

        episode_numbers: list[Match] = []
        episode_values: set[Any] = set()
        for match in matches.named("episode", lambda m: not m.private and "weak-episode" in m.tags):
            if match.value not in episode_values:
                episode_numbers.append(match)
                episode_values.add(match.value)

        episode_numbers = sorted(episode_numbers, key=lambda m: m.value)

        outliers: list[Match] = [match for match in episode_numbers if self._ends_title_before_credits(matches, match)]
        episode_numbers = [match for match in episode_numbers if match not in outliers]
        if self._is_title_digit(episode_numbers) and not self._are_linked(*episode_numbers[:2]):
            outliers.append(episode_numbers.pop(0))
        if (
            len(episode_numbers) == 2
            and not self._are_linked(*episode_numbers)
            and episode_numbers[1].value - episode_numbers[0].value != 1
            and WeakConflictSolver.is_anime(matches)
        ):
            outliers.append(episode_numbers[1])

        for outlier in outliers:
            parent: Match | None = outlier
            while parent:
                ret.append(parent)
                parent = parent.parent
        return ret

    @staticmethod
    def _ends_title_before_credits(matches: Matches, episode: Match) -> bool:
        input_string = episode.input_string or ""
        credits = matches.next(episode, predicate=lambda m: m.name == "other" and m.value in _CREDITS_VALUES, index=0)
        if not credits:
            return False
        gap = input_string[episode.end : credits.start]
        if gap.strip(seps) or "-" not in gap:
            return False
        filepart = matches.markers.at_match(episode, lambda marker: marker.name == "path", 0)
        before = input_string[filepart.start if filepart else 0 : episode.start]
        return not before.rstrip(seps.replace("-", "")).endswith("-")

    @staticmethod
    def _are_linked(first: Match, second: Match) -> bool:
        """Whether only a version and a range separator stand between the numbers ("1v2-3")."""
        return bool(_EPISODE_LINK_RE.fullmatch((first.input_string or "")[first.end : second.start]))

    @staticmethod
    def _is_title_digit(episode_numbers: list[Match]) -> bool:
        if len(episode_numbers) < 2:
            return False
        smallest, following = episode_numbers[0], episode_numbers[1]
        return (
            len(smallest.raw or "") == 1
            and following.value - smallest.value != 1
            and all(smallest.start < match.start for match in episode_numbers[1:])
        )


class VersionValidator(Rule):
    """
    Validate version if previous match is episode or if surrounded by separators.
    """

    priority = VALIDATION
    dependency = [RemoveWeakIfMovie, RemoveWeakIfSxxExx]
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []
        for version in matches.named("version"):
            episode_number = matches.previous(version, lambda match: match.name == "episode", 0)
            if not episode_number and not seps_surround(version.initiator):
                ret.append(version)
        return ret


class EpisodeSingleDigitValidator(Rule):
    """
    Remove single digit episode when inside a group that doesn't own title.
    """

    priority = MAIN
    dependency = [TitleFromPosition]

    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []
        for episode in matches.named("episode", lambda match: len(match.initiator) == 1):
            group = matches.markers.at_match(episode, lambda marker: marker.name == "group", index=0)
            if group and not matches.range(group.span[0], group.span[1], predicate=lambda match: match.name == "title"):
                ret.append(episode)
        return ret


class FansubEpisodeNumber(Rule):
    """
    Read the digit that ends the title of a fansub release as its episode.

    "Title 2 [88F4F7F0]", "[Group] Title - 2v2" and "[Group] Title (9)": the checksum or the leading
    group in brackets says that the name is a fansub release. A number of several digits is already
    read as the episode. The digit stays in the title when it numbers something else ("Title Movie 2",
    "Title 2 [Movie 1080p]", "Title 1 & 2", "Title 3.0") and when a folder has the same title.
    """

    priority = TITLE_EXTENSION
    consequence = [RemoveMatch, AppendMatch]

    properties = {"episode": [None], "version": [None]}

    number = rf"(?P<episode>[0-9])(?:v(?P<version>[0-9]{{1,{COUNTER_MAX_DIGITS}}}))?"
    end_of_title_re = re.compile(r"[\s._-]*(?:(?P<words>.*[^\s._&+,-])[ ._]+(?:-[ ._]+)?)?" + number, re.IGNORECASE)
    in_parentheses_re = re.compile(r"\(" + number + r"\)", re.IGNORECASE)
    word_re = re.compile(r"[^\W\d_]+|\d+")

    def __init__(self, seps: str, number_words: list[str], release_words: list[str]) -> None:
        super().__init__()
        self.seps = seps
        self.number_words = number_words
        self.release_words = release_words

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "episode") and not (context and context.get("type") == "movie")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        filepart = matches.markers.named("path", index=-1)
        if not filepart or matches.range(filepart.start, filepart.end, self._is_numbered):
            return False
        titles = matches.range(filepart.start, filepart.end, self._is_title)
        if not titles or not self._is_fansub(matches, filepart, titles[0]):
            return False
        title = titles[-1]
        if matches.markers.at_match(title, lambda marker: marker.name == "group", 0):
            return False

        input_string = matches.input_string or ""
        extension = matches.range(title.end, filepart.end, lambda m: m.name == "container" and "extension" in m.tags, 0)
        end = extension.start if extension else filepart.end
        after = input_string[title.end : end].lstrip(self.seps)
        if after and after[0] not in "([{":
            return False
        tags = after
        for checksum in matches.range(title.end, end, lambda m: m.name == "crc32"):
            tags = tags.replace(checksum.raw or "", "")
        if any(word in self.release_words for word in self._words(tags)):
            return False

        raw = (title.raw or "").rstrip(self.seps)
        quoted = self.in_parentheses_re.match(after)
        if quoted:
            following = after[quoted.end() :].lstrip(self.seps)
            if (following and following[0] not in "([{") or self._ends_with_number_word(raw):
                return False
            numbers = self._numbers(quoted, end - len(after), matches)
            return matches.range(numbers[0].start, numbers[-1].end, lambda m: m.name == "release_group"), numbers

        found = self.end_of_title_re.fullmatch(raw)
        if not found or "expected" in title.tags:
            return False
        numbers = self._numbers(found, title.start, matches)
        words = found.group("words")
        if not words:
            if title is titles[0] or self._ends_with_number_word(titles[-2].raw or ""):
                return False
            return [title], numbers
        if (
            re.search(r"[0-9]\.[0-9]", raw[found.end("words") - 1 :])
            or self._ends_with_number_word(words)
            or self._is_title_of_a_folder(matches, filepart, raw)
        ):
            return False
        if title.name == "episode_title":
            series = matches.named("title", index=0)
            repeated = series and self._words(series.raw or "") == self._words(words)
            return ([title], numbers) if repeated else False
        name = copy.copy(title)
        name.end = title.start + found.end("words")
        return [title], [name, *numbers]

    @staticmethod
    def _is_numbered(match: Match) -> bool:
        return match.name in (
            "season", "episode", "absolute_episode", "year", "date", "film", "bonus", "part", "volume", "cd", "disc"
        ) or (match.name == "other" and match.value == "Complete")  # fmt: skip

    @staticmethod
    def _is_title(match: Match) -> bool:
        return match.name in ("title", "alternative_title", "episode_title")

    @staticmethod
    def _is_fansub(matches: Matches, filepart: Match, title: Match) -> bool:
        def is_leading_group(match: Match) -> bool:
            return match.name == "release_group" and ("anime" in match.tags or "expected" in match.tags)

        return bool(
            matches.range(filepart.start, filepart.end, lambda m: m.name == "crc32", 0)
            or matches.range(filepart.start, title.start, is_leading_group, 0)
        )

    def _words(self, text: str) -> list[str]:
        return [match.group().lower() for match in self.word_re.finditer(text)]

    def _ends_with_number_word(self, text: str) -> bool:
        words = self._words(text)
        return bool(words) and words[-1] in [*self.number_words, *self.release_words]

    def _is_title_of_a_folder(self, matches: Matches, filepart: Match, title: str) -> bool:
        words = " ".join(self._words(title))
        return any(
            f" {words} " in f" {' '.join(self._words(folder.raw or ''))} "
            for folder in matches.markers.named("path")
            if folder.start < filepart.start
        )

    @staticmethod
    def _numbers(found: re.Match[str], offset: int, matches: Matches) -> list[Match]:
        return [
            Match(
                offset + found.start(name),
                offset + found.end(name),
                name=name,
                value=int(found.group(name)),
                input_string=matches.input_string,
            )
            for name in ("episode", "version")
            if found.group(name)
        ]


class RenameToDiscMatch(Rule):
    """
    Rename episodes detected with an episodeMarker of the discs to `disc`.
    """

    priority = MAIN
    consequence = [RenameMatch("disc"), RenameMatch("discMarker"), RemoveMatch]

    def __init__(self, disc_markers: list[str]) -> None:
        super().__init__()
        self.disc_marker_re = re.compile(build_or_pattern(disc_markers), re.IGNORECASE)

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        discs: list[Match] = []
        markers: list[Match] = []
        to_remove: list[Match] = []

        disc_disabled = is_disabled(context, "disc")

        for marker in matches.named("episodeMarker", predicate=lambda m: self.disc_marker_re.fullmatch(m.value)):
            if disc_disabled:
                to_remove.append(marker)
                to_remove.extend(marker.initiator.children)
                continue

            markers.append(marker)
            discs.extend(sorted(marker.initiator.children.named("episode"), key=lambda m: m.value))

        if discs or markers or to_remove:
            return discs, markers, to_remove
        return False
