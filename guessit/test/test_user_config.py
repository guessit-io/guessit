#!/usr/bin/env python
"""Tests for the user configuration files, and for what must not depend on them."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from .. import api
from ..options import load_config
from ..schema_generated import GUESSIT_SCHEMA
from . import _cross_parser

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parent.parent.parent
USER_CONFIG = {
    "excludes": ["source", "year"],
    "advanced_config": {"streaming_service": {"MyOwnTV": "myowntv"}},
}


def _write_config(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(USER_CONFIG), encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    return folder


@pytest.fixture
def cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "cwd"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


@pytest.fixture
def reset_api() -> Iterator[None]:
    api.reset()
    yield
    api.reset()


def _load_script(name: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("location", [".guessit/options.json", ".config/guessit/options.json"])
def test_user_config_is_loaded_from_the_home_folder(home: Path, location: str) -> None:
    _write_config(home / location)

    assert load_config({})["excludes"] == USER_CONFIG["excludes"]
    assert "excludes" not in load_config({"no_user_config": True})


def test_user_config_is_loaded_from_the_current_directory(cwd: Path) -> None:
    _write_config(cwd / "guessit.options.json")

    assert load_config({})["excludes"] == USER_CONFIG["excludes"]
    assert "excludes" not in load_config({"no_user_config": True})


@pytest.mark.parametrize("location", ["home/.guessit/options.json", "cwd/guessit.options.json"])
def test_suite_ignores_the_user_config(home: Path, cwd: Path, tmp_path: Path, location: str) -> None:
    _write_config(tmp_path / location)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-c",
            str(ROOT / "pyproject.toml"),
            f"{ROOT / 'guessit' / 'test' / 'test_main.py'}::test_main",
        ],
        cwd=cwd,
        env={**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), *filter(None, sys.path)]), "PYTEST_ADDOPTS": ""},
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout


@pytest.mark.usefixtures("reset_api")
def test_gen_schema_ignores_the_user_config(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    generator = _load_script("gen_schema", monkeypatch)
    monkeypatch.setattr(generator, "_corpus_inputs", lambda: ["Movie.2020.1080p.BluRay.x264-GRP.mkv"])
    expected = generator.build_schema(guess for _, guess in generator.corpus_guesses())

    _write_config(home / ".guessit" / "options.json")
    api.reset()

    assert generator.build_schema(guess for _, guess in generator.corpus_guesses()) == expected


@pytest.mark.usefixtures("reset_api")
def test_schema_reads_the_user_config_only_when_given_options(home: Path) -> None:
    _write_config(home / ".guessit" / "options.json")

    assert api.schema() == GUESSIT_SCHEMA
    assert api.schema({"no_user_config": True}) == GUESSIT_SCHEMA
    assert "MyOwnTV" in api.schema({})["streaming_service"]["enum"]
    assert "MyOwnTV" in api.json_schema({})["properties"]["streaming_service"]["oneOf"][0]["enum"]


@pytest.mark.usefixtures("reset_api")
def test_cross_parser_baseline_ignores_the_user_config(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    importer = _load_script("import_cross_parser_tests", monkeypatch)
    cases = [("fake", "Movie.2020.1080p.BluRay.x264-GRP.mkv", {"title": "Movie", "source": "Blu-ray"})]
    monkeypatch.setattr(_cross_parser, "iter_cases", lambda: iter(cases))
    monkeypatch.setattr(_cross_parser, "BASELINE_PATH", tmp_path / "baseline.json")

    _write_config(home / ".guessit" / "options.json")
    importer.regenerate_baseline()

    assert json.loads((tmp_path / "baseline.json").read_text(encoding="utf-8")) == {}
