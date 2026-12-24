#!/usr/bin/env python
"""
part property
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rebulk import Rebulk
from rebulk.remodule import re

from ...reutils import build_or_pattern, word_forms
from ..common import dash
from ..common.pattern import is_disabled
from ..common.validators import and_, int_coercable, seps_surround

if TYPE_CHECKING:
    from rebulk.match import Match

    from ..common.numeral import Numerals


def part(config: dict[str, Any], numerals: Numerals) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :param numerals: the numbers to detect
    :type numerals: Numerals
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk(disabled=lambda context: is_disabled(context, "part"))
    rebulk.regex_defaults(flags=re.IGNORECASE, abbreviations=[dash], validator={"__parent__": seps_surround})

    prefixes = [form for prefix in config["prefixes"] for form in word_forms(prefix)]

    def validate_roman(match: Match) -> bool:
        """
        Validate a roman match if surrounded by separators
        :param match:
        :type match:
        :return:
        :rtype:
        """
        if match.raw is not None and int_coercable(match.raw):
            return True
        return bool(seps_surround(match))

    rebulk.regex(
        build_or_pattern(prefixes) + r"-?(?P<part>" + numerals.pattern + r")",
        prefixes=prefixes,
        validate_all=True,
        private_parent=True,
        children=True,
        formatter=numerals.parse,
        validator={"part": and_(validate_roman, lambda m: 0 < m.value < 100)},
    )

    return rebulk
