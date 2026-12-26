#!/usr/bin/env python
"""
language_variant property

Refines :mod:`language` for release tags that tell regional or original-version
variants apart (French ``VFF``, ``VFQ``, ``VOF``, ...).

The vocabulary is data, not code: every variant and its facets live in
``advanced_config.language_variant``. A variant token yields both the
``language_variant`` property and the ``language`` facet's language on the same
span, so the audio language keeps being reported exactly as before.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import babelfish
from rebulk import AppendMatch, Rebulk, RemoveMatch, Rule
from rebulk.match import Match

from ..common.pattern import is_disabled
from ..common.priorities import RANGE_EXPANSION, TITLE_FALLBACK, VALIDATION
from ..common.validators import seps_surround
from .title import PropertyAtTitlePositionAsTitle

if TYPE_CHECKING:
    from rebulk.match import Matches


def language_variant(config: dict[str, Any]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk(disabled=lambda context: is_disabled(context, "language_variant"))

    for variant, variant_config in config.items():
        if variant.startswith("_"):
            continue
        tokens = variant_config.get("tokens")
        if not tokens:
            continue
        rebulk.string(
            *tokens,
            name="language_variant",
            value=variant,
            ignore_case=True,
            validator=seps_surround,
            tags=["language-variant"],
        )

    rebulk.rules(
        LanguageVariantLanguageRule(config),
        LoneAmbiguousVariant(config),
        TitleLanguageVariantRule(),
        SubtitleLanguageVariantRule(),
    )

    return rebulk


class LanguageVariantLanguageRule(Rule):
    """Add the ``language`` facet of every ``language_variant`` match on the same span."""

    consequence = AppendMatch
    priority = VALIDATION

    properties = {"language": [None]}

    def __init__(self, config: dict[str, Any]) -> None:
        """Constructor."""
        super().__init__()
        self.variants = config

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "language_variant") and not is_disabled(context, "language")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        allowed_languages = self._allowed_languages(context)
        to_append: list[Match] = []
        for match in matches.named("language_variant"):
            variant_config = self.variants.get(match.value)
            if not variant_config:
                continue
            facet = variant_config.get("language")
            if not facet:
                continue
            try:
                language = babelfish.Language.fromguessit(facet)
            except babelfish.Error:
                continue
            if allowed_languages and not (
                language.alpha3.lower() in allowed_languages
                or (language.alpha2 and language.alpha2.lower() in allowed_languages)
                or (language.name and language.name.lower() in allowed_languages)
            ):
                continue
            already_found = any(
                other.start == match.start and other.end == match.end for other in matches.named("language")
            )
            if already_found:
                continue
            to_append.append(
                Match(
                    match.start,
                    match.end,
                    name="language",
                    value=language,
                    input_string=matches.input_string,
                )
            )
        return to_append

    @staticmethod
    def _allowed_languages(context: dict[str, Any] | None) -> set[str]:
        """Languages the caller allows, lowercased."""
        if not context:
            return set()
        return {str(language).lower() for language in context.get("allowed_languages") or []}


class TitleLanguageVariantRule(Rule):
    """Drop a variant that ends up inside a title.

    The title rule removes ignored ``language`` matches from a title hole; the
    ``language_variant`` facet added on the same span has to follow the same
    fate, otherwise ``Les.VFF.2020`` reports a variant on a title span.
    """

    dependency = PropertyAtTitlePositionAsTitle
    consequence = RemoveMatch
    priority = TITLE_FALLBACK

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        titles = [match for match in matches if match.name in ("title", "alternative_title", "episode_title")]
        if not titles:
            return None
        to_remove: list[Match] = []
        for match in matches.named("language_variant"):
            if any(title.start <= match.start and match.end <= title.end for title in titles):
                to_remove.append(match)
                to_remove.extend(
                    other
                    for other in matches.named("language")
                    if other.start == match.start and other.end == match.end
                )
        return to_remove


class SubtitleLanguageVariantRule(Rule):
    """Drop a variant whose token is read as a subtitle language.

    ``language_variant`` describes the audio language. When the subtitle rules
    turn the token into a ``subtitle_language`` (``Movie.2020.VFF.srt``), there
    is no audio language left for the variant to refine, so it goes too.
    """

    consequence = RemoveMatch
    priority = TITLE_FALLBACK

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        subtitle_languages = matches.named("subtitle_language")
        if not subtitle_languages:
            return None
        return [
            match
            for match in matches.named("language_variant")
            if any(subtitle.start == match.start and subtitle.end == match.end for subtitle in subtitle_languages)
        ]


class LoneAmbiguousVariant(Rule):
    """Drop a variant that reads as an ordinary word when it stands alone.

    Some variant tokens are short enough to be title words: ``VQ`` in
    "Movie VQ 2020". A variant whose configuration sets
    ``requires_other_language`` is kept only when the same file part carries
    another language or variant tag; the language facet the variant rule adds
    at the same span does not count as that other tag.
    """

    consequence = RemoveMatch
    priority = RANGE_EXPANSION

    def __init__(self, config: dict[str, Any]) -> None:
        """Constructor."""
        super().__init__()
        self.ambiguous = {
            variant
            for variant, variant_config in config.items()
            if not variant.startswith("_") and variant_config.get("requires_other_language")
        }

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        to_remove: list[Match] = []
        for match in matches.named("language_variant"):
            if match.value not in self.ambiguous:
                continue
            filepart = matches.markers.at_match(match, lambda marker: marker.name == "path", 0)
            start = filepart.start if filepart else 0
            end = filepart.end if filepart else len(matches.input_string or "")
            others = [
                other
                for other in matches.range(start, end)
                if other is not match
                and other.name in ("language", "language_variant")
                and not (other.name == "language" and other.start == match.start and other.end == match.end)
            ]
            if not others:
                to_remove.append(match)
                to_remove.extend(
                    other
                    for other in matches.named("language")
                    if other.start == match.start and other.end == match.end
                )
        return to_remove
