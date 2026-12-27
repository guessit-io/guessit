#!/usr/bin/env python
"""
audio_codec, audio_profile and audio_channels property
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rebulk import Rebulk, RemoveMatch, Rule
from rebulk.remodule import re

from ...config import load_config_patterns
from ...reutils import build_or_pattern
from ..common import dash, seps
from ..common.pattern import is_disabled
from ..common.priorities import BEFORE_CONFLICT_SOLVER, MAIN, RANGE_EXPANSION, VALIDATION
from ..common.validators import seps_after, seps_before

if TYPE_CHECKING:
    from rebulk.match import Match, Matches

audio_properties = ["audio_codec", "audio_profile", "audio_channels"]


def audio_codec(config: dict[str, Any]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk().regex_defaults(flags=re.IGNORECASE, abbreviations=[dash]).string_defaults(ignore_case=True)

    def audio_codec_priority(match1: Match, match2: Match) -> Any:
        """
        Gives priority to audio_codec
        :param match1:
        :type match1:
        :param match2:
        :type match2:
        :return:
        :rtype:
        """
        if match1.name == "audio_codec" and match2.name in ["audio_profile", "audio_channels"]:
            return match2
        if match1.name in ["audio_profile", "audio_channels"] and match2.name == "audio_codec":
            return match1
        return "__default__"

    rebulk.defaults(
        name="audio_codec",
        conflict_solver=audio_codec_priority,
        disabled=lambda context: is_disabled(context, "audio_codec"),
    )

    load_config_patterns(rebulk, config.get("audio_codec"))

    rebulk.defaults(clear=True, name="audio_profile", disabled=lambda context: is_disabled(context, "audio_profile"))

    load_config_patterns(rebulk, config.get("audio_profile"))

    rebulk.defaults(clear=True, name="audio_channels", disabled=lambda context: is_disabled(context, "audio_channels"))

    load_config_patterns(rebulk, config.get("audio_channels"))

    rebulk.rules(
        AudioTracksRule(config["audio_tracks_markers"]),
        DtsHDRule,
        DtsRule,
        AacRule,
        DolbyDigitalRule,
        AudioValidatorRule,
        HqConflictRule,
        AudioChannelsValidatorRule,
    )

    return rebulk


class AudioTracksRule(Rule):
    """
    Extend audio channels to the number of tracks that follows them ("5.1x2"), and remove what else reads it.

    The number has one digit and no zero, unlike an episode: "Show.5.1x02".
    """

    priority = BEFORE_CONFLICT_SOLVER
    consequence = RemoveMatch

    def __init__(self, tracks_markers: list[str]) -> None:
        super().__init__()
        self._tracks_re = re.compile(build_or_pattern(tracks_markers, escape=True) + r"[1-9](?![^\W_])", re.IGNORECASE)

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        input_string = matches.input_string or ""
        extended: list[tuple[Match, int]] = []
        for channels in matches.named("audio_channels"):
            tracks = self._tracks_re.match(input_string, channels.end)
            if not tracks or matches.at_match(channels, lambda m: "expected" in m.tags):
                continue
            after_audio = matches.previous(channels, _is_audio, 0)
            if ("." in (channels.raw or "") and seps_before(channels)) or (
                after_audio and not input_string[after_audio.end : channels.start].strip(seps)
            ):
                extended.append((channels, tracks.end()))
        return extended

    def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> None:
        for channels, end in when_response:
            others = matches.range(channels.start, end, lambda m: m.name != "audio_channels")
            read_from_tracks = {id(other.initiator) for other in others if other.initiator.start >= channels.start}
            for other in [match for match in matches if match in others or id(match.initiator) in read_from_tracks]:
                matches.remove(other)
            matches.remove(channels)
            channels.end = end
            matches.append(channels)


def _is_audio(match: Match) -> bool:
    return match.name in audio_properties


class AudioValidatorRule(Rule):
    """
    Remove audio properties if not surrounded by separators and not next each others
    """

    priority = VALIDATION
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []

        audio_list = matches.range(predicate=lambda match: match.name in audio_properties)
        for audio in audio_list:
            if not seps_before(audio):
                valid_before = matches.range(audio.start - 1, audio.start, lambda match: match.name in audio_properties)
                if not valid_before:
                    ret.append(audio)
                    continue
            if not seps_after(audio):
                valid_after = matches.range(audio.end, audio.end + 1, lambda match: match.name in audio_properties)
                if not valid_after:
                    ret.append(audio)
                    continue

        return ret


class AudioProfileRule(Rule):
    """
    Abstract rule to validate audio profiles
    """

    priority = VALIDATION
    dependency = AudioValidatorRule
    consequence = RemoveMatch

    def __init__(self, codec: str) -> None:
        super().__init__()
        self.codec = codec

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "audio_profile")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        profile_list = matches.named(
            "audio_profile", lambda match: "audio_profile.rule" in match.tags and self.codec in match.tags
        )
        ret: list[Match] = []
        for profile in profile_list:
            codec = matches.at_span(
                profile.span, lambda match: match.name == "audio_codec" and match.value == self.codec, 0
            )
            if not codec:
                codec = matches.previous(
                    profile, lambda match: match.name == "audio_codec" and match.value == self.codec, 0
                )
            if not codec:
                codec = matches.next(
                    profile, lambda match: match.name == "audio_codec" and match.value == self.codec, 0
                )
            if not codec:
                ret.append(profile)
            if codec:
                ret.extend(matches.conflicting(profile))
        return ret


class DtsHDRule(AudioProfileRule):
    """
    Rule to validate DTS-HD profile
    """

    def __init__(self) -> None:
        super().__init__("DTS-HD")


class DtsRule(AudioProfileRule):
    """
    Rule to validate DTS profile
    """

    def __init__(self) -> None:
        super().__init__("DTS")


class AacRule(AudioProfileRule):
    """
    Rule to validate AAC profile
    """

    def __init__(self) -> None:
        super().__init__("AAC")


class DolbyDigitalRule(AudioProfileRule):
    """
    Rule to validate Dolby Digital profile
    """

    def __init__(self) -> None:
        super().__init__("Dolby Digital")


class HqConflictRule(Rule):
    """
    Solve conflict between HQ from other property and from audio_profile.

    Runs after the audio profile rules of the validation: only a profile they kept takes the span
    from the other property.
    """

    priority = MAIN
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "audio_profile")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        hq_audio = matches.named("audio_profile", lambda m: m.value == "High Quality")
        hq_audio_spans = [match.span for match in hq_audio]
        return matches.named("other", lambda m: m.span in hq_audio_spans)


class AudioChannelsValidatorRule(Rule):
    """
    Remove audio_channel if no audio codec as previous match.
    """

    priority = RANGE_EXPANSION
    consequence = RemoveMatch

    def enabled(self, context: dict[str, Any] | None) -> bool:
        return not is_disabled(context, "audio_channels")

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        ret: list[Match] = []

        for audio_channel in matches.tagged("weak-audio_channels"):
            valid_before = matches.range(
                audio_channel.start - 1, audio_channel.start, lambda match: match.name == "audio_codec"
            )
            if not valid_before:
                ret.append(audio_channel)

        return ret
