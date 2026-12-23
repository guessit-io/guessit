#!/usr/bin/env python
"""
Expected property factory
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rebulk import Rebulk
from rebulk.remodule import re
from rebulk.utils import find_all

from ...options import ConfigurationException
from . import dash, seps

if TYPE_CHECKING:
    from collections.abc import Callable


def build_expected_function(context_key: str) -> Callable[[str, dict[str, Any]], list[Any]]:
    """
    Creates a expected property function
    :param context_key:
    :type context_key:
    :param cleanup:
    :type cleanup:
    :return:
    :rtype:
    """

    def expected(input_string: str, context: dict[str, Any]) -> list[Any]:
        """
        Expected property functional pattern.
        :param input_string:
        :type input_string:
        :param context:
        :type context:
        :return:
        :rtype:
        """
        ret: list[Any] = []
        for search in context.get(context_key) or ():
            if search.startswith("re:"):
                pattern = search[3:].replace(" ", "-")
                try:
                    rules = Rebulk().regex(pattern, abbreviations=[dash], flags=re.IGNORECASE)
                except (re.error, OverflowError) as err:
                    raise ConfigurationException(
                        f'Invalid regular expression in {context_key} option: "{search}" ({err})'
                    ) from err
                for match in rules.matches(input_string, context):
                    ret.append(match.span)
            else:
                for sep in seps:
                    input_string = input_string.replace(sep, " ")
                    search = search.replace(sep, " ")
                for start in find_all(input_string, search, ignore_case=True):
                    end = start + len(search)
                    value = input_string[start:end]
                    ret.append({"start": start, "end": end, "value": value})
        return ret

    return expected
