#!/usr/bin/env python
from __future__ import annotations

import pytest

from ...rules.common.words import is_title_word


@pytest.mark.parametrize("word", ["Elite", "Élite", "Été", "Us"])
def test_title_word_accepts_accented_letters(word: str) -> None:
    assert is_title_word(word)


@pytest.mark.parametrize("word", ["", "A", "US", "us", "ÉLITE", "éLite", "Ko2", "A-B", "Ko."])
def test_title_word_requires_one_capitalized_word(word: str) -> None:
    assert not is_title_word(word)
