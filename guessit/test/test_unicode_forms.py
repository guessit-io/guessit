"""
A name and the words it is matched with can be in Unicode NFC, composed, or NFD, decomposed
"""

import json
import unicodedata
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from babelfish import Language

from .. import api
from ..api import guessit
from ..options import compose, load_config

FORMS = ("NFC", "NFD")


@pytest.fixture(autouse=True)
def reset_api() -> None:
    api.reset()


def nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


def nfd(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value)
    assert decomposed != nfc(value)
    return decomposed


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Show.Saison.Zéro.mkv", {"title": "Show", "season": 0, "type": "episode"}),
        ("Show.7.Bölüm.mkv", {"title": "Show", "episode": 7, "type": "episode"}),
        ("Movie.2010.Français.mkv", {"title": "Movie", "language": Language("fra"), "type": "movie"}),
        ("Amélie.Part.2.Intégrale.mkv", {"title": nfc("Amélie"), "part": 2, "other": "Complete"}),
        ("Pokémon.S01E02.Été.à.Kanto.1080p.mkv", {"title": nfc("Pokémon"), "episode_title": nfc("Été à Kanto")}),
        ("Слуга.народа.3-й.сезон.mkv", {"season": 3}),
        ("ポケモン.S01E02.mkv", {"title": nfc("ポケモン"), "season": 1, "episode": 2}),
    ],
)
def test_both_forms_of_a_name_give_the_same_guess(name: str, expected: dict[str, Any]) -> None:
    composed = guessit(nfc(name))
    assert {key: composed.get(key) for key in expected} == expected
    assert dict(guessit(nfd(name))) == dict(composed)


@pytest.mark.parametrize("option_form", FORMS)
@pytest.mark.parametrize("name_form", FORMS)
@pytest.mark.parametrize(
    ("name", "option", "words", "expected"),
    [
        ("Été.100.mkv", "expected_title", ["Été 100"], {"title": nfc("Été 100")}),
        ("Été.100.mkv", "expected_title", ("Été 100",), {"title": nfc("Été 100")}),
        ("Été.100.mkv", "expected_title", "Été 100", {"title": nfc("Été 100")}),
        ("Été.100.mkv", "expected_title", ["re:[Éx]té 100"], {"title": nfc("Été 100")}),
        ("Movie.2001.720p.Équipe.VFF.mkv", "expected_group", ["Équipe.VFF"], {"release_group": nfc("Équipe VFF")}),
    ],
)
def test_expected_words_match_in_either_form(
    name: str, option: str, words: Any, expected: dict[str, Any], name_form: Any, option_form: Any
) -> None:
    def in_form(value: str) -> str:
        return unicodedata.normalize(option_form, value)

    given = in_form(words) if isinstance(words, str) else type(words)(map(in_form, words))
    guess = guessit(unicodedata.normalize(name_form, name), {option: given})
    assert {key: guess[key] for key in expected} == expected


@pytest.mark.parametrize("name_form", FORMS)
@pytest.mark.parametrize("from_file", [False, True])
def test_a_decomposed_word_of_advanced_config_matches_in_either_form(
    name_form: Any, from_file: bool, tmp_path: Path
) -> None:
    advanced_config = {
        "streaming_service": {nfd("Télé"): nfd("télé")},
        "episodes": {"season_words": [nfd("époque")]},
    }
    options: dict[str, Any] = {"advanced_config": advanced_config}
    if from_file:
        path = tmp_path / "options.json"
        path.write_text(json.dumps(options), encoding="utf-8")
        options = {"config": [str(path)]}
    guess = guessit(unicodedata.normalize(name_form, "Show.Époque.3.Télé.WEB-DL.mkv"), options)
    assert guess["season"] == 3
    assert guess["streaming_service"] == nfc("Télé")


@pytest.mark.parametrize("name_form", FORMS)
def test_input_string_is_the_name_as_given(name_form: Any) -> None:
    name = unicodedata.normalize(name_form, "Amélie.2001.mkv")
    guess = guessit(name, {"output_input_string": True})
    assert guess["input_string"] == name
    assert guess["title"] == nfc("Amélie")


def test_positions_are_those_in_the_composed_name() -> None:
    guess = guessit(nfd("Amélie.2001.mkv"), {"advanced": True})
    assert guess["year"].input_string == nfc("Amélie.2001.mkv")
    assert guess["year"].span == (7, 11)


@pytest.mark.parametrize("form", FORMS)
def test_the_path_of_a_configuration_file_is_used_as_given(form: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    given = unicodedata.normalize(form, "réglages.json")
    read: list[str] = []

    def read_file(filepath: str, _description: str) -> str:
        read.append(filepath)
        return '{"expected_title": ["The 100"]}'

    monkeypatch.setattr("guessit.options.read_file", read_file)
    assert guessit("The.100.mkv", {"config": [given]})["title"] == "The 100"
    assert read == [given]


def test_compose_keeps_the_type_of_collections() -> None:
    word = nfd("é")
    assert compose({word: [word, (word,), {word}, frozenset({word}), 1, None]}) == {
        nfc("é"): [nfc("é"), (nfc("é"),), {nfc("é")}, frozenset({nfc("é")}), 1, None]
    }


@pytest.mark.parametrize("word", ["TELE", "TL"])
def test_a_word_of_advanced_config_given_in_both_forms_keeps_its_values(word: str) -> None:
    services = {nfc("Télé"): ["TELE"], nfd("Télé"): ["TL"]}
    guess = guessit(f"Movie.{word}.WEB-DL.mkv", {"advanced_config": {"streaming_service": services}})
    assert guess["streaming_service"] == nfc("Télé")


def test_the_default_configuration_is_composed() -> None:
    content = files("guessit.config").joinpath("options.json").read_text(encoding="utf-8")
    assert unicodedata.is_normalized("NFC", content)
    assert compose(load_config({"no_user_config": True})) == json.loads(content)
