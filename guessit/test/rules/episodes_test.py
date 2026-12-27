#!/usr/bin/env python
from __future__ import annotations

from time import perf_counter, process_time

import pytest

from ... import guessit


@pytest.mark.parametrize("options", [{}, {"type": "episode"}])
def test_long_run_of_digits_does_not_freeze(options: dict[str, str]) -> None:
    guessit("Movie.2020.x264-GROUP.mkv")

    start = perf_counter()
    guessit("Movie.2020.x264-" + "1" * 2000 + ".mkv", options)

    assert perf_counter() - start < 5


def test_time_grows_with_the_length_of_a_run_of_episodes() -> None:
    def seconds(length: int) -> float:
        start = process_time()
        guessit("Movie." + "e1" * (length // 2) + ".mkv")
        return process_time() - start

    guessit("Movie.e1.mkv")

    assert min(seconds(2000) for _ in range(3)) < 3 * min(seconds(1000) for _ in range(3))


def test_advanced_title_keeps_the_filepart_tag() -> None:
    result = guessit("Adam-12/S01E02 The Show.mkv", {"advanced": True})

    assert result["title"].value == "Adam-12"
    assert "filepart-title" in result["title"].tags
