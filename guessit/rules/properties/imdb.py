#!/usr/bin/env python
"""
imdb_id, tmdb_id and tvdb_id properties
"""

from __future__ import annotations

from typing import Any

from rebulk import Rebulk
from rebulk.remodule import re

from ..common.pattern import is_disabled
from ..common.validators import seps_surround


def imdb(config: dict[str, Any]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk()
    rebulk = rebulk.regex_defaults(flags=re.IGNORECASE)
    rebulk.defaults(validator=seps_surround)

    # IMDb ids are `tt` followed by 7-8 digits, e.g. "Movie.2020.tt1234567.1080p".
    rebulk.regex(
        r"tt\d{7,8}",
        name="imdb_id",
        formatter=lambda value: value.lower(),
        disabled=lambda context: is_disabled(context, "imdb_id"),
    )

    # TMDb / TVDb ids in Plex/Jellyfin-style naming: {tmdb-12345}, [tvdbid-12345],
    # tmdb=12345, etc. Capture the numeric id only.
    rebulk.regex(
        r"tmdb(?:id)?[-=]?(?P<tmdb_id>\d{1,9})",
        name="tmdb_id",
        private_parent=True,
        children=True,
        formatter=int,
        disabled=lambda context: is_disabled(context, "tmdb_id"),
    )
    rebulk.regex(
        r"tvdb(?:id)?[-=]?(?P<tvdb_id>\d{1,9})",
        name="tvdb_id",
        private_parent=True,
        children=True,
        formatter=int,
        disabled=lambda context: is_disabled(context, "tvdb_id"),
    )

    return rebulk
