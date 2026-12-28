"""Shared representation of advanced matches for JSON and YAML."""

from __future__ import annotations

from collections import OrderedDict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rebulk.match import Match


def match_to_dict(match: Match) -> OrderedDict[str, Any]:
    """Keep the same field order in both formats and omit empty raw text."""
    result: OrderedDict[str, Any] = OrderedDict()
    result["value"] = match.value
    if match.raw:
        result["raw"] = match.raw
    result["start"] = match.start
    result["end"] = match.end
    return result
