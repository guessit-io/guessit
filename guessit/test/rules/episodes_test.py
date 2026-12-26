#!/usr/bin/env python
from __future__ import annotations

from time import perf_counter

import pytest

from ... import guessit


@pytest.mark.parametrize("options", [{}, {"type": "episode"}])
def test_long_run_of_digits_does_not_freeze(options: dict[str, str]) -> None:
    guessit("Movie.2020.x264-GROUP.mkv")

    start = perf_counter()
    guessit("Movie.2020.x264-" + "1" * 2000 + ".mkv", options)

    assert perf_counter() - start < 5
