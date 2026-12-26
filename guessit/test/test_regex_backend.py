#!/usr/bin/env python
"""Tests for the regular expression module rebulk runs on."""

import os

import pytest
from rebulk.remodule import re


@pytest.mark.skipif(os.environ.get("REBULK_REGEX_ENABLED") != "1", reason="REBULK_REGEX_ENABLED is not 1")
def test_rebulk_uses_the_regex_module() -> None:
    assert re.__name__ == "regex"
