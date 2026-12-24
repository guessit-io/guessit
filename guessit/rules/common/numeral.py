#!/usr/bin/env python
"""
parse numeral from various formats
"""

from __future__ import annotations

from typing import Any

from rebulk.remodule import re

from ...options import ConfigurationException
from ...reutils import build_or_pattern, word_forms
from . import seps_no_fs

digital_numeral = r"\d{1,4}"

roman_numeral = r"(?=[MCDLXVI]+)M{0,4}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})"

_roman_numeral_map = (
    ("M", 1000),
    ("CM", 900),
    ("D", 500),
    ("CD", 400),
    ("C", 100),
    ("XC", 90),
    ("L", 50),
    ("XL", 40),
    ("X", 10),
    ("IX", 9),
    ("V", 5),
    ("IV", 4),
    ("I", 1),
)

_roman_numeral_re = re.compile("^" + roman_numeral + "$")

_clean_re = re.compile(r"[^\d]*(\d+)[^\d]*")

_CJK_TEN = 10

# The dash is not written as such, or it would be read as an abbreviation of the patterns.
_ANY_SEPS = "[" + re.escape(seps_no_fs).replace(r"\-", r"\x2d") + "]+"
_SEPS_RE = re.compile(_ANY_SEPS)


def _parse_roman(value: str) -> int:
    """
    convert Roman numeral to integer

    :param value: Value to parse
    :type value: string
    :return:
    :rtype:
    """
    if not _roman_numeral_re.search(value):
        raise ValueError(f"Invalid Roman numeral: {value}")

    result = 0
    index = 0
    for num, integer in _roman_numeral_map:
        while value[index : index + len(num)] == num:
            result += integer
            index += len(num)
    return result


def _numbers_by_word(name: str, config: dict[Any, Any]) -> dict[str, int]:
    """Map each word of a configuration mapping, from a number to its words, to that number."""
    numbers: dict[str, int] = {}
    for number, words in config.items():
        if not re.fullmatch(r"\d+", str(number)):
            raise ConfigurationException(f"Configuration of numerals has an invalid number in {name}: {number!r}.")
        for word in words if isinstance(words, list) else [words]:
            if word:
                for form in word_forms(_normalize(word)):
                    numbers.setdefault(form, int(number))
    return numbers


def _normalize(word: str) -> str:
    """Give a number of several words the same spelling whatever its separators and its case."""
    normalized: str = _SEPS_RE.sub(" ", word.strip(seps_no_fs)).lower()
    return normalized


def _word_pattern(word: str) -> str:
    """The pattern of a normalized whole word, whose separators may be any others."""
    pattern: str = _ANY_SEPS.join(re.escape(part) for part in word.split())
    return pattern + r"(?![^\W\d_])"


class Numerals:
    """
    The numbers written in digits, in Roman numerals or in words, with the words of a configuration.
    """

    def __init__(self, config: dict[str, Any]) -> None:
        numbers = _numbers_by_word("words", config["words"])
        patterns = {_word_pattern(word): numbers[word] for word in sorted(numbers, key=len, reverse=True)}
        self.pattern = build_or_pattern([digital_numeral, *patterns, roman_numeral])
        self._words = [(re.compile(pattern, re.IGNORECASE), number) for pattern, number in patterns.items()]

    def parse(self, value: str) -> int:
        """
        Parse a numeric value into integer.

        :param value: Value to parse. Can be an integer, roman numeral or word.
        :type value: string
        :return: Numeric value
        :rtype: int
        """
        digits = _clean_re.match(value)
        if digits:
            return int(digits.group(1))
        # As the case is ignored, a Turkish "İ" or dotless "i" can match the "i" of the pattern.
        dotted = value.replace("İ", "I").replace("\u0131", "i")
        for word, number in self._words:
            if word.fullmatch(value) or word.fullmatch(dotted):
                return number
        return _parse_roman(dotted.strip().upper())


class CjkNumerals:
    """
    The numbers up to 99 written in ASCII digits or in Han numerals (二 -> 2, 十一 -> 11, 二十三 -> 23), with the
    glyphs of a configuration.
    """

    def __init__(self, config: dict[str, Any]) -> None:
        numbers = _numbers_by_word("cjk", config["cjk"])
        for number in numbers.values():
            if number > _CJK_TEN:
                raise ConfigurationException(
                    f"Configuration of numerals has an invalid number in cjk: {number!r}. Expected 0 to {_CJK_TEN}."
                )
        self._digits = {glyph: number for glyph, number in numbers.items() if number < _CJK_TEN}
        ten = build_or_pattern([glyph for glyph, number in numbers.items() if number == _CJK_TEN], escape=True)
        any_digit = build_or_pattern(self._digits, escape=True)
        ones = build_or_pattern([glyph for glyph, number in self._digits.items() if number], escape=True)
        self.pattern = rf"(?:\d{{1,4}}|{ones}?{ten}{ones}?|{any_digit})"
        self._tens_re = re.compile(rf"(?P<tens>{ones}?){ten}(?P<ones>{ones}?)", re.IGNORECASE)

    def parse(self, value: str) -> int:
        """Parse a season/episode number written as ASCII digits or CJK numerals."""
        if value.isdigit():
            return int(value)
        tens = self._tens_re.fullmatch(value)
        if tens:
            before, after = tens.group("tens").lower(), tens.group("ones").lower()
            return self._digits.get(before, 1) * _CJK_TEN + self._digits.get(after, 0)
        return self._digits[value.lower()]
