#!/usr/bin/env python
"""Tests for the ``includes`` and ``excludes`` options, on every property guessit emits."""

from __future__ import annotations

from functools import cache
from typing import Any

import pytest

from .. import guessit
from ..rules.common.pattern import is_disabled
from ..rules.properties.cd import cd
from ..schema_generated import GUESSIT_SCHEMA

#: Names of the schema that no guess may hold.
NEVER_EMITTED = {"another", "height", "scan_type", "width"}

PROPERTIES = sorted(set(GUESSIT_SCHEMA) - NEVER_EMITTED)

#: Names of the YAML corpus that carry, together, every property.
NAMES = [
    "[Tsundere] Boku wa Tomodachi ga Sukunai - 03 [BDRip h264 1920x1080 10bit FLAC][AF0C22CC].mkv",
    "[Hatsuyuki-Kaitou]_Fairy_Tail_2_-_16-20_(191-195)_[720p][10bit].torrent",
    "Mind.Field.S02E06.The.Power.of.Suggestion.1440p.H264.WEBDL.Subtitles/"
    "The Power of Suggestion - Mind Field S2 (Ep 6) (1440p_24fps_H264-384kbit_AAC 6Ch).mp4",
    "Powers (2015) S01E01 Pilot 2160p Sony WEBRip DTS-HD MA 5.1 x264-TrollUHD",
    "Movies/Fantastic Mr Fox/Fantastic.Mr.Fox.2009.DVDRip.{x264+LC-AAC.5.1}{Fr-Eng}{Sub.Fr-Eng}-™."
    "[sharethefiles.com].mkv",
    "/movies/James_Bond-f21-Casino_Royale-x02-Stunts.mkv",
    "Battle Royale (2000)/Battle.Royale.(Batoru.Rowaiaru).(2000).(Special.Edition).CD1of2.DVDRiP.XviD-[ZeaL].avi",
    "Queen - A Kind of Magic (Alternative Extended Version) 2CD 2014",
    "Show.Name.US.S12E20.Nice.Title.720p.CW.WEBRip.AAC2.0.x264-monkee",
    "[Coalgirls]_Bakemonogatari_OP4a_(1920x1080_Blu-ray_FLAC)_[AF4FF3CC].mkv",
    "Fullmetal_Alchemist_Brotherhood_ED2v2_Clean_[BD_1080p][AtsA][0F81F8F7].mkv",
    "The.Daily.Show.2015.07.01.Kirsten.Gillibrand.Extended.720p.CC.WEBRip.AAC2.0.x264-BTW.mkv",
    "El.Principe.2014.S01D01.SPANiSH.COMPLETE.BLURAY-COJONUDO",
    "FlexGet.Series.2013.14.of.21.Title.Here.720p.HDTV.AAC5.1.x264-NOGRP",
    "Series/Breaking Bad/Minisodes/Breaking.Bad.(Minisodes).01.Good.Cop.Bad.Cop.WEBRip.XviD.avi",
    "/home/disaster/Videos/TV/Merlin/merlin_2008.5x02.arthurs_bane_part_two.repack.720p_hdtv_x264-fov.mkv",
    "Something.Season.2of5.3of9.Ep.Title.HDTV.torrent",
    "www.4MovieRulz.be - Ginny Weds Sunny (2020) 1080p Hindi Proper HDRip x264 DD5.1 - 2.4GB ESub.mkv",
    "Movie.Name.2020.tt1234567.1080p.BluRay.x264-GRP.mkv",
    "Movie.Name.2020.{tmdb-12345}.1080p.x264-GRP.mkv",
    "Show.Name.S01E02.[tvdbid-67890].720p.HDTV.x264-GRP.mkv",
    "24.S01E02.1080p.BluRay.REMUX.AVC.DD.2.0-EPSiLON-xpost/eb518eaf33f641a1a8c6e0973a67aec2.mkv",
    "Street.Kings.2008.BluRay.1080p.DTS.x264.dxva EuReKA.mkv",
    "Justin Timberlake - MTV Video Music Awards 2013 1080i 32 Mbps DTS-HD 5.1.ts",
    "Manga.Title.vol.3.720p.x264-GRP.mkv",
    "Show Name - S32-Week 45-Ep 6478",
    "Movie.2020.BRRip.x264-GRP.mkv",
    "Movie.2020.WEBCap.mkv",
    "Movie.2020.BRScr.mkv",
    "Movie.2020.VQ.VFF.1080p.WEB.H264-GRP",
]


@cache
def _emitted(name: str) -> frozenset[str]:
    return frozenset(guessit(name))


@pytest.mark.parametrize("name", PROPERTIES)
def test_an_excluded_property_is_never_emitted(name: str) -> None:
    carriers = [string for string in NAMES if name in _emitted(string)]
    assert carriers, f"no name of the test carries {name}"

    allowed = set(PROPERTIES) - {name}
    others = {string: set(guessit(string, {"excludes": [name]})) - allowed for string in carriers}
    assert not {string: names for string, names in others.items() if names}


@pytest.mark.parametrize("name", PROPERTIES)
def test_a_property_included_alone_comes_alone(name: str) -> None:
    others = {string: set(guessit(string, {"includes": [name]})) - {name} for string in NAMES}

    assert not {string: names for string, names in others.items() if names}


@pytest.mark.parametrize(
    ("string", "name", "value"),
    [
        ("Movie.2020.c329b27187d44a94b4a25b21502db552.mkv", "uuid", "c329b27187d44a94b4a25b21502db552"),
        ("Movie.2020.tmdbid-1234.mkv", "tmdb_id", 1234),
        ("Show.Name.S01E02.[tvdbid-67890].720p.mkv", "tvdb_id", 67890),
        ("Show Name - S32-Week 45-Ep 6478", "week", 45),
        ("Movie.2020.REPACK2.1080p.mkv", "proper_count", 2),
        ("Movie.2020.RERIP.1080p.mkv", "proper_count", 1),
        ("Queen - A Kind of Magic 2CD 2014", "cd_count", 2),
        ("Movie cd1of3.avi", "cd_count", 3),
    ],
)
def test_a_property_with_its_own_pattern_is_detected_alone(string: str, name: str, value: Any) -> None:
    assert dict(guessit(string, {"includes": [name]})) == {name: value}


@pytest.mark.parametrize(
    ("string", "name", "companions"),
    [
        ("Show.S02E05.mkv", "season", ["episode"]),
        ("Show.S02E05.mkv", "episode", ["season"]),
        ("Show.S01D02.mkv", "disc", ["season", "episode"]),
        ("Fairy_Tail_2_-_16-20_(191-195).mkv", "absolute_episode", ["episode"]),
        ("Bleach s16e03e04 313-314", "absolute_episode", ["episode", "season"]),
        ("Show.5of12.mkv", "episode_count", ["episode"]),
        ("Something.Season.2of5.mkv", "season_count", ["season"]),
        ("Show E05v2.mkv", "version", ["episode"]),
        ("Show_ED2v2.mkv", "version", ["other"]),
        ("Show_ED2v2.mkv", "credits_number", ["other"]),
        ("Movie Title-x01-Other Title.mkv", "bonus_title", ["bonus"]),
        ("Film Title-f01-Series Title.mkv", "film_title", ["film"]),
        ("Queen - A Kind.of.Magic", "alternative_title", ["title"]),
        ("Movie 1920x800.mkv", "aspect_ratio", ["screen_size"]),
        ("1080p25", "frame_rate", ["screen_size"]),
        ("h265-HP", "video_profile", ["video_codec"]),
        ("hevc10", "color_depth", ["video_codec"]),
        ("DTS.ES", "audio_profile", ["audio_codec"]),
        ("DD5.1", "audio_channels", ["audio_codec"]),
        ("Movie.2020.AAC2.0.mkv", "audio_codec", ["audio_channels"]),
        ("Movie.2020.BluRay.20Mbps.x264.mkv", "video_bit_rate", ["audio_bit_rate", "source"]),
        ("Movie.2020.1080p.20Mbps.mkv", "video_bit_rate", ["audio_bit_rate", "screen_size"]),
        ("Show.S01E02.NF.WEBRip.mkv", "streaming_service", ["source"]),
        ("poster.jpg", "other", ["title", "container"]),
        ("Show.S2020E05.mkv", "year", ["season", "episode"]),
        ("Movie.2020.DVDRip.mkv", "other", ["source"]),
        ("Movie.2020.PROPER.mkv", "proper_count", ["year"]),
    ],
)
def test_a_joined_property_is_detected_with_its_companions(string: str, name: str, companions: list[str]) -> None:
    assert name not in guessit(string, {"includes": [name]})
    assert name in guessit(string, {"includes": [name, *companions]})


@pytest.mark.parametrize(
    ("string", "excluded", "kept"),
    [
        ("Movie.2020.tmdbid-1234.mkv", "imdb_id", "tmdb_id"),
        ("Movie.2020.tvdbid-1234.mkv", "imdb_id", "tvdb_id"),
        ("Movie.2020.c329b27187d44a94b4a25b21502db552.mkv", "crc32", "uuid"),
        ("Movie Title-x01-Other Title.mkv", "bonus_title", "bonus"),
        ("Movie.2020.DVDRip.x264-GRP.mkv", "other", "source"),
        ("Movie.2020.1080p.BluRay.20Mbps.x264.DTS.1509kbps.mkv", "video_bit_rate", "audio_bit_rate"),
    ],
)
def test_excluding_a_property_keeps_its_neighbour(string: str, excluded: str, kept: str) -> None:
    assert guessit(string, {"excludes": [excluded]})[kept] == guessit(string)[kept]


def test_excluding_other_leaves_the_proper_words_to_the_title() -> None:
    result = guessit("DVD.Real.XViD", {"excludes": ["other"]})

    assert "proper_count" not in result
    assert result["title"] == "Real"


@pytest.mark.parametrize(
    ("string", "kept"),
    [
        ("Movie.S01.CD2.avi", {"season": 1, "type": "episode"}),
        ("Movie.(2010).DVDRip.AC3.CD1.avi", {"year": 2010, "audio_codec": "Dolby Digital"}),
        ("Movie.12.cd1of2.avi", {"episode": 12}),
        ("Movie cd1of3.avi", {"title": "Movie cd1of3"}),
        ("Movie 2CD 2014.avi", {"title": "Movie 2CD", "year": 2014}),
    ],
)
def test_excluding_cd_invents_no_count(string: str, kept: dict[str, Any]) -> None:
    result = guessit(string, {"excludes": ["cd"]})

    assert "cd_count" not in result
    assert {name: result.get(name) for name in kept} == kept


def test_a_custom_entry_can_mix_both_cd_patterns() -> None:
    patterns = ["cd-?(?P<cd>\\d+)(?:of(?P<cd_count>\\d+))?", "(?P<cd_count>\\d+)-?cds?"]
    entry = [{"regex": pattern, "children": True, "private_parent": True} for pattern in patterns]

    matches = cd({"_mixed": entry}).matches("Movie 2CD", {"includes": ["cd_count"]})

    assert dict(matches.to_dict()) == {"cd_count": 2}


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({"includes": ["source", "video_bit_rate"]}, set()),
        ({"excludes": ["audio_codec", "audio_bit_rate"]}, set()),
        ({"includes": ["source", "video_bit_rate", "audio_bit_rate", "audio_codec"]}, {"audio_bit_rate"}),
        ({"excludes": ["video_bit_rate"]}, {"audio_bit_rate"}),
        ({}, {"audio_bit_rate"}),
    ],
)
def test_an_audio_bit_rate_never_comes_as_a_video_one(options: dict[str, Any], expected: set[str]) -> None:
    result = guessit("Movie.2020.BluRay.384kbps.AC3.mkv", options)

    assert {name for name in result if name.endswith("bit_rate")} == expected


def test_including_year_and_season_does_not_invent_a_season() -> None:
    with_year = guessit("Show.2020.E05.mkv", {"includes": ["season", "episode", "year"]})
    explicit_season = guessit("Show.S2020E05.mkv", {"includes": ["season", "episode", "year"]})

    assert dict(with_year) == {"year": 2020, "episode": 5}
    assert dict(explicit_season) == {"year": 2020, "season": 2020, "episode": 5}


def test_excluding_the_week_leaves_its_word_to_the_title() -> None:
    result = guessit("Show.Week.45.mkv", {"excludes": ["week"]})

    assert (result["title"], result["episode"]) == ("Show Week", 45)


def test_including_only_the_count_keeps_the_title_of_an_artwork() -> None:
    assert guessit("poster.jpg", {"includes": ["title", "container", "proper_count"]})["title"] == "poster"


@pytest.mark.parametrize("options", [{"excludes": ["other"]}, {"includes": ["source", "title"]}])
def test_the_filter_keeps_the_input_string_and_the_details_of_the_matches(options: dict[str, Any]) -> None:
    string = "Movie.2020.DVDRip.x264-GRP.mkv"

    result = guessit(string, {**options, "advanced": True, "output_input_string": True})

    assert result["input_string"] == string
    assert result["source"].initiator.raw == "DVDRip"
    assert not [name for name in result if name != "input_string" and is_disabled(options, name)]
