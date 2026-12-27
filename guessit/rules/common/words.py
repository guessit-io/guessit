#!/usr/bin/env python
"""
Words utils
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

from ...options import ConfigurationException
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


def iter_synonyms(name: str, synonyms: dict[Any, Any]) -> Iterator[tuple[str, list[str]]]:
    """
    Iterate on the codes of a configuration of synonyms, with the words of each one
    :param name: what the codes are, for the error of a wrong value
    :type name: str
    :param synonyms: a list of words by code, a string being a single word
    :type synonyms: dict
    :return:
    :rtype: iterable[tuple[str, list[str]]]
    """
    for code, value in synonyms.items():
        if not isinstance(code, str):
            raise ConfigurationException(f"Configuration of {name} synonyms has an invalid code: {code!r}")
        words = [] if value is None else [value] if isinstance(value, str) else value
        if not isinstance(words, Iterable) or isinstance(words, Mapping):
            raise ConfigurationException(f"Configuration of {name} synonyms takes a list for {code!r}, not {value!r}")
        words = list(words)
        for word in words:
            if not isinstance(word, str):
                raise ConfigurationException(
                    f"Configuration of {name} synonyms takes strings for {code!r}, not {word!r}"
                )
        yield code, words
