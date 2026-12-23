#!/usr/bin/env python
import json
import logging
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml
from _pytest.capture import CaptureFixture

from ..__main__ import main
from ..__version__ import __version__
from ..api import guessit, json_schema, properties, schema

__location__ = os.path.realpath(os.path.join(os.getcwd(), os.path.dirname(__file__)))

FILENAME = "Fear.and.Loathing.in.Las.Vegas.FRENCH.ENGLISH.720p.HDDVD.DTS.x264-ESiR.mkv"
FILENAME_GUESS = {
    "title": "Fear and Loathing in Las Vegas",
    "language": ["French", "English"],
    "screen_size": "720p",
    "source": "HD-DVD",
    "audio_codec": "DTS",
    "video_codec": "H.264",
    "release_group": "ESiR",
    "container": "mkv",
    "type": "movie",
}


@contextmanager
def _bare_root_logger() -> Iterator[None]:
    """``logging.basicConfig`` does nothing while the root logger holds pytest's own handlers."""
    root = logging.getLogger()
    handlers, level = root.handlers, root.level
    root.handlers = []
    try:
        yield
    finally:
        root.handlers = handlers
        root.setLevel(level)


def _text_guesses(output: str) -> dict[str, Any]:
    """Parse the default output of the command line into the guess of each file name."""
    guesses = {}
    for block in output.split("For: ")[1:]:
        filename, _, guess = block.partition("\nGuessIt found: ")
        guesses[filename] = _without_mimetype(json.loads(guess))
    return guesses


def _without_mimetype(guess: dict[str, Any]) -> dict[str, Any]:
    """Drop the property whose value depends on the MIME database of the machine."""
    return {name: value for name, value in guess.items() if name != "mimetype"}


def _json_output(capsys: CaptureFixture[str], *args: str) -> Any:
    main([*args, "--json"])
    return json.loads(capsys.readouterr().out)


def _yaml_output(capsys: CaptureFixture[str], *args: str) -> Any:
    main([*args, "--yaml"])
    return yaml.safe_load(capsys.readouterr().out)


def test_main_no_args(capsys: CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHON_COLORS", "0")
    main([])
    assert capsys.readouterr().out.startswith("usage: ")


def test_main(capsys: CaptureFixture[str]) -> None:
    main([FILENAME])
    assert _text_guesses(capsys.readouterr().out) == {FILENAME: FILENAME_GUESS}


def test_main_unicode(capsys: CaptureFixture[str]) -> None:
    filename = "[阿维达].Avida.2006.FRENCH.DVDRiP.XViD-PROD.avi"
    main([filename])
    guesses = _text_guesses(capsys.readouterr().out)
    assert list(guesses) == [filename]
    assert guesses[filename]["title"] == "Avida"


def test_main_unicode_value_is_not_escaped(capsys: CaptureFixture[str]) -> None:
    main(["阿维达.2006.avi", "--json"])
    assert '"title": "阿维达"' in capsys.readouterr().out


def test_main_verbose(capsys: CaptureFixture[str]) -> None:
    with _bare_root_logger():
        main([FILENAME, "--verbose"])
    output = capsys.readouterr().out
    assert f"Marker found. (<{FILENAME}:" in output
    assert '"title": "Fear and Loathing in Las Vegas"' in output


def test_main_yaml(capsys: CaptureFixture[str]) -> None:
    parsed = _yaml_output(capsys, FILENAME)
    assert list(parsed) == [FILENAME]
    assert _without_mimetype(parsed[FILENAME]) == {**FILENAME_GUESS, "language": ["fr", "en"]}


def test_main_yaml_long_name(capsys: CaptureFixture[str]) -> None:
    # PyYAML writes the name in the explicit "? name" form instead of "name:" when it is too long
    # to be a simple key (127 characters here, the switch happens from 123 with PyYAML 6).
    filename = (
        r"D:\Media\Series\The Great Show\Season 01"
        r"\The Great Show - S01E01 - The Long Episode Title 1080p WEB-DL H.264-NTb [ABCD1234].mkv"
    )
    assert _yaml_output(capsys, filename) == {filename: guessit(filename)}


def test_main_json(capsys: CaptureFixture[str]) -> None:
    assert _without_mimetype(_json_output(capsys, FILENAME)) == FILENAME_GUESS


def test_main_show_property(capsys: CaptureFixture[str]) -> None:
    main([FILENAME, "-P", "title"])
    assert capsys.readouterr().out == "Fear and Loathing in Las Vegas\n"


def test_main_advanced(capsys: CaptureFixture[str]) -> None:
    main([FILENAME, "-a"])
    guess = _text_guesses(capsys.readouterr().out)[FILENAME]
    assert guess["screen_size"] == {"value": "720p", "raw": "720p", "start": 46, "end": 50}


@pytest.mark.parametrize("option", ["-s", "--single-value"])
def test_main_single_value(capsys: CaptureFixture[str], option: str) -> None:
    guess = _without_mimetype(_json_output(capsys, FILENAME, option))
    assert guess == {**FILENAME_GUESS, "language": "French"}


@pytest.mark.parametrize("option", ["-l", "--enforce-list"])
def test_main_enforce_list(capsys: CaptureFixture[str], option: str) -> None:
    guess = _without_mimetype(_json_output(capsys, FILENAME, option))
    assert guess == {name: value if isinstance(value, list) else [value] for name, value in FILENAME_GUESS.items()}


@pytest.mark.parametrize("option", ["-c", "--config"])
def test_main_config(capsys: CaptureFixture[str], tmp_path: Path, option: str) -> None:
    config_file = tmp_path / "custom.json"
    config_file.write_text(json.dumps({"excludes": ["source"]}), encoding="utf-8")

    assert "source" in _json_output(capsys, FILENAME)
    assert "source" not in _json_output(capsys, FILENAME, option, str(config_file))


def test_main_no_user_config(capsys: CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "guessit.options.json").write_text(json.dumps({"excludes": ["source"]}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert "source" not in _json_output(capsys, FILENAME)
    assert "source" in _json_output(capsys, FILENAME, "--no-user-config")


def test_main_input(capsys: CaptureFixture[str]) -> None:
    main(["--input", os.path.join(__location__, "test-input-file.txt")])
    guesses = _text_guesses(capsys.readouterr().out)
    assert guesses == {FILENAME: FILENAME_GUESS, "SecondFile.avi": guesses["SecondFile.avi"]}
    assert guesses["SecondFile.avi"]["title"] == "SecondFile"


def test_main_properties(capsys: CaptureFixture[str]) -> None:
    names = list(properties())

    main(["-p"])
    assert capsys.readouterr().out.splitlines() == ["GuessIt properties:", *(f"  [+] {name}" for name in sorted(names))]
    assert _json_output(capsys, "-p") == names
    assert _yaml_output(capsys, "-p") == names


def test_main_values(capsys: CaptureFixture[str]) -> None:
    values = properties()

    main(["-V"])
    expected = ["GuessIt properties:"]
    for name in sorted(values):
        expected.append(f"  [+] {name}")
        expected.extend(f"    [!] {value}" for value in values[name])
    assert capsys.readouterr().out.splitlines() == expected
    assert _json_output(capsys, "-V") == values
    assert _yaml_output(capsys, "-V") == values


def test_main_schema(capsys: CaptureFixture[str]) -> None:
    main(["--schema"])
    assert json.loads(capsys.readouterr().out) == schema()
    assert _json_output(capsys, "--schema") == schema()
    assert _yaml_output(capsys, "--schema") == schema()


def test_main_json_schema(capsys: CaptureFixture[str]) -> None:
    main(["--json-schema"])
    assert json.loads(capsys.readouterr().out) == json_schema()
    assert _json_output(capsys, "--json-schema") == json_schema()
    assert _yaml_output(capsys, "--json-schema") == json_schema()


def test_main_json_schema_output(capsys: CaptureFixture[str]) -> None:
    data = _json_output(capsys, "--json-schema")
    assert "draft-07" in data["$schema"]
    assert "title" in data["properties"]


def test_main_help(capsys: CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0
    assert "--no-user-config" in capsys.readouterr().out


def test_main_version(capsys: CaptureFixture[str]) -> None:
    main(["--version"])
    assert f"GuessIt {__version__} " in capsys.readouterr().out


def test_json_output_input_string(capsys: CaptureFixture[str]) -> None:
    main(["--json", "--output-input-string", "test.avi"])

    outerr = capsys.readouterr()
    data = json.loads(outerr.out)

    assert "input_string" in data
    assert data["input_string"] == "test.avi"


def test_json_no_output_input_string(capsys: CaptureFixture[str]) -> None:
    main(["--json", "test.avi"])

    outerr = capsys.readouterr()
    data = json.loads(outerr.out)

    assert "input_string" not in data


def test_jsonutils_does_not_need_six(monkeypatch: pytest.MonkeyPatch) -> None:
    """The CLI imports guessit.jsonutils, so it must work without six (#991)."""
    import importlib

    monkeypatch.setitem(sys.modules, "six", None)
    monkeypatch.delitem(sys.modules, "guessit.jsonutils", raising=False)

    jsonutils = importlib.import_module("guessit.jsonutils")

    assert json.dumps({"x": 1}, cls=jsonutils.GuessitEncoder) == '{"x": 1}'
