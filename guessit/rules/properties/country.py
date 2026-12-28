#!/usr/bin/env python
"""
country property
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import babelfish
from rebulk import Rebulk

from ...options import ConfigurationException
from ..common import seps_no_groups
from ..common.pattern import is_disabled
from ..common.words import iter_synonyms, iter_words

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from rebulk.match import Match

word_seps = seps_no_groups.replace("/", "").replace("\\", "")


def country(config: dict[str, Any], common_words: frozenset[str]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :param common_words: common words
    :type common_words: set
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk(disabled=lambda context: is_disabled(context, "country"))
    rebulk = rebulk.defaults(name="country")

    converter = GuessitCountryConverter(config["synonyms"])

    def find_countries(string: str, context: dict[str, Any] | None = None) -> Iterator[tuple[int, int, dict[str, Any]]]:
        """
        Find countries in given string.
        """
        allowed_countries = context.get("allowed_countries") if context else None
        return CountryFinder(allowed_countries, common_words, converter).find(string)

    def solve_conflict(match: Match, other: Match) -> Match:
        """
        Prefer language and any other property over country if not US or GB, but not a part of the country's name.
        The country of a longer language ("en-US") is a part of the language.
        """
        if "expected" in other.tags:
            return match
        if match.start <= other.start and other.end <= match.end and len(other) < len(match):
            return other
        if (
            other.name == "language"
            and len(other) <= len(match)
            and match.value in (babelfish.Country("US"), babelfish.Country("GB"))
        ):
            return other
        return match

    rebulk.functional(
        find_countries,
        conflict_solver=solve_conflict,
        properties={"country": [None]},
        disabled=lambda context: not context.get("allowed_countries"),
    )

    # Only for callers of babelfish.Country.fromguessit: the registry is shared by every configuration.
    babelfish.country_converters["guessit"] = converter

    return rebulk


class GuessitCountryConverter(babelfish.CountryReverseConverter):  # type: ignore[misc]
    def __init__(self, synonyms: dict[str, Any]) -> None:
        self.guessit_exceptions: dict[str, str] = {}

        for alpha2, words in iter_synonyms("country", synonyms):
            try:
                babelfish.Country(alpha2)
            except ValueError as err:
                raise ConfigurationException(f"Configuration of country synonyms has an invalid code: {err}") from err
            for word in words:
                self.guessit_exceptions[word.lower()] = alpha2

        self.names_of_several_words: dict[tuple[str, ...], str] = {}
        for name in (*babelfish.country_converters["name"].codes, *self.guessit_exceptions):
            name_words = tuple(word.value.lower() for word in iter_words(name))
            if len(name_words) > 1:
                self.names_of_several_words[name_words] = self.reverse(name)

    @property
    def codes(self) -> Any:
        return (
            babelfish.country_converters["name"].codes
            | frozenset(babelfish.COUNTRIES.values())
            | frozenset(self.guessit_exceptions.keys())
        )

    def convert(self, alpha2: str) -> str:
        if alpha2 == "GB":
            return "UK"
        return str(babelfish.Country(alpha2))

    def reverse(self, name: str) -> Any:
        # exceptions come first, as they need to override a potential match
        # with any of the other guessers
        try:
            return self.guessit_exceptions[name.lower()]
        except KeyError:
            pass

        try:
            return babelfish.Country(name.upper()).alpha2
        except ValueError:
            pass

        for conv in [babelfish.Country.fromname]:
            try:
                return conv(name).alpha2
            except babelfish.CountryReverseError:
                pass

        raise babelfish.CountryReverseError(name)


class CountryFinder:
    """Helper class to search and return country matches."""

    def __init__(
        self, allowed_countries: Iterable[str] | None, common_words: frozenset[str], converter: GuessitCountryConverter
    ) -> None:
        self.allowed_countries = {country.lower() for country in allowed_countries or []}
        self.common_words = common_words
        self.converter = converter

    def find(self, string: str) -> Iterator[tuple[int, int, dict[str, Any]]]:
        """Return all matches for country."""
        # The positions are those of the given string, so it must not be stripped or lowercased as a whole:
        # both can move the words.
        words = list(iter_words(string))
        index = 0
        while index < len(words):
            length, alpha2 = self._country_at(string, words, index)
            if alpha2:
                country_object = babelfish.Country(alpha2)
                if (
                    country_object.name.lower() in self.allowed_countries
                    or country_object.alpha2.lower() in self.allowed_countries
                ):
                    yield words[index].span[0], words[index + length - 1].span[1], {"value": country_object}
            index += length

    def _country_at(self, string: str, words: list[Any], index: int) -> tuple[int, str | None]:
        """The number of words of the longest country name that starts at the index, and its code."""
        names = self.converter.names_of_several_words
        found: tuple[int, str | None] = (1, None)
        name: tuple[str, ...] = ()
        for length, word in enumerate(words[index : index + max(map(len, names))], start=1):
            if length > 1 and string[words[index + length - 2].span[1] : word.span[0]] not in tuple(word_seps):
                break
            name += (word.value.lower(),)
            if name in names:
                found = length, names[name]
        if found[1] is None and name[0] not in self.common_words:
            try:
                return 1, self.converter.reverse(name[0])
            except babelfish.Error:
                pass
        return found
