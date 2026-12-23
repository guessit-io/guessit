"""Shared pytest configuration for the documented examples (README.md, docs/*.md)."""

import mimetypes
import sys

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
