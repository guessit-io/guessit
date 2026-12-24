#!/usr/bin/env python
"""
Conflict solvers a configuration entry can name.

Each returns the match to remove, or ``__default__`` to leave the choice to the other solvers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rebulk.match import Match


def other_if_audio_codec(match: Match, other: Match) -> Any:
    """Win over an audio codec."""
    return other if other.name == "audio_codec" else "__default__"


def other_unless_strong_audio_channels(match: Match, other: Match) -> Any:
    """Give way to audio channels read from a separated token, win over anything else."""
    return match if other.name == "audio_channels" and "weak-audio_channels" not in other.tags else other


def match_over_video_codec_or_strong_episode(match: Match, conflicting: Match) -> Any:
    """Give way to a video codec, and to an episode that is not a weak one."""
    if conflicting.name in ("video_codec", "episode") and "weak-episode" not in conflicting.tags:
        return match
    return "__default__"


def other_if_special_episode_details(match: Match, other: Match) -> Any:
    """Win over the ``Special`` episode detail."""
    return other if other.name == "episode_details" and other.value == "Special" else "__default__"


def other_if_other_or_release_group(match: Match, other: Match) -> Any:
    """Win over the ``other`` property and over a release group."""
    return other if other.name in ("other", "release_group") else "__default__"
