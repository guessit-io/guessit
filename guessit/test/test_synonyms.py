#!/usr/bin/env python
"""Custom language and country synonyms stay with the configuration that defines them."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import babelfish
import pytest

from ..api import GuessItApi
from ..options import ConfigurationException

if TYPE_CHECKING:
    from collections.abc import Iterator

_NAME = "Movie.2020.Zorglub.1080p.mkv"
_PLAIN: dict[str, Any] = {"no_user_config": True}


def _synonyms(name: str, code: str) -> dict[str, Any]:
    return {**_PLAIN, "advanced_config": {name: {"synonyms": {code: ["zorglub"]}}}}


@pytest.fixture(autouse=True)
def _registry() -> Iterator[None]:
    """Start without the converters of guessit in babelfish, and put back those found there."""
    registries = (babelfish.language_converters.converters, babelfish.country_converters.converters)
    found = [registry.pop("guessit", None) for registry in registries]
    yield
    for registry, converter in zip(registries, found, strict=True):
        registry.pop("guessit", None)
        if converter is not None:
            registry["guessit"] = converter


@pytest.mark.parametrize(("name", "code", "expected"), [("language", "fra", "fr"), ("country", "US", "US")])
def test_default_call_ignores_the_synonyms_of_the_previous_one(name: str, code: str, expected: str) -> None:
    api = GuessItApi()
    custom = _synonyms(name, code)

    assert name not in api.guessit(_NAME, _PLAIN)
    assert str(api.guessit(_NAME, custom)[name]) == expected
    assert name not in api.guessit(_NAME, _PLAIN)
    assert str(api.guessit(_NAME, custom)[name]) == expected


@pytest.mark.parametrize(
    ("name", "codes", "expected"),
    [("language", ("fra", "deu"), ("fr", "de")), ("country", ("US", "GB"), ("US", "GB"))],
)
def test_each_instance_uses_its_own_synonyms(name: str, codes: tuple[str, str], expected: tuple[str, str]) -> None:
    apis = [(GuessItApi(), _synonyms(name, code), value) for code, value in zip(codes, expected, strict=True)]

    for _ in range(2):
        for api, options, value in apis:
            assert str(api.guessit(_NAME, options)[name]) == value


@pytest.mark.parametrize("word", ["und", "Undetermined", "Zorglub"])
def test_undetermined_language_is_a_language(word: str) -> None:
    name = _NAME.replace("Zorglub", word)
    language = GuessItApi().guessit(name, _synonyms("language", "und"))["language"]

    assert isinstance(language, babelfish.Language)
    assert language == babelfish.Language("und")


@pytest.mark.parametrize("name", ["language", "country"])
def test_invalid_synonyms_only_break_their_own_calls(name: str) -> None:
    api = GuessItApi()
    invalid = _synonyms(name, "nowhere")
    expected = api.guessit(_NAME, _PLAIN)

    for _ in range(2):
        with pytest.raises(ConfigurationException):
            api.guessit(_NAME, invalid)
        assert api.guessit(_NAME, _PLAIN) == expected


def test_babelfish_resolves_the_default_synonyms() -> None:
    GuessItApi().guessit(_NAME, _PLAIN)

    assert babelfish.Language.fromguessit("vff") == babelfish.Language("fra")
    assert babelfish.Country.fromguessit("uk") == babelfish.Country("GB")


@pytest.mark.parametrize(
    ("name", "code", "babelfish_class"),
    [("language", "fra", babelfish.Language), ("country", "US", babelfish.Country)],
)
def test_babelfish_holds_the_synonyms_of_the_last_rule_set_built(name: str, code: str, babelfish_class: Any) -> None:
    api = GuessItApi()
    api.guessit(_NAME, _PLAIN)
    with pytest.raises(babelfish.Error):
        babelfish_class.fromguessit("zorglub")

    api.guessit(_NAME, _synonyms(name, code))
    api.guessit(_NAME, _PLAIN)
    assert babelfish_class.fromguessit("zorglub") == babelfish_class.fromguessit(code.lower())
