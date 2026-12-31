#!/usr/bin/env python
import io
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
from ..yamlutils import CustomDumper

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
    main([FILENAME])
    quiet = capsys.readouterr().out
    with _bare_root_logger():
        main([FILENAME, "--verbose"])
    out, err = capsys.readouterr()
    assert out == quiet
    assert f"Marker found. (<{FILENAME}:" in err


@pytest.mark.parametrize("output", [_json_output, _yaml_output])
def test_main_verbose_leaves_the_document_alone(capsys: CaptureFixture[str], output: Any) -> None:
    quiet = output(capsys, FILENAME)
    with _bare_root_logger():
        assert output(capsys, FILENAME, "--verbose") == quiet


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


def test_main_yaml_empty_guess(capsys: CaptureFixture[str]) -> None:
    names = [FILENAME, "Other.2020.mkv"]
    assert _yaml_output(capsys, "--includes", "cd", *names) == {name: {} for name in names}


def test_main_yaml_form(capsys: CaptureFixture[str]) -> None:
    main(["-y", "--includes", "title", "--includes", "year", "Movie.2020.mkv"])
    assert capsys.readouterr().out == "? Movie.2020.mkv\n: title: Movie\n  year: 2020\n"


@pytest.mark.parametrize("separator", ["\x85", "\x85\x85", " \x85 ", "\u2028", "\u2029", " \u2028 ", "\x85\u2028"])
@pytest.mark.parametrize("options", [[], ["-a"], ["-i"]])
def test_main_yaml_keeps_unicode_line_separators(
    capsys: CaptureFixture[str], separator: str, options: list[str]
) -> None:
    name = f"Some{separator}Movie.2020.mkv"
    assert _yaml_output(capsys, name, *options) == {name: _json_output(capsys, name, *options)}


def test_main_json(capsys: CaptureFixture[str]) -> None:
    assert _without_mimetype(_json_output(capsys, FILENAME)) == FILENAME_GUESS


def test_main_show_property(capsys: CaptureFixture[str]) -> None:
    main([FILENAME, "-P", "title"])
    assert capsys.readouterr().out == "Fear and Loathing in Las Vegas\n"


def test_main_show_property_formats(capsys: CaptureFixture[str]) -> None:
    names = [FILENAME, "Movie.2020.French.mkv", "Movie.2020.mkv"]

    main(["-P", "language", *names])
    assert capsys.readouterr().out == "[<Language [fr]>, <Language [en]>]\nfr\n\n"
    main(["-j", "-P", "language", *names])
    assert capsys.readouterr().out == '["French", "English"]\n"French"\nnull\n'
    main(["-y", "-P", "language", *names])
    assert list(yaml.safe_load_all(capsys.readouterr().out)) == [["fr", "en"], "fr", None]


@pytest.mark.parametrize("configured", ["{}", '{"json": true}', '{"yaml": true}', '{"json": true, "yaml": true}'])
@pytest.mark.parametrize(
    ("args", "expected"),
    [([], "fr\n"), (["-j"], '"French"\n'), (["-y"], "--- fr\n...\n"), (["-j", "-y"], '"French"\n')],
)
def test_main_show_property_format_comes_from_the_command_line(
    capsys: CaptureFixture[str], configured: str, args: list[str], expected: str
) -> None:
    main(["-c", configured, "-P", "language", *args, "Movie.2020.French.mkv"])
    assert capsys.readouterr().out == expected


@pytest.mark.parametrize(
    ("args", "expected_format_data"),
    [
        (["Movie.2020.French.mkv"], "guess"),
        (["-p"], "properties"),
        (["-V"], "values"),
        (["--schema"], "schema"),
        (["--json-schema"], "json_schema"),
    ],
)
@pytest.mark.parametrize(
    ("configured", "cli_args", "expected_format"),
    [
        ('{"json": true}', ["-y"], "yaml"),
        ('{"yaml": true}', ["-j"], "json"),
        ('{"json": true, "yaml": true}', ["-y"], "yaml"),
        ('{"json": true, "yaml": true}', ["-j"], "json"),
        ('{"json": true}', [], "json"),
        ('{"yaml": true}', [], "yaml"),
        ('{"json": true, "yaml": true}', [], "json"),
        ("{}", ["-j", "-y"], "json"),
    ],
)
def test_main_format_precedence(
    capsys: CaptureFixture[str],
    args: list[str],
    expected_format_data: str,
    configured: str,
    cli_args: list[str],
    expected_format: str,
) -> None:
    main(["-c", configured, *cli_args, *args])
    out = capsys.readouterr().out

    if expected_format == "json":
        parsed = json.loads(out)
        assert "\n" not in out.strip()
        if expected_format_data == "guess":
            assert parsed["language"] == "French"
        elif expected_format_data == "properties":
            assert parsed == list(properties())
        elif expected_format_data == "values":
            assert parsed == properties()
        elif expected_format_data == "schema":
            assert parsed == schema()
        else:
            assert parsed == json_schema()
    else:
        with pytest.raises(json.JSONDecodeError):
            json.loads(out)
        parsed = yaml.safe_load(out)
        if expected_format_data == "guess":
            assert parsed["Movie.2020.French.mkv"]["language"] == "fr"
        elif expected_format_data == "properties":
            assert parsed == list(properties())
        elif expected_format_data == "values":
            assert parsed == properties()
        elif expected_format_data == "schema":
            assert parsed == schema()
        else:
            assert parsed == json_schema()


def test_main_advanced_yaml(capsys: CaptureFixture[str]) -> None:
    advanced = _json_output(capsys, FILENAME, "-a")
    codes = [{**language, "value": code} for language, code in zip(advanced["language"], ["fr", "en"], strict=True)]
    assert _yaml_output(capsys, FILENAME, "-a") == {FILENAME: {**advanced, "language": codes}}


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


@pytest.mark.parametrize("name", ["Movie.2020.mkv", "字幕.2020.mkv"])
def test_main_input_with_a_byte_order_mark(capsys: CaptureFixture[str], tmp_path: Path, name: str) -> None:
    path = tmp_path / "names.txt"
    path.write_text(f"{name}\nOther.2021.mkv\n", encoding="utf-8-sig")
    assert _yaml_output(capsys, "-f", str(path)) == {n: guessit(n) for n in (name, "Other.2021.mkv")}


def test_main_config_with_a_byte_order_mark(capsys: CaptureFixture[str], tmp_path: Path) -> None:
    path = tmp_path / "custom.json"
    path.write_text('{"excludes": ["source"]}', encoding="utf-8-sig")
    assert "source" not in _json_output(capsys, FILENAME, "-c", str(path))


class _Stdout:
    """Replaces stdout by one that has the encoding and the error handler of the user."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, encoding: str, errors: str) -> None:
        self.buffer = io.BytesIO()
        self.encoding = encoding
        stream = io.TextIOWrapper(self.buffer, encoding=encoding, errors=errors, newline="\n", write_through=True)
        monkeypatch.setattr(sys, "stdout", stream)

    def text(self) -> str:
        return self.buffer.getvalue().decode(self.encoding)


@pytest.mark.parametrize(
    ("name", "encoding", "errors"),
    [
        ("[字幕组] Show - 01.mkv", "ascii", "strict"),
        ("[字幕组] Show - 01.mkv", "ascii", "replace"),
        ("[字幕组] Show 😀 - 01.mkv", "cp1252", "strict"),
        ("Yen ¥ Show - 01.mkv", "shift_jis", "strict"),
        ("Undecodable \udce9 Show - 01.mkv", "utf-8", "surrogateescape"),
    ],
)
def test_main_document_parses_back_whatever_stdout_encodes(
    monkeypatch: pytest.MonkeyPatch, name: str, encoding: str, errors: str
) -> None:
    stdout = _Stdout(monkeypatch, encoding, errors)
    main(["-j", "-i", name])
    assert json.loads(stdout.text())["input_string"] == name

    stdout = _Stdout(monkeypatch, encoding, errors)
    main(["-y", "-i", name])
    assert yaml.safe_load(stdout.text()) == {name: guessit(name, "-i")}


def test_main_text_escapes_what_stdout_cannot_encode(monkeypatch: pytest.MonkeyPatch) -> None:
    names = ["[字幕组] Show - 01.mkv", "Amélie.2001.mkv"]
    stdout = _Stdout(monkeypatch, "latin-1", "strict")
    main(names)
    assert "For: [\\u5b57\\u5e55\\u7ec4] Show - 01.mkv\n" in stdout.text()
    assert "For: Amélie.2001.mkv\n" in stdout.text()

    stdout = _Stdout(monkeypatch, "latin-1", "strict")
    main(["-P", "release_group", names[0]])
    assert stdout.text() == "\\u5b57\\u5e55\\u7ec4\n"


def test_main_text_keeps_the_error_handler_of_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    stdout = _Stdout(monkeypatch, "ascii", "replace")
    main(["-P", "title", "Amélie.2001.mkv"])
    assert stdout.text() == "Am?lie\n"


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


@pytest.mark.parametrize("flags", [["-p"], ["-V"], ["--schema"], ["-p", "--schema"], ["-V", "--json-schema"]])
def test_main_yaml_several_documents(capsys: CaptureFixture[str], flags: list[str]) -> None:
    parts = {"-p": list(properties()), "-V": properties(), "--schema": schema(), "--json-schema": json_schema()}
    names = [FILENAME, "Movie.2020.mkv"]

    main(["-y", *flags, *names])
    out = capsys.readouterr().out
    assert out.startswith("---\n")
    guesses = yaml.safe_load(yaml.dump({n: dict(guessit(n)) for n in names}, Dumper=CustomDumper))
    assert list(yaml.safe_load_all(out)) == [*(parts[flag] for flag in flags), guesses]


@pytest.mark.parametrize("args", [["-p"], ["-V"], ["--schema"], ["--json-schema"], [FILENAME, "Movie.2020.mkv"]])
def test_main_yaml_single_document_has_no_marker(capsys: CaptureFixture[str], args: list[str]) -> None:
    main(["-y", *args])
    assert "---" not in capsys.readouterr().out.splitlines()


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
    version = capsys.readouterr().out
    assert f"GuessIt {__version__} " in version

    main(["--version", "-j", "-c", "missing.json", FILENAME])
    assert capsys.readouterr() == (version, "")


def test_json_output_input_string(capsys: CaptureFixture[str]) -> None:
    main(["--json", "--output-input-string", "test.avi"])

    outerr = capsys.readouterr()
    data = json.loads(outerr.out)

    assert "input_string" in data
    assert data["input_string"] == "test.avi"


def test_output_input_string_of_a_configuration_file(capsys: CaptureFixture[str], tmp_path: Path) -> None:
    config = tmp_path / "options.json"
    config.write_text(json.dumps({"output_input_string": True}), encoding="utf-8")

    main(["--json", "--config", str(config), "test.avi"])

    assert json.loads(capsys.readouterr().out)["input_string"] == "test.avi"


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
