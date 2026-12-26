#!/usr/bin/env python
"""
video_codec, video_profile, video_api and color_depth property
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rebulk import Rebulk, RemoveMatch, Rule
from rebulk.remodule import re

from ...config import load_config_patterns
from ..common import dash
from ..common.pattern import is_disabled
from ..common.priorities import BEFORE_CONFLICT_SOLVER, MAIN, VALIDATION
from ..common.validators import seps_after, seps_before, seps_surround

if TYPE_CHECKING:
    from rebulk.match import Match, Matches


def video_codec(config: dict[str, Any]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk()
    rebulk = rebulk.regex_defaults(flags=re.IGNORECASE, abbreviations=[dash]).string_defaults(ignore_case=True)
    rebulk.defaults(
        name="video_codec",
        tags=["source-suffix", "streaming_service.suffix"],
        disabled=lambda context: is_disabled(context, "video_codec"),
    )

    load_config_patterns(rebulk, config.get("video_codec"))

    # http://blog.mediacoderhq.com/h264-profiles-and-levels/
    # https://en.wikipedia.org/wiki/H.264/MPEG-4_AVC
    # https://en.wikipedia.org/wiki/Scalable_Video_Coding
    # https://en.wikipedia.org/wiki/AVCHD
    # https://en.wikipedia.org/wiki/H.265/HEVC
    rebulk.defaults(
        clear=True,
        name="video_profile",
        validator=seps_surround,
        disabled=lambda context: is_disabled(context, "video_profile"),
    )

    load_config_patterns(rebulk, config.get("video_profile"))

    rebulk.defaults(
        clear=True,
        name="video_api",
        validator=seps_surround,
        disabled=lambda context: is_disabled(context, "video_api"),
    )

    load_config_patterns(rebulk, config.get("video_api"))

    rebulk.defaults(
        clear=True,
        name="color_depth",
        validator=seps_surround,
        disabled=lambda context: is_disabled(context, "color_depth"),
    )

    load_config_patterns(rebulk, config.get("color_depth"))

    rebulk.rules(RemoveVideoCodecGluedToWord, ValidateVideoCodec, VideoProfileRule)

    return rebulk


def _is_glued_to_word(matches: Matches, codec: Match) -> bool:
    """Whether the codec directly follows something else than a separator or a match that may precede a codec."""
    return not seps_before(codec) and not matches.at_index(
        codec.start - 1, lambda match: "video-codec-prefix" in match.tags
    )


class RemoveVideoCodecGluedToWord(Rule):
    """
    Remove a video_codec that starts with the last letter of a word of the title, as in ``Bleach_264``,
    so that it does not take the number from the episode.

    One glued to another property (``WEBx264``, ``FRENCH.264``) is left to :class:`ValidateVideoCodec`.
    """

    priority = BEFORE_CONFLICT_SOLVER
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "video_codec")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""

        def is_property(match: Match) -> bool:
            return match.name != "video_codec" and not match.private

        return [
            codec
            for codec in matches.named("video_codec")
            if re.match(r"[a-z]" + dash[1] + r"\d", codec.raw or "", re.IGNORECASE)
            and input_string[: codec.start][-1:].isalpha()
            and not matches.at_index(codec.start - 1, is_property)
            and not matches.at_index(codec.start, is_property)
        ]


class ValidateVideoCodec(Rule):
    """
    Validate video_codec with source property or separated
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "video_codec")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []
        for codec in matches.named("video_codec"):
            if _is_glued_to_word(matches, codec):
                ret.append(codec)
                continue
            if not seps_after(codec) and not matches.at_index(
                codec.end + 1, lambda match: "video-codec-suffix" in match.tags
            ):
                ret.append(codec)
                continue
        return ret


class VideoProfileRule(Rule):
    """
    Rule to validate video_profile
    """

    priority = MAIN
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "video_profile")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        profile_list = matches.named("video_profile", lambda match: "video_profile.rule" in match.tags)
        ret: list[Match] = []
        for profile in profile_list:
            codec = matches.at_span(profile.span, lambda match: match.name == "video_codec", 0)
            if not codec:
                codec = matches.previous(profile, lambda match: match.name == "video_codec", 0)
            if not codec:
                codec = matches.next(profile, lambda match: match.name == "video_codec", 0)
            if not codec:
                ret.append(profile)
        return ret
