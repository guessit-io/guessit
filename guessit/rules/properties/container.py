#!/usr/bin/env python
"""
container property
"""

from __future__ import annotations

from typing import Any

from rebulk import Rebulk
from rebulk.remodule import re

from ...reutils import build_or_pattern
from ..common import seps
from ..common.pattern import is_disabled
from ..common.validators import seps_surround


def container(config: dict[str, Any]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk(disabled=lambda context: is_disabled(context, "container"))
    rebulk = rebulk.regex_defaults(flags=re.IGNORECASE).string_defaults(ignore_case=True)
    rebulk.defaults(
        name="container",
        formatter=lambda value: value.strip(seps).lower(),
        tags=["extension"],
        conflict_solver=lambda match, other: (
            other
            if other.name in ("source", "video_codec") or (other.name == "container" and "extension" not in other.tags)
            else "__default__"
        ),
    )

    subtitles = config["subtitles"]
    info = config["info"]
    videos = config["videos"]
    torrent = config["torrent"]
    nzb = config["nzb"]
    archives = config.get("archives", [])
    images = config.get("images", [])

    def extension(exts: list[str], tag: str, escape: bool = False) -> None:
        rebulk.regex(
            r"\." + build_or_pattern(exts, escape=escape) + "$",
            exts=exts,
            tags=["extension", tag],
            properties={"container": [ext.lower() for ext in exts]},
        )

    extension(subtitles, "subtitle")
    extension(info, "info")
    extension(videos, "video")
    extension(torrent, "torrent")
    extension(nzb, "nzb")
    if archives:
        # escape=True because of "7z"; split RAR volumes (.r00/.r01/…) handled separately.
        extension(archives, "archive", escape=True)
        rebulk.regex(r"\.r\d{2}$", tags=["extension", "archive"])
    if images:
        extension(images, "image", escape=True)

    rebulk.defaults(
        clear=True,
        name="container",
        validator=seps_surround,
        formatter=lambda s: s.lower(),
        conflict_solver=lambda match, other: (
            match
            if other.name in ("source", "video_codec") or (other.name == "container" and "extension" in other.tags)
            else "__default__"
        ),
    )

    def word(exts: list[str], tag: str) -> None:
        rebulk.string(*exts, tags=[tag], properties={"container": [ext.lower() for ext in exts]})

    word([sub for sub in subtitles if sub not in ("sub", "ass")], "subtitle")
    word(videos, "video")
    word(torrent, "torrent")
    word(nzb, "nzb")

    return rebulk
