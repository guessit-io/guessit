#!/usr/bin/env python
"""Shared pytest configuration for the guessit test suite."""

from collections.abc import Iterator

import pytest
import rebulk.debug

# Run the whole corpus with rebulk's declared-key check on (Toilal/rebulk#72):
# every match named after a declared Key (guessit.rules.common.keys, wired via
# declare_keys) must hold a value of the key's value_type. This turns the ~2300
# YAML cases into a contract test for the registry's types — a formatter that
# stops producing the declared type fails fast here instead of silently.
rebulk.debug.CHECK_DECLARED_KEYS = True


@pytest.fixture(scope="session", autouse=True)
def _no_user_configuration(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Keep the configuration files of the home and current folders out of the tests."""
    home = str(tmp_path_factory.mktemp("home"))
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("HOME", home)
        monkeypatch.setenv("USERPROFILE", home)
        monkeypatch.chdir(tmp_path_factory.mktemp("cwd"))
        yield
