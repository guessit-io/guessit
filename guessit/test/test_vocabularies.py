#!/usr/bin/env python
"""Tests for the video codecs and the sources that a configuration declares."""

from __future__ import annotations

import copy
import json
from typing import TYPE_CHECKING, Any

import pytest

from ..api import GuessItApi
from ..options import ConfigurationException, load_config, merge_options

if TYPE_CHECKING:
    from pathlib import Path

NAME = "Movie.2020.1080p.BDRip.x264-GRP.mkv"


def _guess(name: str, advanced_config: dict[str, Any]) -> dict[str, Any]:
    return GuessItApi().guessit(name, {"no_user_config": True, "advanced_config": advanced_config})


def _sources(entries: dict[str, Any]) -> dict[str, Any]:
    return {"source": {"source": entries}}


def _full_config(tmp_path: Path, sections: dict[str, Any], *without: str) -> dict[str, Any]:
    """Options using a full configuration file, with these sections and without some of the default ones."""
    config = load_config({"no_user_config": True})
    config["advanced_config"].update(sections)
    for name in without:
        del config["advanced_config"][name]
    path = tmp_path / "options.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return {"no_user_config": True, "no_default_config": True, "config": [str(path)]}


@pytest.mark.parametrize(
    ("entry", "written"),
    [
        ("prores", "ProRes"),
        ("re:pro-?res", "Pro.Res"),
        (["prores", "apcn"], "APCN"),
        ({"string": "prores"}, "PRORES"),
        ({"regex": ["pro-?res"]}, "pro-res"),
    ],
)
def test_added_video_codec_is_detected(entry: Any, written: str) -> None:
    config = {"video_codec": {"video_codec": {"ProRes": entry}}}

    assert _guess(f"Movie.2020.1080p.{written}-GRP.mkv", config)["video_codec"] == "ProRes"
    assert _guess(NAME, config)["video_codec"] == "H.264"


@pytest.mark.parametrize("name", ["video_profile", "video_api", "color_depth"])
def test_added_value_of_the_other_video_vocabularies_is_detected(name: str) -> None:
    config = {"video_codec": {name: {"Probe": "zorg"}}}

    assert _guess("Movie.2020.1080p.x264.ZORG-GRP.mkv", config)[name] == "Probe"


@pytest.mark.parametrize("entry", ["zorg", ["zorg"], {"string": "zorg"}, [{"regex": ["zorg"]}]])
def test_words_added_to_any_default_value_join_its_words(entry: Any) -> None:
    default = load_config({"no_user_config": True})["advanced_config"]
    config: dict[str, Any] = {"video_codec": {}}
    for name, values in default["video_codec"].items():
        config["video_codec"][name] = dict.fromkeys(values, entry)
    config.update(_sources(dict.fromkeys(default["source"]["source"], entry)))

    merged = merge_options(default, config)

    for vocabularies, given in (
        (merged["video_codec"], default["video_codec"]),
        ({"source": merged["source"]["source"]}, {"source": default["source"]["source"]}),
    ):
        for name, values in given.items():
            for value, entries in values.items():
                added = entry if isinstance(entry, list) else [entry]
                assert vocabularies[name][value] == [*entries, *added], value


def test_word_added_to_a_default_codec_joins_its_words() -> None:
    config = {"video_codec": {"video_codec": {"VP9": "zorg"}}}

    assert _guess("Movie.2020.zorg-GRP.mkv", config)["video_codec"] == "VP9"
    assert _guess("Movie.2020.VP9-GRP.mkv", config)["video_codec"] == "VP9"


def test_default_entry_can_be_overridden() -> None:
    config = {"video_codec": {"video_codec": {"pristine": ["H.264"], "H.264": "zorg"}}}

    assert _guess("Movie.2020.zorg-GRP.mkv", config)["video_codec"] == "H.264"
    assert "video_codec" not in _guess(NAME, config)
    assert _guess("Movie.2020.x265-GRP.mkv", config)["video_codec"] == "H.265"


@pytest.mark.parametrize("entry", [{"string": "Beta-Max"}, {"regex": "Beta-Max"}, {"pattern": "re:Beta-Max"}])
@pytest.mark.parametrize(
    ("rip", "bare", "suffixed", "prefixed"),
    [
        ({}, True, False, False),
        ({"rip_suffix": None}, True, False, False),
        ({"rip_suffix": "optional"}, True, True, False),
        ({"rip_suffix": "required"}, False, True, False),
        ({"rip_prefix": "optional"}, True, False, True),
        ({"rip_prefix": "required"}, False, False, True),
    ],
)
def test_added_source_is_detected_with_the_rip_words_it_accepts(
    entry: dict[str, Any], rip: dict[str, Any], bare: bool, suffixed: bool, prefixed: bool
) -> None:
    config = _sources({"Betamax": {**entry, **rip}})

    for written, detected in (("beta-max", bare), ("BETA-MAXRip", suffixed), ("RipBeta-Max", prefixed)):
        guess = _guess(f"Movie.1985.{written}.x264-GRP.mkv", config)
        assert (guess.get("source") == "Betamax") is detected, written
        if detected:
            assert guess.get("other") == (None if written == "beta-max" else "Rip"), written


def test_dash_of_a_source_is_any_separator_in_a_regex_only() -> None:
    name = "Movie.1985.Beta.Max.x264-GRP.mkv"

    assert _guess(name, _sources({"Betamax": "re:Beta-Max"}))["source"] == "Betamax"
    assert "source" not in _guess(name, _sources({"Betamax": "Beta-Max"}))


def test_string_of_a_source_is_not_a_regex() -> None:
    config = _sources({"Probe": "zo.g+"})

    assert _guess("Movie.1985.zo.g+.x264-GRP.mkv", config)["source"] == "Probe"
    assert "source" not in _guess("Movie.1985.zorg.x264-GRP.mkv", config)


@pytest.mark.parametrize(
    "added",
    [
        {"string": "zorg", "rip_suffix": "optional"},
        [{"string": "zorg", "rip_suffix": "optional"}],
        ["zorg", "re:zorg-?Rip"],
    ],
)
def test_words_added_to_a_default_source_join_its_words(added: Any) -> None:
    api = GuessItApi()
    options = {"no_user_config": True, "advanced_config": _sources({"DVD": added})}

    for written in ("zorg", "ZorgRip", "DVD", "DVDRip", "DVD-9"):
        assert api.guessit(f"Movie.2020.{written}.x264-GRP.mkv", options)["source"] == "DVD", written
    for written in ("string", "rip_suffix"):
        assert "source" not in api.guessit(f"Movie.2020.{written}.x264-GRP.mkv", options), written


def test_default_source_can_be_overridden() -> None:
    config = _sources({"pristine": ["Blu-ray"], "Blu-ray": "zorg"})

    assert _guess("Movie.2020.zorg.x264-GRP.mkv", config)["source"] == "Blu-ray"
    assert "source" not in _guess(NAME, config)
    assert _guess("Movie.2020.DVDRip.x264-GRP.mkv", config)["source"] == "DVD"


@pytest.mark.parametrize("option", ["rip_prefix", "rip_suffix"])
@pytest.mark.parametrize("value", ["maybe", True, ["optional"]])
def test_unknown_presence_of_a_rip_word_is_refused(option: str, value: Any) -> None:
    with pytest.raises(ConfigurationException) as error:
        _guess(NAME, _sources({"Probe": {"string": "zorg", option: value}}))

    assert option in str(error.value)
    assert repr(value) in str(error.value)


@pytest.mark.parametrize("prefix", ["optional", "required"])
@pytest.mark.parametrize("suffix", ["optional", "required"])
def test_rip_words_on_both_sides_in_one_entry_are_refused(prefix: str, suffix: str) -> None:
    with pytest.raises(ConfigurationException, match=r"rip_prefix and rip_suffix in one entry.*zorg"):
        _guess(NAME, _sources({"Probe": {"string": "zorg", "rip_prefix": prefix, "rip_suffix": suffix}}))


def test_rip_words_on_either_side_take_two_entries() -> None:
    entries = [{"string": "zorg", "rip_prefix": "required"}, {"string": "zorg", "rip_suffix": "optional"}]

    for written, other in (("zorg", None), ("RipZorg", "Rip"), ("ZorgRip", "Rip")):
        guess = _guess(f"Movie.2020.{written}.x264-GRP.mkv", _sources({"Probe": entries}))
        assert (guess["source"], guess.get("other")) == ("Probe", other), written


def test_added_values_are_declared() -> None:
    config = {"video_codec": {"video_codec": {"ProRes": "prores"}}, **_sources({"Betamax": "betamax"})}
    properties = GuessItApi().properties({"no_user_config": True, "advanced_config": config})

    assert {"ProRes", "H.264"} <= set(properties["video_codec"])
    assert {"Betamax", "Blu-ray"} <= set(properties["source"])


@pytest.mark.parametrize("missing", ["video_codec", "source"])
def test_section_missing_from_a_full_configuration_is_the_default_one(tmp_path: Path, missing: str) -> None:
    options = _full_config(tmp_path, {}, missing)
    expected = GuessItApi().guessit(NAME, {"no_user_config": True})

    assert GuessItApi().guessit(NAME, options) == expected
    assert (expected["source"], expected["video_codec"]) == ("Blu-ray", "H.264")


def test_null_section_is_the_default_one(tmp_path: Path) -> None:
    guess = GuessItApi().guessit(NAME, _full_config(tmp_path, {"video_codec": None, "source": None}))

    assert (guess["source"], guess["video_codec"]) == ("Blu-ray", "H.264")


def test_section_holding_only_the_rip_words_keeps_the_default_sources(tmp_path: Path) -> None:
    rip_words = {"rip_prefix": "(?P<other>Zorg)-?", "rip_suffix": "-?(?P<other>Zorg)"}
    api, options = GuessItApi(), _full_config(tmp_path, {"source": rip_words})

    guess = api.guessit("Movie.2020.1080p.BDZorg.x264-GRP.mkv", options)

    assert (guess["source"], guess["other"]) == ("Blu-ray", "Rip")
    assert "source" not in api.guessit("Movie.2020.1080p.BDRip.x264-GRP.mkv", options)


def test_section_holding_only_sources_keeps_the_default_rip_words(tmp_path: Path) -> None:
    sources = {"source": {"Betamax": {"string": "betamax", "rip_suffix": "optional"}}}
    api, options = GuessItApi(), _full_config(tmp_path, {"source": sources})

    guess = api.guessit("Movie.1985.BetamaxRip.x264-GRP.mkv", options)

    assert (guess["source"], guess["other"]) == ("Betamax", "Rip")
    assert "source" not in api.guessit(NAME, options)


def test_empty_section_detects_nothing(tmp_path: Path) -> None:
    guess = GuessItApi().guessit(NAME, _full_config(tmp_path, {"video_codec": {}, "source": {}}))

    assert not {"video_codec", "source"} & set(guess)


def test_options_of_the_caller_are_left_as_they_are() -> None:
    options = {
        "no_user_config": True,
        "advanced_config": {
            "video_codec": {"video_codec": {"ProRes": {"pattern": "re:pro-?res"}}},
            "source": {"source": {"Betamax": [{"pattern": "betamax", "rip_suffix": "optional"}]}},
            "other": {
                "other": {
                    "_probe": {
                        "callable": "complete_words",
                        "complete_marker_words": ["Whole"],
                        "season_words": ["seasons?"],
                        "complete_article_words": ["The"],
                        "complete_prefix_words": ["The"],
                        "season_number_separators": ["&"],
                    }
                }
            },
        },
    }
    given = copy.deepcopy(options)

    for _ in range(2):
        guess = GuessItApi().guessit("Show.Whole.Season.2.BetamaxRip.ProRes-GRP", options)
        assert (guess["source"], guess["video_codec"]) == ("Betamax", "ProRes")
        assert guess["other"] == ["Complete", "Rip"]

    assert options == given
