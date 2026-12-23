#!/usr/bin/env python
"""
cd and cd_count properties
"""

from __future__ import annotations

from typing import Any

from rebulk import Rebulk
from rebulk.remodule import re

from ...config import load_config_patterns
from ..common import dash
from ..common.keys import CD, CD_COUNT
from ..common.pattern import is_disabled


def cd(config: dict[str, Any]) -> Rebulk:
    """
    Builder for rebulk object.

    :param config: rule configuration
    :type config: dict
    :return: Created Rebulk object
    :rtype: Rebulk
    """
    rebulk = Rebulk()
    rebulk = rebulk.regex_defaults(flags=re.IGNORECASE, abbreviations=[dash])
    rebulk.declare_keys(CD, CD_COUNT)

    for name, entry in (config or {}).items():
        disabled = _is_cd_count_disabled if _reads_only_cd_count(entry) else _is_cd_disabled
        load_config_patterns(rebulk, {name: entry}, {None: {"disabled": disabled}})

    return rebulk


def _is_cd_disabled(context: dict[str, Any] | None) -> bool:
    return is_disabled(context, "cd")


def _is_cd_count_disabled(context: dict[str, Any] | None) -> bool:
    return is_disabled(context, "cd_count")


def _reads_only_cd_count(entry: Any) -> bool:
    """Whether the patterns of a configuration entry have a group for ``cd_count`` and none for ``cd``."""
    patterns = str(entry)
    return "(?P<cd_count>" in patterns and "(?P<cd>" not in patterns
