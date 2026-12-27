#!/usr/bin/env python
"""
Words utils
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from rebulk.remodule import re

from . import seps

if TYPE_CHECKING:
    from collections.abc import Iterator


class _Word(NamedTuple):
    span: tuple[int, int]
    value: str


def iter_words(string: str) -> Iterator[_Word]:
    """
    Iterate on all words in a string
    :param string:
    :type string:
    :return:
    :rtype: iterable[str]
    """
    i = 0
    last_sep_index = -1
    inside_word = False
    for char in string:
        if ord(char) < 128 and char in seps:  # Make sure we don't exclude unicode characters.
            if inside_word:
                yield _Word(span=(last_sep_index + 1, i), value=string[last_sep_index + 1 : i])
            inside_word = False
            last_sep_index = i
        else:
            inside_word = True
        i += 1
    if inside_word:
        yield _Word(span=(last_sep_index + 1, i), value=string[last_sep_index + 1 : i])


def is_title_word(value: str) -> bool:
    """Recognize a single capitalized word such as Us or Élite, excluding codes like US."""
    return len(value) > 1 and value.isalpha() and value.istitle()


def is_uppercase_tag(value: str | None) -> bool:
    """All-caps language or country names are evidence of a tag."""
    return bool(value and value.isupper())


def is_lowercase_code(value: str | None) -> bool:
    """A lower-case code before a subtitle extension can be a language even if it is a common word."""
    return bool(value and value.islower())


def word_flags(*, ignore_case: bool) -> int:
    """Explicit flags override the builder's case-insensitive defaults for ambiguous words."""
    return int(re.IGNORECASE) if ignore_case else 0


def preferred_casing(value1: str, value2: str) -> str:
    """Pick the preferred spelling of two equivalent strings, favoring title case over all caps."""
    if value1 == value2:
        return value1
    if value1.istitle() and not value2.istitle():
        return value1
    if not value1.isupper() and value2.isupper():
        return value1
    if not value1.isupper() and value1[0].isupper() and not value2[0].isupper():
        return value1
    if _count_title_words(value1) > _count_title_words(value2):
        return value1
    return value2


def _count_title_words(value: str) -> int:
    return sum(word.value.istitle() for word in iter_words(value))
