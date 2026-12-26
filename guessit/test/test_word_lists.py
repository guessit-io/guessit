#!/usr/bin/env python
"""Tests for the word lists and the markers that a configuration declares."""

from __future__ import annotations

import copy
import json
from typing import TYPE_CHECKING, Any

import pytest
from rebulk.remodule import re

from ..api import GuessItApi
from ..options import ConfigurationException, load_config
from ..reutils import build_or_pattern
from ..rules import _section, rebulk_builder

if TYPE_CHECKING:
    from pathlib import Path


def _guess(name: str, advanced_config: dict[str, Any], **options: Any) -> dict[str, Any]:
    return GuessItApi().guessit(name, {"no_user_config": True, "advanced_config": advanced_config, **options})


def _full_config(tmp_path: Path, advanced_config: dict[str, Any]) -> dict[str, Any]:
    """Options using a configuration file alone, with this advanced configuration."""
    path = tmp_path / "options.json"
    path.write_text(json.dumps({"advanced_config": advanced_config}), encoding="utf-8")
    return {"no_user_config": True, "no_default_config": True, "config": [str(path)]}


def _default_config() -> dict[str, Any]:
    config: dict[str, Any] = load_config({"no_user_config": True})["advanced_config"]
    return config


@pytest.mark.parametrize("markers", ["disk", ["disk"], ["dis[ck]"]])
def test_added_disc_marker_numbers_a_disc(markers: Any) -> None:
    config = {"episodes": {"disc_markers": markers}}

    for name in ("Show.S01DISK2.mkv", "Show.S01D2.mkv"):
        guess = _guess(name, config)
        assert (guess["title"], guess["season"], guess["disc"]) == ("Show", 1, 2), name
        assert "episode" not in guess, name
    assert _guess("Show.S01DISK2DISK3.mkv", config)["disc"] == [2, 3]
    assert _guess("Show.S01E02.mkv", config)["episode"] == 2


@pytest.mark.parametrize(
    ("key", "name", "expected"),
    [
        ("season_markers", "Show.zorg1zorg2.mkv", {"season": [1, 2]}),
        ("season_ep_markers", "Show.1zorg2zorg3.mkv", {"season": 1, "episode": [2, 3]}),
        ("episode_markers", "Show.S01zorg2zorg3.mkv", {"season": 1, "episode": [2, 3]}),
    ],
)
def test_marker_that_is_a_pattern_can_be_repeated(key: str, name: str, expected: dict[str, Any]) -> None:
    guess = _guess(name, {"episodes": {key: ["zo[rs]g"]}})

    assert {name: guess.get(name) for name in expected} == expected


def test_added_season_ep_marker_joins_a_season_and_an_episode() -> None:
    config = {"episodes": {"season_ep_markers": ["by"]}}

    for marker in ("x", "\N{MULTIPLICATION SIGN}", "by"):
        assert _guess(f"Show 102{marker}03.mkv", config) == _guess("Show 102x03.mkv", {}), marker


def test_added_season_ep_marker_decides_between_two_readings() -> None:
    config = {"episodes": {"season_ep_markers": ["by"], "episode_markers": ["by"]}}

    for marker in ("x", "\N{MULTIPLICATION SIGN}", "by"):
        assert "episode" not in _guess(f"Show S01{marker}-302.mkv", config), marker
    assert _guess("Show S01e-302.mkv", config)["episode"] == 302


@pytest.mark.parametrize("key", ["season_markers", "season_ep_markers", "disc_markers", "episode_markers"])
def test_added_marker_leaves_a_lone_article_title_its_word(key: str) -> None:
    name = "The.Collector.zorg.S01E05.mkv"

    assert _guess(name, {})["title"] == "The"
    assert _guess(name, {"episodes": {key: ["zorg", "z"]}})["title"] == "The Collector"


def test_added_episode_marker_joins_a_season_and_all() -> None:
    guess = _guess("Show.S01folgeAll.mkv", {"episodes": {"episode_markers": ["folge"]}})

    assert (guess["title"], guess["season"], guess["other"]) == ("Show", 1, "Complete")


@pytest.mark.parametrize("marker", _default_config()["episodes"]["episode_markers"])
def test_every_default_episode_marker_is_known_to_the_rules_downstream(marker: str) -> None:
    assert _guess(f"The.Collector.{marker}.S01E05.mkv", {})["title"] == "The Collector"
    assert _guess(f"Show.S01{marker}All.mkv", {})["other"] == "Complete"


def test_added_season_marker_joins_all() -> None:
    guess = _guess("Show.Z01EAll.mkv", {"episodes": {"season_markers": ["z"]}})

    assert (guess["title"], guess["season"], guess["other"]) == ("Show", 1, "Complete")


@pytest.mark.parametrize("name", ["Show.24.ep.All.Subs.mkv", "Show 5 EP All Tracks.mkv", "10.Ep.All.mkv"])
def test_episode_word_after_a_bare_number_is_not_a_complete_season(name: str) -> None:
    assert not {"season", "other"} & set(_guess(name, {}))


def test_season_word_does_not_number_a_year_of_the_configuration() -> None:
    name = "Show.Season.2050.mkv"

    assert _guess(name, {})["season"] == 2050
    assert _guess(name, {"year": {"max": 2060}}).get("season") != 2050


@pytest.mark.parametrize("entry", ["zorg", ["zorg"], {"string": "zorg"}, "re:zo-?rg"])
def test_word_added_to_the_episode_vocabularies_is_detected(entry: Any) -> None:
    details = {"episodes": {"episode_details": {"Special": entry, "Recap": ["Recap"]}}}
    assert _guess("Show.S01E02.ZORG.720p.mkv", details)["episode_details"] == "Special"
    assert _guess("Show.S01E02.Special.720p.mkv", details)["episode_details"] == "Special"
    assert _guess("Show.S01E02.Recap.720p.mkv", details)["episode_details"] == "Recap"

    formats = {"episodes": {"episode_format": {"Minisode": entry, "Short": ["Shorts"]}}}
    assert _guess("Show.S01E02.ZORG.720p.mkv", formats)["episode_format"] == "Minisode"
    assert _guess("Show.S01E02.Minisodes.720p.mkv", formats)["episode_format"] == "Minisode"
    assert _guess("Show.S01E02.Shorts.720p.mkv", formats)["episode_format"] == "Short"


@pytest.mark.parametrize("key", ["episode_details", "episode_format"])
def test_dash_of_a_regex_of_the_episode_vocabularies_is_any_separator(key: str) -> None:
    config = {"episodes": {key: {"Probe": "re:zo-rg"}}}

    assert _guess("Show.S01E02.zo.rg.720p.mkv", config)[key] == "Probe"


def test_added_values_are_declared() -> None:
    config = {"episodes": {"episode_details": {"Recap": "Recap"}, "episode_format": {"Short": "Shorts"}}}
    properties = GuessItApi().properties({"no_user_config": True, "advanced_config": config})

    assert {"Recap", "Special"} <= set(properties["episode_details"])
    assert {"Short", "Minisode"} <= set(properties["episode_format"])


def test_added_season_extras_word_is_detected() -> None:
    guess = _guess("Show.S01Bonusy.720p.mkv", {"episodes": {"season_extras_words": ["bonusy"]}})

    assert (guess["title"], guess["season"], guess["other"]) == ("Show", 1, "Extras")


def test_added_season_episode_word_is_detected() -> None:
    guess = _guess("Show.Kapitel.102_104.mkv", {"episodes": {"season_episode_words": ["kapitel"]}})

    assert (guess["title"], guess["season"], guess["episode"]) == ("Show", 1, [2, 3, 4])


@pytest.mark.parametrize(
    ("key", "values"),
    [
        ("creditless_opening", ["Opening Credits", "Creditless"]),
        ("creditless_ending", ["Ending Credits", "Creditless"]),
        ("opening_ending_credits", ["Opening Credits", "Ending Credits"]),
        ("opening_credits", "Opening Credits"),
        ("ending_credits", "Ending Credits"),
    ],
)
def test_added_credits_marker_is_detected(key: str, values: Any) -> None:
    guess = _guess("[Grp] Show - ZORG02v3 [1080p].mkv", {"other": {key: ["ZORG"]}})

    assert (guess["title"], guess["other"]) == ("Show", values)
    assert (guess["credits_number"], guess["version"]) == ("2", 3)


def test_case_of_the_credits_markers() -> None:
    config = {"other": {"opening_credits": ["ZORG"], "creditless_opening": ["ZING"]}}

    assert "other" not in _guess("Show - Zorg - 05.mkv", config)
    assert _guess("Show - Zing - 05.mkv", config)["other"] == ["Opening Credits", "Creditless"]


@pytest.mark.parametrize("words", ["Eins", ["Eins"]])
def test_added_number_word_is_detected(words: Any) -> None:
    config = {"numerals": {"words": {"1": words, "21": "einundzwanzig"}}}

    for name, key in (
        ("Show.Staffel.{}.mkv", "season"),
        ("Show.Episode.{}.mkv", "episode"),
        ("Movie.Part.{}.mkv", "part"),
    ):
        for word, number in (("EINS", 1), ("eins", 1), ("Einundzwanzig", 21), ("one", 1), ("twenty", 20)):
            assert _guess(name.format(word), config, type="episode")[key] == number, (name, word)


def test_every_default_number_word_is_detected() -> None:
    for number, words in _default_config()["numerals"]["words"].items():
        for word in words:
            for written in (word, word.title(), word.upper()):
                for name, key in (("Show.Season.{}.mkv", "season"), ("Show.Episode.{}.mkv", "episode")):
                    assert _guess(name.format(written), {}, type="episode").get(key) == int(number), (key, written)
                part = int(number) or None
                assert _guess(f"Movie.Part.{written}.mkv", {}).get("part") == part, ("part", written)


@pytest.mark.parametrize(
    ("number", "word"), [(3, "drei"), (4, "vier"), (60, "sixty"), (22, "twenty-two"), (99, "XX"), (98, "twenty x")]
)
def test_added_number_word_can_start_with_another_number(number: int, word: str) -> None:
    config = {"numerals": {"words": {str(number): word}}}

    for name, key in (("Show.Season.{}.mkv", "season"), ("Show.Episode.{}.mkv", "episode"), ("Movie.Part.{}", "part")):
        assert _guess(name.format(word), config, type="episode").get(key) == number, (key, word)


def test_added_number_word_can_hold_a_turkish_i() -> None:
    config = {"numerals": {"words": {"6": "alt\u0131", "2": "iki"}}}

    for written, number in (("alt\u0131", 6), ("ALTI", 6), ("İKİ", 2), ("İki", 2)):
        assert _guess(f"Show.Season.{written}.mkv", config)["season"] == number, written
        assert _guess(f"Movie.Part.{written}.mkv", config)["part"] == number, written


def test_added_number_word_leaves_the_longer_roman_numerals() -> None:
    config = {"numerals": {"words": {"7": "xi"}}}

    for written, number in (("XI", 7), ("XII", 12), ("XIX", 19)):
        assert _guess(f"Show.Season.{written}.mkv", config)["season"] == number, written
        assert _guess(f"Movie.Part.{written}.mkv", config)["part"] == number, written


@pytest.mark.parametrize(
    ("written", "number"),
    [
        ("CİNQ", 5),
        ("VİNGT", 20),
        ("SİX", 6),
        ("DİX", 10),
        ("d\u0131x", 10),
        ("\u0131", 1),
        ("x\u0131v", 14),
        ("SIX", 6),
        ("XIV", 14),
    ],
)
def test_number_with_a_turkish_i_is_read(written: str, number: int) -> None:
    for name, key in (("Show.Season.{}.mkv", "season"), ("Show.Episode.{}.mkv", "episode"), ("Movie.Part.{}", "part")):
        assert _guess(name.format(written), {}, type="episode").get(key) == number, key


@pytest.mark.parametrize(("written", "number"), [("c\u0131nq", 5), ("S\u0131xteen", 16), ("İ", 1), ("XİV", 14)])
def test_number_with_a_turkish_i_that_only_re_matches(written: str, number: int) -> None:
    expected = number if re.__name__ == "re" else None

    for name, key in (("Show.Season.{}.mkv", "season"), ("Show.Episode.{}.mkv", "episode"), ("Movie.Part.{}", "part")):
        assert _guess(name.format(written), {}, type="episode").get(key) == expected, key


@pytest.mark.parametrize("words", ["forty-two", "Forty Two", "forty.two"])
@pytest.mark.parametrize("written", ["forty-two", "Forty Two", "FORTY.TWO", "forty_two", "forty - two"])
def test_number_of_several_words_takes_any_separator(words: str, written: str) -> None:
    config = {"numerals": {"words": {"42": words}}}

    for name, key in (("Show Season {} 720p", "season"), ("Show Episode {}", "episode"), ("Movie Part {}", "part")):
        assert _guess(name.format(written), config, type="episode")[key] == 42, name
        assert _guess(name.format("two"), config, type="episode")[key] == 2, name


def test_number_word_is_not_a_pattern() -> None:
    config = {"numerals": {"words": {"21": "z.g+"}}}

    assert "part" not in _guess("Movie.Part.zorg.mkv", config)
    assert _guess("Movie Part z.g+ 2010.mkv", config)["part"] == 21


def test_added_cjk_numeral_is_detected() -> None:
    config = {"numerals": {"cjk": {"1": "壹", "10": ["拾"]}}}

    for written, number in (("壹", 1), ("拾", 10), ("壹拾", 10), ("拾壹", 11), ("二十三", 23), ("两拾", 20), ("零", 0)):
        assert _guess(f"Show 第{written}季", config)["season"] == number, written
        assert _guess(f"Show 第{written}集", config)["episode"] == number, written
    assert "season" not in _guess("Show 第壹季", {})


@pytest.mark.parametrize(
    ("numerals", "named"),
    [({"words": {"one": ["eins"]}}, "'one'"), ({"words": {"-1": ["minus"]}}, "'-1'"), ({"cjk": {"20": ["廿"]}}, "20")],
)
def test_invalid_number_is_refused(numerals: dict[str, Any], named: str) -> None:
    with pytest.raises(ConfigurationException, match=named):
        _guess("Show.mkv", {"numerals": numerals})


def test_number_words_of_an_instance_are_its_own() -> None:
    name = "Movie.Part.Eins.mkv"
    german, default = GuessItApi(), GuessItApi()
    options = {"no_user_config": True, "advanced_config": {"numerals": {"words": {"1": "eins"}}}}

    for _ in range(2):
        assert german.guessit(name, options)["part"] == 1
        assert "part" not in default.guessit(name, {"no_user_config": True})


KEYS = [
    (name, key)
    for name in ("container", "episodes", "numerals", "other", "screen_size", "source", "title", "video_codec", "year")
    for key in _default_config()[name]
]

NAMES = [
    "The.Collector.S01E02.Special.720p.BDRip.x264.10bit.DXVA-GRP.mkv",
    "Show S01Extras Minisode Season Two.rar",
    "[Grp] Show - NCOP2 ED1 OPED [1080p].mkv",
    "Movie.2010.Proper.Part.Three-poster.jpg",
    "Show 第十二季 Cap.102_104 S01D02",
]


@pytest.mark.parametrize("null", [False, True])
@pytest.mark.parametrize(("name", "key"), KEYS)
def test_key_missing_from_a_section_is_the_default_one(name: str, key: str, null: bool) -> None:
    config, default = _default_config(), _default_config()
    if null:
        config[name][key] = None
    else:
        del config[name][key]

    assert _section(config, name) == default[name]


def test_configuration_without_the_moved_lists_keeps_detecting_their_words(tmp_path: Path) -> None:
    config = _default_config()
    del config["numerals"]
    for name, keys in (
        ("episodes", ["episode_details", "episode_format", "season_extras_words", "season_episode_words"]),
        (
            "other",
            ["creditless_opening", "creditless_ending", "opening_ending_credits", "opening_credits", "ending_credits"],
        ),
    ):
        for key in keys:
            del config[name][key]
    options = _full_config(tmp_path, config)
    api, reference = GuessItApi(), GuessItApi()

    for name in NAMES:
        assert api.guessit(name, options) == reference.guessit(name, {"no_user_config": True}), name


@pytest.mark.parametrize(
    ("name", "detected", "key", "value"),
    [
        ("container", "Movie.2010.rar", "container", "rar"),
        ("episodes", "Show.S01E02.mkv", "season", 1),
        ("episodes", "Show.S01E02.Special.mkv", "episode_details", "Special"),
        ("other", "Show.1x02.Proper.mkv", "other", "Proper"),
        ("other", "Show - NCOP.mkv", "other", ["Opening Credits", "Creditless"]),
        ("numerals", "Movie.Part.Three.mkv", "part", 3),
        ("numerals", "Show 第二季", "season", 2),
    ],
)
def test_empty_section_detects_none_of_its_words(
    tmp_path: Path, name: str, detected: str, key: str, value: Any
) -> None:
    config = {**_default_config(), name: {}}

    assert GuessItApi().guessit(detected, {"no_user_config": True})[key] == value
    assert key not in GuessItApi().guessit(detected, _full_config(tmp_path, config))


@pytest.mark.parametrize(
    ("name", "key"),
    [(name, key) for name, key in KEYS if isinstance(_default_config()[name][key], (dict, list))],
)
def test_empty_key_is_kept_empty_and_matches_nothing(tmp_path: Path, name: str, key: str) -> None:
    config = _default_config()
    config[name][key] = type(config[name][key])()
    options = _full_config(tmp_path, config)
    api = GuessItApi()

    for guessed in NAMES:
        found = api.guessit(guessed, options).matches  # type: ignore[attr-defined]
        assert not [
            match for name, given in found.items() if name not in ("mimetype", "type") for match in given if not match
        ], guessed
    assert api.guessit("Movie.2010.mkv", options)["title"] == "Movie"


@pytest.mark.parametrize("name", [None, "probe"])
@pytest.mark.parametrize("text", ["", "any text"])
def test_pattern_of_an_empty_list_matches_nothing(name: str | None, text: str) -> None:
    assert not re.search(build_or_pattern([], name=name), text)


@pytest.mark.parametrize(
    ("section", "written", "key", "value"),
    [
        ({"episodes": {"season_episode_words": "kapitel"}}, "Show.Kapitel.102.mkv", "season", 1),
        ({"other": {"opening_credits": "OPX"}}, "Show - OPX - 05.mkv", "other", "Opening Credits"),
        ({"episodes": {"season_ordinal_suffixes": "nde"}}, "Show.2nde.Season.05.mkv", "season", 2),
        ({"episodes": {"season_words_plural": "season"}}, "Show Season 1 2-4.mkv", "season", [1, 2, 3, 4]),
    ],
)
def test_string_given_for_a_list_is_one_word(
    tmp_path: Path, section: dict[str, Any], written: str, key: str, value: Any
) -> None:
    config = _default_config()
    for name, keys in section.items():
        config[name].update(keys)
    options = _full_config(tmp_path, config)

    assert GuessItApi().guessit(written, options)[key] == value
    assert key not in GuessItApi().guessit("Show - P - L.mkv", options)


@pytest.mark.parametrize("tags", ["zorg", ["zorg"]])
def test_added_bracket_tag_is_never_the_title(tags: Any) -> None:
    name = "[Title][ZORG 2][05].mkv"

    assert _guess(name, {})["title"] == "ZORG 2"
    assert _guess(name, {"title": {"bracket_tags": tags}})["title"] == "Title"


@pytest.mark.parametrize("words", ["zorg", ["zorg"]])
@pytest.mark.parametrize(
    ("key", "name", "title"),
    [
        ("title_number_words", "[Group] Title Zorg 2 [1080p].mkv", "Title Zorg 2"),
        ("whole_release_words", "[Group] Title Zorg 2 [1080p].mkv", "Title Zorg 2"),
        ("whole_release_words", "[Group] Title 2 [Zorg 1080p].mkv", "Title 2"),
    ],
)
def test_added_word_keeps_the_number_in_the_title(words: Any, key: str, name: str, title: str) -> None:
    assert _guess(name, {})["episode"] == 2

    guess = _guess(name, {"episodes": {key: words}})
    assert (guess["title"], guess.get("episode")) == (title, None)


def test_building_leaves_the_configurations_as_they_are() -> None:
    partial = {"other": {"art": {}}, "episodes": {}, "common_words": []}
    config = {**_default_config(), **partial}
    del config["numerals"], config["source"]
    given = copy.deepcopy(config)

    for _ in range(2):
        rebulk_builder(config)
        assert _section({}, "other") == _default_config()["other"]
    assert config == given
