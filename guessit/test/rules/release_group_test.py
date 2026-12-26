#!/usr/bin/env python
from __future__ import annotations

import re
from itertools import product
from time import perf_counter

import pytest

from ... import guessit
from ...rules.properties.release_group import join_individual_and_group


def test_join_individual_and_group_matches_the_expression() -> None:
    expression = re.compile(r"(.+)\)\s?\[(.+)\]")
    for length in range(8):
        for characters in product(")[] \na", repeat=length):
            string = "".join(characters)
            assert join_individual_and_group(string) == expression.sub(r"\1 \2", string), repr(string)


@pytest.mark.parametrize("ending", ["", "]"])
def test_long_run_of_brackets_does_not_freeze(ending: str) -> None:
    guessit("Movie.2020.x264-GROUP.mkv")

    start = perf_counter()
    guessit("Movie.2020.x264-" + ")[" * 5000 + ending + ".mkv")

    assert perf_counter() - start < 10
