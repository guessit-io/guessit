#!/usr/bin/env python
"""
JSON Utils
"""

import json
from typing import Any

from rebulk.match import Match

from .serialization import match_to_dict


class GuessitEncoder(json.JSONEncoder):
    """
    JSON Encoder for guessit response
    """

    def default(self, o: Any) -> Any:
        if isinstance(o, Match):
            return match_to_dict(o)
        if hasattr(o, "name"):  # Babelfish languages/countries long name
            return str(o.name)
        # pragma: no cover
        return str(o)
