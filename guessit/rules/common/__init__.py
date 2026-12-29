#!/usr/bin/env python
"""
Common module
"""

from __future__ import annotations

from rebulk.remodule import re

seps = r" [](){}+*|=-_~#/\\.,;:＃"  # noqa: RUF001  # list of tags/words separators; the last is U+FF03 (fullwidth #)
seps_no_groups = seps.replace("[](){}", "")
seps_no_fs = seps.replace("/", "").replace("\\", "")

title_seps = r"-+/\|"  # separators for title

dash = (r"-", r"[" + re.escape(seps_no_fs) + "]")  # abbreviation used by many rebulk objects.
alt_dash = (r"@", r"[" + re.escape(seps_no_fs) + "]")  # abbreviation used by many rebulk objects.


def optional(pattern: str) -> str:
    """
    Make a regex pattern optional
    """
    return "(?:" + pattern + ")?"
