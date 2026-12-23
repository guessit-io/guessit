"""Shared pytest configuration for the whole suite, the documented examples (README.md, docs/*.md) included."""

import mimetypes
import sys
from collections.abc import Iterator

import pytest

# The examples show the repr of an OrderedDict subclass as Python 3.12+ writes it.
collect_ignore_glob = ["*.md"] if sys.version_info < (3, 12) else []

# At import only: run later, it would drop the types guessit has registered by then.
mimetypes.init()


@pytest.fixture(autouse=True)
def _documented_mimetypes(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the examples the MIME types they show, whatever the database of the machine."""
    if isinstance(request.node, pytest.DoctestItem):
        monkeypatch.setitem(mimetypes.types_map, ".avi", "video/x-msvideo")
        monkeypatch.setitem(mimetypes.types_map, ".mkv", "video/matroska")


@pytest.fixture(scope="session", autouse=True)
def _no_user_configuration(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Keep the configuration files of the home and current folders out of the tests."""
    home = str(tmp_path_factory.mktemp("home"))
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("HOME", home)
        monkeypatch.setenv("USERPROFILE", home)
        monkeypatch.chdir(tmp_path_factory.mktemp("cwd"))
        yield
