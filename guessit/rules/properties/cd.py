#!/usr/bin/env python
"""
cd and cd_count properties
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rebulk import Rebulk, RemoveMatch, Rule
from rebulk.remodule import re

from ...config import load_config_patterns
from ..common import dash
from ..common.keys import CD, CD_COUNT
from ..common.pattern import is_disabled_with
from ..common.priorities import BEFORE_CONFLICT_SOLVER

if TYPE_CHECKING:
    from rebulk.match import Match, Matches


def cd(config: dict[str, Any]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk(disabled=lambda context: is_disabled_with(context, "cd", "cd_count"))
    rebulk = rebulk.regex_defaults(flags=re.IGNORECASE, abbreviations=[dash])
    rebulk.declare_keys(CD, CD_COUNT)

    load_config_patterns(rebulk, config)

    return rebulk.rules(DiscNumberAfterEpisode)


class DiscNumberAfterEpisode(Rule):
    """
    Remove a disc number stuck to a number that is neither a season nor an episode: "AC3CD1".

    Runs before the conflict solver, so that it does not take the place of a disc count: "2CD1".
    """

    priority = BEFORE_CONFLICT_SOLVER
    consequence = RemoveMatch

    def when(self, matches: Matches, context: dict[str, Any] | None) -> Any:
        def is_stuck_to_other(match: Match) -> bool:
            return "after-episode" in match.tags and not matches.ending(
                match.initiator.start, lambda m: m.name in ("season", "episode", "version") and not m.private
            )

        return matches.range(predicate=is_stuck_to_other)
