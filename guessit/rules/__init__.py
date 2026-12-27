#!/usr/bin/env python
"""
Rebulk object default builder
"""

from __future__ import annotations

import json
from copy import deepcopy
from functools import cache
from typing import Any

from rebulk import Rebulk

from ..options import read_text
from .common.numeral import CjkNumerals, Numerals
from .markers.groups import groups
from .markers.path import path
from .processors import processors
from .properties.audio_codec import audio_codec
from .properties.bit_rate import bit_rate
from .properties.bonus import bonus
from .properties.cd import cd
from .properties.container import container
from .properties.country import country
from .properties.crc import crc
from .properties.date import date
from .properties.edition import edition
from .properties.episode_title import episode_title
from .properties.episodes import episodes
from .properties.film import film
from .properties.imdb import imdb
from .properties.language import language
from .properties.language_variant import language_variant
from .properties.mimetype import mimetype
from .properties.other import other
from .properties.part import part
from .properties.release_group import release_group
from .properties.screen_size import screen_size
from .properties.size import size
from .properties.source import source
from .properties.streaming_service import streaming_service
from .properties.title import title
from .properties.type import type_
from .properties.video_codec import video_codec
from .properties.volume import volume
from .properties.website import website


@cache
def _default_config() -> dict[str, Any]:
    config: dict[str, Any] = json.loads(read_text("guessit.config", "options.json"))["advanced_config"]
    return config


def _section(config: dict[str, Any], name: str) -> dict[str, Any]:
    """
    A section with all of its keys: the ones it does not give are those of the default configuration.

    An empty section, as opposed to a missing one, empties each vocabulary.
    """
    default = _default_config()[name]
    section = config.get(name)
    if section is None:
        section = {}
    elif not section:
        section = {key: type(value)() for key, value in default.items() if isinstance(value, (dict, list))}
    given = {
        key: [value] if isinstance(value, str) and isinstance(default.get(key), list) else value
        for key, value in section.items()
        if value is not None
    }
    # Copied, as the loading of the patterns changes some of the entries.
    return {**{key: deepcopy(value) for key, value in default.items() if key not in given}, **given}


def rebulk_builder(config: dict[str, Any]) -> Rebulk:
    """
    Default builder for main Rebulk object used by api.
    :return: Main Rebulk object
    :rtype: Rebulk
    """

    def _config(name: str) -> Any:
        return config.get(name, {})

    rebulk = Rebulk()

    common_words = frozenset(_config("common_words"))
    year_config = _section(config, "year")
    episodes_config = _section(config, "episodes")
    numerals_config = _section(config, "numerals")
    numerals = Numerals(numerals_config)
    ambiguous_title_words = frozenset(_section(config, "language")["ambiguous_title_words"])

    forbidden_group_names = frozenset(_config("release_group").get("forbidden_names", ()))

    rebulk.rebulk(path(_config("path")))
    rebulk.rebulk(groups(_config("groups")))

    rebulk.rebulk(episodes(episodes_config, year_config, numerals, CjkNumerals(numerals_config)))
    rebulk.rebulk(container(_section(config, "container")))
    rebulk.rebulk(source(_section(config, "source")))
    rebulk.rebulk(video_codec(_section(config, "video_codec")))
    rebulk.rebulk(audio_codec(_config("audio_codec")))
    rebulk.rebulk(screen_size(_section(config, "screen_size")))
    rebulk.rebulk(website(_config("website")))
    rebulk.rebulk(date(_config("date"), year_config))
    rebulk.rebulk(title(_section(config, "title"), episodes_config, ambiguous_title_words, forbidden_group_names))
    rebulk.rebulk(episode_title(_config("episode_title")))
    rebulk.rebulk(language(_config("language"), common_words))
    rebulk.rebulk(language_variant(_config("language_variant")))
    rebulk.rebulk(country(_config("country"), common_words))
    rebulk.rebulk(release_group(_config("release_group")))
    rebulk.rebulk(streaming_service(_config("streaming_service")))
    rebulk.rebulk(other(_section(config, "other")))
    rebulk.rebulk(size(_config("size")))
    rebulk.rebulk(bit_rate(_config("bit_rate")))
    rebulk.rebulk(edition(_config("edition")))
    rebulk.rebulk(cd(_config("cd")))
    rebulk.rebulk(bonus(_config("bonus")))
    rebulk.rebulk(film(_config("film")))
    rebulk.rebulk(part(_config("part"), numerals))
    rebulk.rebulk(crc(_config("crc")))
    rebulk.rebulk(volume(_config("volume")))
    rebulk.rebulk(imdb(_config("imdb")))

    rebulk.rebulk(processors(_config("processors"), year_config))

    rebulk.rebulk(mimetype(_config("mimetype")))
    rebulk.rebulk(type_(_config("type")))

    def customize_properties(properties: dict[str, Any]) -> dict[str, Any]:
        """
        Customize default rebulk properties
        """
        count = properties["count"]
        del properties["count"]

        properties["season_count"] = count
        properties["episode_count"] = count

        return properties

    rebulk.customize_properties = customize_properties  # type: ignore[attr-defined]

    return rebulk
