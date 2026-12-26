#!/usr/bin/env python
"""
Numbers of any length, as ``int()`` refuses the ones of too many digits.
"""

from __future__ import annotations

from typing import Final

#: The most digits of a number. The limit of ``int()`` can be as low as 640 digits.
COUNTER_MAX_DIGITS: Final = 100


def parse_counter(value: str) -> int:
    """
    Convert the digits of a counter, cut one digit after the most it can have.

    The match of a cut number is removed by :class:`~guessit.rules.processors.RemoveOversizedCounters`.
    """
    return int(value[: COUNTER_MAX_DIGITS + 1])
