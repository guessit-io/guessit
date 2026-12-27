#!/usr/bin/env python
"""
title property
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from rebulk import AppendMatch, AppendTags, Rebulk, RemoveMatch, Rule
from rebulk.formatters import formatters
from rebulk.match import Match
from rebulk.remodule import re

from ...reutils import build_or_pattern
from ..common import seps, title_seps
from ..common.comparators import marker_sorted
from ..common.expected import build_expected_function
from ..common.formatters import cleanup, reorder_title
from ..common.pattern import is_disabled
from ..common.priorities import MAIN, POST_PROCESSING, TITLE_EXTENSION, TITLE_FALLBACK, VALIDATION
from ..common.validators import has_value, seps_surround
from ..common.words import iter_words
from .film import FilmTitleRule
from .language import (
    NON_SPECIFIC_LANGUAGES,
    SubtitleExtensionRule,
    SubtitlePrefixLanguageRule,
    SubtitleSuffixLanguageRule,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from rebulk.match import Matches

# Tags that mark a country/other match as a recognized release tag (edition, scene or
# streaming-service keyword) rather than a real title word — such a token must never be
# relabelled as the title even when it sits at the title position.
RELEASE_TAG_MARKERS = ("release-group-prefix", "streaming_service.prefix", "streaming_service.suffix")

# A dash with separators on both sides ("Spa - Movie", "Spa_-_Movie", "Spa.-.Movie"):
# the language code is a prefix, not the first title word.
_NON_DASH_SEPS = re.escape(seps.replace("-", "").replace("/", "").replace("\\", ""))
WORD_RE = re.compile(r"[^\W_]+")
DASH_SEPARATOR_RE = re.compile(rf"[{_NON_DASH_SEPS}]+-[{_NON_DASH_SEPS}]+")

# Non-Latin scripts used for original-language titles glued in front of a romanized title
# (CJK, kana, hangul, Cyrillic, Greek, Arabic, Hebrew, Thai, fullwidth forms). Latin-1 accented
# letters (à, ñ, …) are deliberately excluded — they are Latin-script title characters.
NON_LATIN_SCRIPT_RE = re.compile(
    r"[Ͱ-ϿЀ-ӿ֐-׿؀-ۿ฀-๿"
    r"　-〿぀-ヿ㐀-䶿一-鿿가-힯＀-￯]"
)


def title(
    config: dict[str, Any],
    episodes_config: dict[str, Any],
    ambiguous_title_words: frozenset[str] = frozenset(),
    forbidden_group_names: frozenset[str] = frozenset(),
) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :param episodes_config: rule configuration of the episodes, for their markers
    :type episodes_config: dict
    :param forbidden_group_names: words that are no release group alone in brackets
    :type forbidden_group_names: frozenset
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    articles = frozenset(config["articles"])
    title_stop_words = frozenset(config["title_stop_words"])
    bracket_tags = frozenset(config["bracket_tags"])
    leading_title_words = frozenset(config["leading_title_words"])
    markers = [
        marker
        for key in ("season_markers", "season_ep_markers", "disc_markers", "episode_markers")
        for marker in episodes_config[key]
    ]

    rebulk = Rebulk(disabled=lambda context: is_disabled(context, "title"))
    rebulk.rules(
        CountryNameInTitle(title_stop_words),
        CountryAtTitlePosition,
        TitleWordAtTitlePosition,
        TitleFromPosition(ambiguous_title_words),
        PreferTitleWithYear,
        ExtendLoneArticleTitle(articles, markers),
        PropertyAtTitlePositionAsTitle(leading_title_words, markers),
        BracketedTitle(bracket_tags, forbidden_group_names),
        KeepTrailingStopWordTitle(title_stop_words),
        SplitOriginalScriptTitle,
    )

    expected_title = build_expected_function("expected_title")

    rebulk.functional(
        expected_title,
        name="title",
        tags=["expected", "title"],
        validator=seps_surround,
        formatter=formatters(cleanup, reorder_title),
        conflict_solver=lambda match, other: other,
        disabled=lambda context: not context.get("expected_title"),
    )

    return rebulk


class TitleBaseRule(Rule):
    """
    Add title match in existing matches
    """

    priority = MAIN
    consequence = [AppendMatch, RemoveMatch]

    def __init__(
        self,
        match_name: str,
        match_tags: list[str] | None = None,
        alternative_match_name: str | None = None,
        ambiguous_title_words: frozenset[str] = frozenset(),
    ) -> None:
        super().__init__()
        self.match_name = match_name
        self.match_tags = match_tags
        self.alternative_match_name = alternative_match_name
        self.ambiguous_title_words = ambiguous_title_words

    def hole_filter(self, hole: Match, matches: Matches) -> bool:
        """
        Filter holes for titles.
        :param hole:
        :type hole:
        :param matches:
        :type matches:
        :return:
        :rtype:
        """
        return True

    def filepart_filter(self, filepart: Match, matches: Matches) -> bool:
        """
        Filter filepart for titles.
        :param filepart:
        :type filepart:
        :param matches:
        :type matches:
        :return:
        :rtype:
        """
        return True

    def holes_process(self, holes: list[Match], matches: Matches) -> list[Match]:
        """
        process holes
        :param holes:
        :type holes:
        :param matches:
        :type matches:
        :return:
        :rtype:
        """
        cropped_holes: list[Match] = []
        group_markers = matches.markers.named("group")
        for group_marker in group_markers:
            path_marker = matches.markers.at_match(group_marker, predicate=lambda m: m.name == "path", index=0)
            if path_marker and path_marker.span == group_marker.span:
                group_markers.remove(group_marker)

        for hole in holes:
            cropped_holes.extend(hole.crop(group_markers))

        return cropped_holes

    @staticmethod
    def _hole_has_title_text(hole: Match, ignored_matches: list[Match]) -> bool:
        """
        Whether a title hole holds any real title text once the ignored matches
        (languages/countries) are removed. A hole fully covered by ignored matches
        is just a language/country enumeration, not a title.
        """
        input_string = hole.input_string or ""
        covered: set[int] = set()
        for ignored in ignored_matches:
            covered.update(range(ignored.start, ignored.end))
        return any(index not in covered and input_string[index] not in seps for index in range(hole.start, hole.end))

    @staticmethod
    def is_ignored(match: Match) -> bool:
        """
        Ignore matches when scanning for title (hole).

        Full word language and countries won't be ignored if they are uppercase.
        """
        return not (len(match) > 3 and match.raw is not None and match.raw.isupper()) and match.name in (
            "language",
            "country",
            "episode_details",
        )

    def should_keep(
        self, match: Match, to_keep: list[Match], matches: Matches, filepart: Match, hole: Match, starting: bool
    ) -> Any:
        """
        Check if this match should be accepted when ending or starting a hole.
        :param match:
        :type match:
        :param to_keep:
        :type to_keep: list[Match]
        :param matches:
        :type matches: Matches
        :param hole: the filepart match
        :type hole: Match
        :param hole: the hole match
        :type hole: Match
        :param starting: true if match is starting the hole
        :type starting: bool
        :return:
        :rtype:
        """
        if match.name in ("language", "country"):
            # Keep language if exactly matching the hole.
            if len(hole.value) == len(match.raw or ""):
                return True

            # Keep language if other languages exists in the filepart.
            outside_matches = filepart.crop(hole)
            other_languages: list[Match] = []
            for outside in outside_matches:
                other_languages.extend(
                    matches.range(
                        outside.start,
                        outside.end,
                        lambda c_match: (
                            c_match.name == match.name
                            and c_match not in to_keep
                            and c_match.value not in NON_SPECIFIC_LANGUAGES
                        ),
                    )
                )

            if (
                starting
                and match.name == "language"
                and match.raw is not None
                and match.raw.lower() in self.ambiguous_title_words
            ):
                # An ambiguous code ("Spa") is also a word: read it as the first
                # title word unless it belongs to a language run, i.e. another
                # language tag right next to it (only separators in between) or
                # a " - " separator after it. A language tag further along the
                # file part ("Spa Weekend 2026 ENG") does not make a run.
                input_string = hole.input_string or ""

                def adjacent_language(candidate: Match) -> bool:
                    if candidate is match or candidate.name != "language" or candidate.value in NON_SPECIFIC_LANGUAGES:
                        return False
                    if candidate.start >= match.end:
                        gap = input_string[match.end : candidate.start]
                    elif candidate.end <= match.start:
                        gap = input_string[candidate.end : match.start]
                    else:
                        return False
                    return bool(gap) and all(char in seps for char in gap)

                other_language = matches.range(filepart.start, filepart.end, adjacent_language)
                separated = DASH_SEPARATOR_RE.match(input_string, match.end, filepart.end) is not None
                return bool(other_language or separated)

            if not other_languages and (not starting or len(match.raw or "") <= 3):
                return True

        return False

    def should_remove(
        self, match: Match, matches: Matches, filepart: Match, hole: Match, context: dict[str, Any] | None
    ) -> bool:
        """
        Check if this match should be removed after beeing ignored.
        :param match:
        :param matches:
        :param filepart:
        :param hole:
        :return:
        """
        if context and context.get("type") == "episode" and match.name == "episode_details":
            return match.start >= hole.start and match.end <= hole.end
        return True

    def check_titles_in_filepart(
        self,
        filepart: Match,
        matches: Matches,
        context: dict[str, Any] | None,
        additional_ignored: Callable[[Match], bool] | None = None,
    ) -> Any:
        """
        Find title in filepart (ignoring language)
        """
        start, end = filepart.span

        holes = matches.holes(
            start,
            end + 1,
            formatter=formatters(cleanup, reorder_title),
            ignore=self.is_ignored
            if additional_ignored is None
            else lambda m: self.is_ignored(m) or additional_ignored(m),
            predicate=lambda m: m.value,
        )

        holes = self.holes_process(holes, matches)

        for hole in holes:
            if not hole or not self.hole_filter(hole, matches):
                continue

            to_remove: list[Match] = []
            to_keep: list[Match] = []

            ignored_matches = matches.range(hole.start, hole.end, self.is_ignored)

            # A hole made up entirely of languages/countries is not a real title
            # (e.g. "Ita Eng" between codecs, #751): keep the languages rather than
            # fabricating a title out of them and deleting them. episode_details
            # ("Pilot", "Special") are excluded: those legitimately become episode_title.
            if (
                ignored_matches
                and all(ignored.name in ("language", "country") for ignored in ignored_matches)
                and not self._hole_has_title_text(hole, ignored_matches)
            ):
                continue

            if ignored_matches:
                for ignored_match in reversed(ignored_matches):
                    # Closure consumed within this iteration; late binding (B023) is intentional.
                    trailing = matches.chain_before(hole.end, seps, predicate=lambda m: m == ignored_match)  # noqa: B023
                    if trailing:
                        should_keep = self.should_keep(ignored_match, to_keep, matches, filepart, hole, False)
                        if should_keep:
                            try:
                                append, crop = should_keep
                            except TypeError:
                                append, crop = should_keep, should_keep
                            if append:
                                to_keep.append(ignored_match)
                            if crop:
                                hole.end = ignored_match.start

                for ignored_match in ignored_matches:
                    if ignored_match not in to_keep:
                        starting = matches.chain_after(hole.start, seps, predicate=lambda m: m == ignored_match)  # noqa: B023
                        if starting:
                            should_keep = self.should_keep(ignored_match, to_keep, matches, filepart, hole, True)
                            if should_keep:
                                try:
                                    append, crop = should_keep
                                except TypeError:
                                    append, crop = should_keep, should_keep
                                if append:
                                    to_keep.append(ignored_match)
                                if crop:
                                    hole.start = ignored_match.end

            for match in ignored_matches:
                if self.should_remove(match, matches, filepart, hole, context):
                    to_remove.append(match)
            for keep_match in to_keep:
                if keep_match in to_remove:
                    to_remove.remove(keep_match)

            if hole and hole.value:
                hole.name = self.match_name
                hole.tags = list(self.match_tags or [])
                if self.alternative_match_name and not is_disabled(context, self.alternative_match_name):
                    # Split and keep values that can be a title
                    titles = hole.split(title_seps, lambda m: m.value)
                    for title_match in list(titles[1:]):
                        previous_title = titles[titles.index(title_match) - 1]
                        separator = (matches.input_string or "")[previous_title.end : title_match.start]
                        if (
                            len(separator) == 1
                            and separator == "-"
                            and previous_title.raw is not None
                            and previous_title.raw[-1] not in seps
                            and title_match.raw is not None
                            and title_match.raw[0] not in seps
                        ):
                            titles[titles.index(title_match) - 1].end = title_match.end
                            titles.remove(title_match)
                        else:
                            title_match.name = self.alternative_match_name

                else:
                    titles = [hole]
                return titles, to_remove
        return None

    def _serie_name_filepart(self, matches: Matches, fileparts: list[Match]) -> Match | None:
        # Try to get show title from subdirectory of a season only directory (Show Name/Season 1/episode_title.avi)
        for index in range(len(fileparts) - 1):
            if index == 0:
                continue
            filepart = fileparts[index]
            filepart_matches = [m for m in matches.range(filepart.start, filepart.end) if not m.private]
            if (
                len(filepart_matches) == 1
                and filepart_matches[0].name == "season"
                and (
                    filepart_matches[0].span == filepart.span
                    or (filepart_matches[0].parent and filepart_matches[0].parent.span == filepart.span)
                )
            ):
                # Filepath match season match exactly
                return fileparts[index + 1]
        return None

    def _serie_name_filepart_match(
        self,
        matches: Matches,
        context: dict[str, Any] | None,
        serie_name_filepart: Match,
        to_append: list[Match],
        to_remove: list[Match],
    ) -> Any:
        def serie_name_filepart_ignored(match: Match) -> bool:
            return any(tag.startswith("weak-") for tag in match.tags)

        titles = self.check_titles_in_filepart(serie_name_filepart, matches, context, serie_name_filepart_ignored)
        if titles:
            titles, to_remove_c = titles
            if len(titles) == 1:
                to_append.extend(titles)
                to_remove.extend(to_remove_c)
                return titles[0]
        return None

    def _year_fileparts(self, matches: Matches, fileparts: list[Match]) -> list[Match]:
        year_fileparts: list[Match] = []
        for filepart in fileparts:
            year_match = matches.range(filepart.start, filepart.end, lambda match: match.name == "year", 0)
            if year_match:
                year_fileparts.append(filepart)
        return year_fileparts

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_append: list[Match] = []
        to_remove: list[Match] = []

        if matches.named(self.match_name, lambda match: "expected" in match.tags):
            return False

        fileparts = [
            filepart
            for filepart in list(marker_sorted(matches.markers.named("path"), matches))
            if self.filepart_filter(filepart, matches)
        ]

        serie_name_filepart = self._serie_name_filepart(matches, fileparts)

        serie_name_filepath_match = None
        if serie_name_filepart:
            serie_name_filepath_match = self._serie_name_filepart_match(
                matches, context, serie_name_filepart, to_append, to_remove
            )

        # Force inclusion of fileparts containing the year
        year_fileparts = self._year_fileparts(matches, fileparts)

        for filepart in fileparts:
            with contextlib.suppress(ValueError):
                year_fileparts.remove(filepart)
            titles = self.check_titles_in_filepart(filepart, matches, context)
            if titles:
                titles, to_remove_c = titles
                if serie_name_filepath_match:
                    for title_match in titles:
                        if title_match.value != serie_name_filepath_match.value:
                            title_match.name = "episode_title"
                to_append.extend(titles)
                to_remove.extend(to_remove_c)
                break

        # Add title match in all fileparts containing the year.
        for filepart in year_fileparts:
            titles = self.check_titles_in_filepart(filepart, matches, context)
            if titles:
                titles, to_remove_c = titles
                to_append.extend(titles)
                to_remove.extend(to_remove_c)

        if to_append or to_remove:
            return to_append, to_remove
        return False


class TitleFromPosition(TitleBaseRule):
    """
    Add title match in existing matches
    """

    dependency = [FilmTitleRule, SubtitlePrefixLanguageRule, SubtitleSuffixLanguageRule, SubtitleExtensionRule]

    properties = {"title": [None], "alternative_title": [None]}

    def __init__(self, ambiguous_title_words: frozenset[str] = frozenset()) -> None:
        super().__init__("title", ["title"], "alternative_title", ambiguous_title_words)


class PreferTitleWithYear(Rule):
    """
    Prefer title where filepart contains year.
    """

    priority = MAIN
    dependency = TitleFromPosition
    consequence = [RemoveMatch, AppendTags(["equivalent-ignore"])]

    properties = {"title": [None]}

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        with_year_in_group: list[Match] = []
        with_year: list[Match] = []
        titles = matches.named("title")

        for title_match in titles:
            filepart = matches.markers.at_match(title_match, lambda marker: marker.name == "path", 0)
            if filepart:
                year_match = matches.range(filepart.start, filepart.end, lambda match: match.name == "year", 0)
                if year_match:
                    group = matches.markers.at_match(year_match, lambda m: m.name == "group")
                    if group:
                        with_year_in_group.append(title_match)
                    else:
                        with_year.append(title_match)

        to_tag: list[Match] = []
        if with_year_in_group:
            title_values = {title_match.value for title_match in with_year_in_group}
            to_tag.extend(with_year_in_group)
        elif with_year:
            title_values = {title_match.value for title_match in with_year}
            to_tag.extend(with_year)
        else:
            title_values = {title_match.value for title_match in titles}

        to_remove: list[Match] = []
        for title_match in titles:
            if title_match.value not in title_values:
                to_remove.append(title_match)
        if to_remove or to_tag:
            return to_remove, to_tag
        return False


class CountryAtTitlePosition(Rule):
    """
    A Title-Case country/other word that starts the filepart and opens the title is really
    part of the title, not a tag (upstream #638, #928).

    It qualifies when the word is followed, before the next year/season/episode/date anchor,
    by only separators ("Us.2019...") or by plain title text ("Au bout c'est la mer - 8x01").
    Another property in that gap ("Au.HDTV.8x01") means the word is a genuine tag.

    The casing anchor is load-bearing: "Us" (Title-Case) is the title, but "US" (a real
    country tag) is kept, so "The.Office.(US).1x03" keeps country: US. An ``edition`` or a
    scene/streaming release tag (e.g. Extended, Proper) is a property, never a title.

    Runs after :class:`AudioValidatorRule`: a false audio match in the gap would make the word a
    genuine tag.
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""
        to_remove: list[Match] = []
        for candidate in matches.range(
            0, len(input_string), lambda m: not m.private and m.name in ("country", "other")
        ):
            if not re.match(r"^[A-Z][a-z]+$", candidate.raw or ""):
                continue
            if candidate.tagged(*RELEASE_TAG_MARKERS):
                continue
            # A bracketed token ([Us]) is a deliberate tag/group, not the title.
            if matches.markers.at_match(candidate, lambda marker: marker.name == "group", 0):
                continue
            filepart = matches.markers.at_match(candidate, lambda m: m.name == "path", 0)
            if not filepart:
                continue
            if not all(ch in seps for ch in input_string[filepart.start : candidate.start]):
                continue
            anchor = matches.range(
                candidate.end,
                filepart.end,
                lambda m: not m.private and m.name in ("year", "season", "episode", "date"),
                0,
            )
            if not anchor:
                continue
            if not all(ch in seps for ch in input_string[candidate.end : anchor.start]):
                # Plain title text between the leading word and the anchor means the word
                # opens that title ("Au bout c'est la mer - 8x01"). Another property in the
                # gap ("Au.HDTV.8x01") means the word is a real tag, not the title.
                if matches.range(candidate.end, anchor.start, lambda m: not m.private and m.value is not None, 0):
                    continue
            to_remove.append(candidate)
        return to_remove


class CountryNameInTitle(Rule):
    """
    Leave a country name of several words to the title it is a part of.

    "Show.United.States.S01E01" is tagged with its country, but the words are the title when they
    are the first ones of their file part ("United.States.2019"), and its end when they follow a
    word that no title ends with ("Welcome.to.the.United.States").
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def __init__(self, title_stop_words: frozenset[str]) -> None:
        super().__init__()
        self.title_endings = [[word] for word in title_stop_words]

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        for country in matches.named("country"):
            filepart = matches.markers.at_match(country, lambda marker: marker.name == "path", 0)
            if not filepart or len(list(iter_words(country.raw or ""))) < 2:
                continue
            groups = matches.markers.range(filepart.start, filepart.end, lambda marker: marker.name == "group")
            in_group = matches.markers.at_match(country, lambda marker: marker.name == "group", 0)
            before = Match(filepart.start, country.start, input_string=matches.input_string)
            if self._words(before.crop(groups)):
                text_before = matches.holes(filepart.start, country.start)[-1:]
                is_title = not in_group and self._words(text_before)[-1:] in self.title_endings
            else:
                after = [text for hole in matches.holes(country.end, filepart.end) for text in hole.crop(groups)]
                is_title = not in_group or not self._words(after)
            if is_title:
                to_remove.append(country)
        return to_remove

    @staticmethod
    def _words(texts: list[Match]) -> list[str]:
        return [word.value.lower() for text in texts for word in iter_words(text.raw or "")]


class TitleWordAtTitlePosition(Rule):
    """
    A property value whose spelling is also a plain title word (tagged ``title-word`` in the
    vocabulary, e.g. audio_codec "Opus") is really part of the title when it sits in the title
    zone -- before the first year/season/episode/date anchor of the file part. Removing the
    property match reopens the title hole so the normal title logic keeps the word, whether it
    leads, ends or sits in the middle of the title: ``Opus.2025...`` -> "Opus",
    ``Foo.Opus.2025...`` -> "Foo Opus", ``Foo.Opus.Bar.2025...`` -> "Foo Opus Bar".

    Property-agnostic: any property can opt a value in by tagging it ``title-word``. The anchor
    is load-bearing (not the casing): a real codec/tag always sits *after* the year/episode
    marker, so a ``title-word`` before the anchor cannot be the property regardless of case
    ("opus", "Opus" or "OPUS" all read as the title here). A spelling that appears after the
    anchor, among the other tags, stays the property.

    A value glued to another property (only separators between them) continues that tag run
    rather than the title, so it stays the property even before the anchor: the "2.0" of
    ``Movie.AAC2.0.2008`` is the channel layout of the AAC codec, while the bare "2.0" of
    ``M3GAN.2.0.2025`` is the title's sequel number (#963).
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""
        to_remove: list[Match] = []
        for candidate in matches.tagged("title-word"):
            if candidate.private:
                continue
            filepart = matches.markers.at_match(candidate, lambda marker: marker.name == "path", 0)
            if not filepart:
                continue
            anchor = matches.range(
                filepart.start,
                filepart.end,
                lambda m: not m.private and m.name in ("year", "season", "episode", "date"),
                0,
            )
            if not anchor or candidate.start >= anchor.start:
                continue
            previous = matches.previous(candidate, lambda m: not m.private and not m.tagged("title-word"), 0)
            if (
                previous
                and previous.end >= filepart.start
                and all(ch in seps for ch in input_string[previous.end : candidate.start])
            ):
                continue
            to_remove.append(candidate)
        return to_remove


class ExtendLoneArticleTitle(Rule):
    """
    A title or episode_title made of a single article ("The") swallows the following edition/
    language/country/other/source word (upstream #652, #737, #743): "The" + edition "Collector"
    -> "The Collector"; "Chapter.19.The.Convert" -> episode_title "The Convert".

    Runs after :class:`TitleFromPosition` and :class:`EpisodeTitleFromPosition`, which leave the
    lone article.
    """

    priority = TITLE_EXTENSION
    consequence = RemoveMatch

    def __init__(self, articles: frozenset[str], markers: list[str]) -> None:
        super().__init__()
        self.articles = articles
        # The longest first, or a marker would leave the end of the ones it starts.
        self.markers_re = re.compile(build_or_pattern(sorted(markers, key=len, reverse=True)), re.IGNORECASE)

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""
        ret: list[tuple[Match, Match]] = []
        for title_match in matches.named("title", "episode_title"):
            if str(title_match.value or "").strip().lower() not in self.articles:
                continue
            filepart = matches.markers.at_match(title_match, lambda m: m.name == "path", 0)
            if not filepart:
                continue
            prop = matches.range(
                title_match.end,
                filepart.end,
                lambda m: not m.private and m.name in ("edition", "language", "country", "other", "source"),
                0,
            )
            if not prop:
                continue
            # A bracketed property ([Collector]) is a deliberate tag/group, not part of the title.
            if matches.markers.at_match(prop, lambda marker: marker.name == "group", 0):
                continue
            if not all(ch in seps for ch in input_string[title_match.end : prop.start]):
                continue
            following = matches.range(
                prop.end,
                filepart.end,
                lambda m: not m.private and m.name in ("year", "season", "episode", "date"),
                0,
            )
            if following:
                # The gap may hold season/episode/disc markers and separators,
                # but no real title text — otherwise the article is not a lone title.
                gap = self.markers_re.sub("", input_string[prop.end : following.start])
                if any(ch not in seps for ch in gap):
                    continue
            ret.append((title_match, prop))
        return ret

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> None:
        input_string = matches.input_string or ""
        for title_match, prop in when_response:
            matches.remove(title_match)
            matches.remove(prop)
            title_match.end = prop.end
            title_match.value = cleanup(input_string[title_match.start : title_match.end])
            matches.append(title_match)


class PropertyAtTitlePositionAsTitle(Rule):
    """
    A leading other/country word becomes the title when the filepart has no title but does
    have a year/season/episode/date anchor after it (upstream #722, #773).

    Excludes editions and scene/streaming release tags (Extended, Proper, ...) which are
    properties, never titles; a leading country must be Title-Case ("Us", not "US").

    A language written as its name (``Dutch.1991``) and a word of ``leading_title_words``
    (``Cam.2018``) become the title too, but only right before the anchor and when no part of the
    name has a title: ``Some Movie/French.2018`` and ``French.DVDRip.2018`` keep their language.

    Runs after :class:`TitleFromPosition`: only a part it left without a title gets one here.
    """

    priority = TITLE_FALLBACK
    consequence = AppendMatch

    def __init__(self, leading_title_words: frozenset[str], markers: list[str]) -> None:
        super().__init__()
        self.leading_title_words = leading_title_words
        # The longest first, or a marker would leave the end of the ones it starts.
        self.markers_re = re.compile(build_or_pattern(sorted(markers, key=len, reverse=True)), re.IGNORECASE)

    def is_lone_title(self, lead: Match, anchor: Match, matches: Matches) -> bool:
        """
        Whether a tag that is also a plain word is all the name has for a title.
        """
        raw = (lead.raw or "").lower()
        if raw not in self.leading_title_words and not (
            lead.name == "language" and raw == getattr(lead.value, "name", "").lower()
        ):
            return False
        if matches.named("title", index=0):
            return False
        gap = self.markers_re.sub("", (matches.input_string or "")[lead.end : anchor.start])
        return all(ch in seps for ch in gap)

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""
        to_replace: list[Match] = []
        for filepart in matches.markers.named("path"):
            if matches.range(filepart.start, filepart.end, lambda m: m.name == "title", 0):
                continue
            anchor = matches.range(
                filepart.start,
                filepart.end,
                lambda m: not m.private and m.name in ("year", "season", "episode", "date"),
                0,
            )
            if not anchor:
                continue
            lead = matches.range(filepart.start, filepart.end, lambda m: not m.private and has_value(m), 0)
            if not lead:
                continue
            lone_title = self.is_lone_title(lead, anchor, matches)
            if lead.name not in ("other", "country") and not lone_title:
                continue
            # Only an alphabetic token reads as a real title; a technical "other" such as "3D"
            # stays a property, and so does a recognized scene/streaming release tag.
            if not (lead.raw or "").isalpha():
                continue
            if lead.tagged(*RELEASE_TAG_MARKERS) and not lone_title:
                continue
            # A country is the title only when Title-Case ("Us"); an uppercase "US" stays country.
            if lead.name == "country" and not re.match(r"^[A-Z][a-z]+$", lead.raw or ""):
                continue
            # A bracketed token ([Us]) is a deliberate tag/group, not the title.
            if matches.markers.at_match(lead, lambda marker: marker.name == "group", 0):
                continue
            if lead.start >= anchor.start:
                continue
            if not all(ch in seps for ch in input_string[filepart.start : lead.start]):
                continue
            to_replace.append(lead)
        return to_replace

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> None:
        input_string = matches.input_string or ""
        for lead in when_response:
            matches.remove(lead)
            matches.append(
                Match(
                    lead.start,
                    lead.end,
                    name="title",
                    value=cleanup(input_string[lead.start : lead.end]),
                    input_string=input_string,
                )
            )


class BracketedTitle(TitleBaseRule):
    """
    Find the title of a name whose parts are all in square brackets, when nothing else in it gives one.

    Only the brackets at the start of the name that hold words count, up to the first one that starts
    with a property. A single one is the title: ``[Title][05]``. Otherwise the first one is the
    release group and the second one the title: ``[Group][Title][05]``. When the second one is not in
    Latin script, a later one that is gives the title, and the one before it the alternative title.
    A bracket with only languages, episode details and tags of the configuration does not count.

    The title of a folder is replaced only by one in the same bracket as the season, the episode, the date... that
    follows it: ``Show/[Title S01E05]``. A text alone in its bracket can be a release group or a label, so
    ``Show/[Group][05]`` keeps the title of the folder. So does a name without a year in a folder with one.
    """

    priority = TITLE_FALLBACK
    dependency = PropertyAtTitlePositionAsTitle
    consequence = [RemoveMatch, AppendMatch]

    properties = {"title": [None], "alternative_title": [None], "release_group": [None]}

    after_title_names = frozenset(
        ("season", "episode", "absolute_episode", "date", "year", "week", "part", "volume", "bonus")
    )

    def __init__(self, bracket_tags: frozenset[str], forbidden_group_names: frozenset[str] = frozenset()) -> None:
        super().__init__("title", ["title", "anime"], "alternative_title")
        self.bracket_tags = bracket_tags
        self.forbidden_group_names = forbidden_group_names

    @staticmethod
    def is_ignored(match: Match) -> bool:
        return match.name in ("language", "country", "episode_details")

    def holes_process(self, holes: list[Match], matches: Matches) -> list[Match]:
        """Keep the whole text, which is itself in a group: "[You Can (Not) Redo]"."""
        return holes

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        filepart = matches.markers.named("path", index=-1)
        if not filepart:
            return False
        folder_titles = matches.named("title")
        if any("expected" in title.tags or title.end > filepart.start for title in folder_titles):
            return False
        texts = self._leading_texts(matches, filepart)
        if not texts:
            return False

        if len(texts) > 1 and self.forbidden_group_names.issuperset(WORD_RE.findall((texts[0].raw or "").lower())):
            texts.pop(0)

        known_group = matches.named("release_group", lambda m: "expected" in m.tags, 0)
        release_group = None
        if len(texts) > 1 and not (known_group and known_group.start < texts[0].start):
            release_group = texts.pop(0)
        title_index = 0
        if not self._is_latin(texts[0]):
            title_index = next((i for i, text in enumerate(texts) if self._is_latin(text)), 0)

        text = texts[title_index]
        folders = [path for title in folder_titles for path in matches.markers.at_match(title, self._is_path)]
        if folders and not (
            self._precedes_an_episode_or_a_date(matches, text)
            and (self._has_year(matches, filepart) or not any(self._has_year(matches, path) for path in folders))
        ):
            return False
        found = self.check_titles_in_filepart(
            Match(text.start, text.end - 1, input_string=text.input_string), matches, context, self._is_free_text
        )
        if not found:
            return False
        to_append: list[Match] = found[0]
        to_remove: list[Match] = found[1]
        for folder in folders:
            to_remove.extend(
                match
                for match in matches.range(folder.start, folder.end)
                if match.name in ("title", "alternative_title", "episode_title") and match not in to_remove
            )
        if title_index > 0 and not is_disabled(context, "alternative_title"):
            to_append.append(self._named(texts[title_index - 1], "alternative_title", formatter=cleanup))
        if release_group and not known_group:
            to_append.append(self._named(release_group, "release_group", tags=["anime"]))

        to_remove.extend(
            match
            for match in matches.range(filepart.start, filepart.end, self._is_free_text)
            if (match.name == "release_group" and release_group)
            or any(self._overlap(match, other) for other in to_append)
        )
        return to_remove, to_append

    def _precedes_an_episode_or_a_date(self, matches: Matches, text: Match) -> bool:
        """Whether a title, and no tag, comes right before a season, an episode, a date... of the same bracket."""
        return not self._is_tag(matches, text) and bool(
            matches.range(
                text.end, predicate=lambda m: m.initiator.start == text.end and m.name in self.after_title_names
            )
        )

    def _leading_texts(self, matches: Matches, filepart: Match) -> list[Match]:
        """The text at the start of each bracketed group, until a group starts with a property."""
        input_string = matches.input_string or ""
        texts: list[Match] = []
        position = filepart.start
        for group in sorted(
            matches.markers.range(filepart.start, filepart.end, lambda m: m.name == "group"), key=lambda m: m.start
        ):
            if group.start < position:
                continue
            if input_string[group.start] != "[" or input_string[position : group.start].strip(" ._-"):
                break
            position = group.end
            inner = matches.range(group.start, group.end, lambda m: not m.private and has_value(m))
            prop = next(
                (match for match in inner if not self._is_free_text(match) and not self.is_ignored(match)), None
            )
            text = Match(
                group.start + 1,
                max(prop.initiator.start, group.start + 1) if prop else group.end - 1,
                input_string=input_string,
            )
            if not any(char.isalpha() for char in text.raw or ""):
                if texts or not prop or prop.name not in ("website", "release_group"):
                    break
                continue
            if not prop and self._is_tag(matches, text):
                continue
            texts.append(text)
            if prop and (prop.name != "season" or self._is_latin(text)):
                break
        return texts

    def _is_tag(self, matches: Matches, text: Match) -> bool:
        """Whether the text is only made of languages, episode details, tags and numbers: "Disc 1"."""
        raw = text.raw or ""
        for match in matches.range(
            text.start,
            text.end,
            lambda m: (m.name or "").split(".")[0] in ("language", "country", "episode_details"),
        ):
            start, end = max(match.start - text.start, 0), match.end - text.start
            raw = raw[:start] + " " * len(raw[start:end]) + raw[end:]
        return all(word.isdigit() or word in self.bracket_tags for word in WORD_RE.findall(raw.lower()))

    @staticmethod
    def _is_free_text(match: Match) -> bool:
        """Whether the match was found in the text that no other property holds."""
        return match.name in ("release_group", "episode_title", "alternative_title") and "expected" not in match.tags

    @staticmethod
    def _is_latin(text: Match) -> bool:
        return not NON_LATIN_SCRIPT_RE.search(text.raw or "")

    @staticmethod
    def _is_path(marker: Match) -> bool:
        return marker.name == "path"

    @staticmethod
    def _has_year(matches: Matches, part: Match) -> bool:
        return bool(matches.range(part.start, part.end, lambda m: m.name == "year"))

    @staticmethod
    def _overlap(match: Match, other: Match) -> bool:
        return match.start < other.end and other.start < match.end

    @staticmethod
    def _named(
        text: Match, name: str, tags: list[str] | None = None, formatter: Callable[[str], str | None] | None = None
    ) -> Match:
        return Match(
            text.start, text.end, name=name, tags=tags or [], formatter=formatter, input_string=text.input_string
        )


class KeepTrailingStopWordTitle(Rule):
    """
    Do not crop a trailing language/country out of the title when doing so would leave the
    title ending on a stop-word (upstream #745 "Oshi no Ko", #789 "It Ends With Us"):
    keep the word in the title and drop the language/country match instead.
    """

    priority = POST_PROCESSING
    consequence = RemoveMatch

    def __init__(self, title_stop_words: frozenset[str]) -> None:
        super().__init__()
        self.title_stop_words = title_stop_words

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""
        ret: list[tuple[Match, Match]] = []
        for title_match in matches.named("title"):
            filepart = matches.markers.at_match(title_match, lambda m: m.name == "path", 0)
            if not filepart:
                continue
            trailing = matches.range(
                title_match.end,
                filepart.end,
                lambda m: not m.private and m.name in ("language", "country"),
                0,
            )
            if not trailing:
                continue
            # Only a Title-Case token ("Us", "Ko") is a cropped title word; an uppercase tag
            # ("US") is a genuine country/language, so keep it.
            if not re.match(r"^[A-Z][a-z]+$", trailing.raw or ""):
                continue
            # A bracketed country/language ([Us]) is a deliberate tag, not a cropped title word.
            if matches.markers.at_match(trailing, lambda marker: marker.name == "group", 0):
                continue
            if not all(ch in seps for ch in input_string[title_match.end : trailing.start]):
                continue
            words = re.split(r"[^a-z0-9]+", str(title_match.value or "").lower())
            words = [w for w in words if w]
            if not words or words[-1] not in self.title_stop_words:
                continue
            ret.append((title_match, trailing))
        return ret

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> None:
        input_string = matches.input_string or ""
        for title_match, trailing in when_response:
            matches.remove(title_match)
            matches.remove(trailing)
            title_match.end = trailing.end
            title_match.value = cleanup(input_string[title_match.start : title_match.end])
            matches.append(title_match)


class SplitOriginalScriptTitle(Rule):
    """
    A title glued as "<original-language title> <romanized title>" — a leading non-Latin script
    run in front of a Latin run — yields the Latin part as the title and the original-language run
    as ``alternative_title`` (#890): "超能警探 Memorist" -> title "Memorist", alternative_title
    "超能警探".

    Only a *leading* non-Latin run is split. An all-non-Latin title is kept as the title, and dual
    titles already separated on "/" are untouched (each side is its own segment).
    """

    priority = POST_PROCESSING
    consequence = [RemoveMatch, AppendMatch]

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""
        to_remove: list[Match] = []
        to_append: list[Match] = []
        for title_match in matches.named("title"):
            if "expected" in title_match.tags:
                continue  # a user-forced expected_title is verbatim, never split
            raw = input_string[title_match.start : title_match.end]
            # The Latin part must start a word (preceded by a separator or the string start), so a
            # stray Latin-homoglyph letter inside a Cyrillic word is not treated as a split point.
            latin = re.search(rf"(?:^|[{re.escape(seps)}])([A-Za-z])", raw)
            if not latin:
                continue  # no romanized run starting a word: keep it as the title
            latin_offset = latin.start(1)
            prefix = raw[:latin_offset]
            if not NON_LATIN_SCRIPT_RE.search(prefix):
                continue  # numeric / Latin lead: nothing to strip
            prefix_end = title_match.start + len(prefix.rstrip(seps))
            latin_start = title_match.start + latin_offset
            if prefix_end <= title_match.start:
                continue
            to_remove.append(title_match)
            to_append.append(
                Match(
                    title_match.start,
                    prefix_end,
                    name="alternative_title",
                    value=cleanup(input_string[title_match.start : prefix_end]),
                    input_string=input_string,
                )
            )
            to_append.append(
                Match(
                    latin_start,
                    title_match.end,
                    name="title",
                    tags=["title"],
                    value=cleanup(input_string[latin_start : title_match.end]),
                    input_string=input_string,
                )
            )
        return to_remove, to_append
