"""Tests for what the caller gets wrong outside the options: files, installation, names, and nothing to guess."""

from __future__ import annotations

import json
import sys
import warnings
from importlib.metadata import requires
from typing import TYPE_CHECKING, Any

import pytest
from rebulk import Rebulk

import guessit as package

from ..__main__ import main
from ..api import GuessItApi, GuessitException, guessit
from ..options import ConfigurationException, load_config

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.capture import CaptureFixture

NAME = "Movie.2020.mkv"
BROKEN_NAME = "Broken.2020.mkv"

MALFORMED = {
    "bad.json": b"{bad",
    "bytes.json": b'{"type": "\xff"}',
    "list.json": b'["title"]',
    "empty_list.json": b"[]",
    "false.json": b"false",
    "zero.yml": b"0",
    "empty_string.json": b'""',
    "value.json": b'{"excludes": 12}',
    "merge.json": b'{"advanced_config": {"language": ["fr"]}}',
    "pristine.json": b'{"pristine": 12}',
    "bad.yaml": b"{bad\n: [",
    "bytes.yml": b"type: \xff",
    "tag.yml": b"type: !!bool maybe",
    "text.yml": b"title",
}


@pytest.fixture
def no_yaml(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "yaml", None)


@pytest.fixture
def broken_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the rules fail on one name."""
    matches = Rebulk.matches

    def failing(self: Rebulk, string: str, context: Any = None) -> Any:
        if string == BROKEN_NAME:
            raise RuntimeError("broken rule")
        return matches(self, string, context)

    monkeypatch.setattr(Rebulk, "matches", failing)


def _exit(capsys: CaptureFixture[str], *args: str) -> tuple[int | str | None, str, str]:
    with pytest.raises(SystemExit) as excinfo:
        main(list(args))
    out, err = capsys.readouterr()
    return excinfo.value.code, out, err


def _refused(capsys: CaptureFixture[str], *args: str) -> str:
    """Run a command line refused on a single line of stderr, and return that line."""
    code, out, err = _exit(capsys, *args)
    assert (code, out) == (2, "")
    assert len(err.splitlines()) == 1
    return err


@pytest.fixture(params=["missing.json", "missing.yml", "missing", "folder.json", *MALFORMED])
def bad_config(request: pytest.FixtureRequest, tmp_path: Path) -> str:
    (tmp_path / "folder.json").mkdir()
    for name, content in MALFORMED.items():
        (tmp_path / name).write_bytes(content)
    return str(tmp_path / request.param)


def test_bad_configuration_file_raises(bad_config: str) -> None:
    with pytest.raises(ConfigurationException) as excinfo:
        guessit(NAME, {"config": [bad_config]})
    assert bad_config in str(excinfo.value)


def test_main_refuses_a_bad_configuration_file(capsys: CaptureFixture[str], bad_config: str) -> None:
    assert bad_config in _refused(capsys, "-c", bad_config, NAME)


def test_missing_configuration_file_says_so(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationException, match="cannot be read: No such file"):
        load_config({"config": [str(tmp_path / "missing.json")]})
    with pytest.raises(ConfigurationException, match="neither an existing file nor valid JSON"):
        load_config({"config": [str(tmp_path / "missing")]})


@pytest.mark.parametrize(("name", "content"), [("empty.yml", ""), ("null.json", "null"), ("empty.json", "{}")])
def test_empty_configuration_file_changes_nothing(tmp_path: Path, name: str, content: str) -> None:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    assert load_config({"config": [str(path)]}) == load_config({})


def test_bad_user_configuration_file_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "guessit.options.json").write_text("{bad", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigurationException, match=r"guessit\.options\.json"):
        GuessItApi().guessit(NAME)


@pytest.mark.usefixtures("no_yaml")
def test_configuration_file_needs_pyyaml(tmp_path: Path) -> None:
    path = tmp_path / "custom.yml"
    path.write_text("type: movie", encoding="utf-8")
    with pytest.raises(ConfigurationException, match=r"custom\.yml.*guessit\[yaml\]"):
        load_config({"config": [str(path)]})


@pytest.mark.usefixtures("no_yaml")
def test_user_configuration_file_ignored_without_pyyaml_warns(
    capsys: CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "guessit.options.yml").write_text("excludes: year", encoding="utf-8")
    (tmp_path / "guessit.options.json").write_text('{"excludes": "container"}', encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    with pytest.warns(UserWarning, match=r"guessit\.options\.yml.*guessit\[yaml\]"):
        assert load_config({})["excludes"] == ["container"]

    main(["-j", NAME])
    out, err = capsys.readouterr()
    assert json.loads(out)["year"] == 2020
    assert len(err.splitlines()) == 1
    assert ": warning: " in err
    assert "guessit.options.yml" in err

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        load_config({"no_user_config": True})
        with pytest.raises(UserWarning, match=r"guessit\.options\.yml"):
            GuessItApi().guessit(NAME)
        assert "guessit.options.yml" in _refused(capsys, NAME)


@pytest.mark.usefixtures("no_yaml")
@pytest.mark.parametrize("args", [[NAME], ["-p"], ["--schema"], ["-j", NAME], ["-P", "title", NAME]])
def test_main_yaml_needs_pyyaml(capsys: CaptureFixture[str], args: list[str]) -> None:
    assert "guessit[yaml]" in _refused(capsys, "-y", *args)


@pytest.fixture
def yaml_config(tmp_path: Path) -> str:
    path = tmp_path / "yaml.json"
    path.write_text('{"yaml": true}', encoding="utf-8")
    return str(path)


@pytest.mark.usefixtures("no_yaml")
@pytest.mark.parametrize(
    "args",
    [
        ["-j", NAME],
        ["-P", "title", NAME],
        ["--version"],
        ["-j", "-p"],
        ["-j", "-V"],
        ["-j", "--schema"],
        ["-j", "--json-schema"],
    ],
)
def test_main_yaml_of_a_configuration_file_is_not_needed_for_another_output(
    capsys: CaptureFixture[str], yaml_config: str, args: list[str]
) -> None:
    main(["-c", yaml_config, *args])
    assert capsys.readouterr().out


@pytest.mark.usefixtures("no_yaml")
@pytest.mark.parametrize("args", [[NAME], ["-p"], ["-V"], ["--schema"], ["--json-schema"]])
def test_main_yaml_of_a_configuration_file_needs_pyyaml(
    capsys: CaptureFixture[str], yaml_config: str, args: list[str]
) -> None:
    assert "guessit[yaml]" in _refused(capsys, "-c", yaml_config, *args)


@pytest.mark.usefixtures("no_yaml")
@pytest.mark.parametrize("args", [[NAME], ["-p"], ["-V"], ["--schema"], ["--json-schema"]])
def test_main_config_with_both_json_and_yaml_does_not_need_pyyaml(capsys: CaptureFixture[str], args: list[str]) -> None:
    main(["-c", '{"json": true, "yaml": true}', *args])
    assert json.loads(capsys.readouterr().out)


def test_yaml_extra_installs_pyyaml() -> None:
    needed = [requirement for requirement in requires("guessit") or [] if "extra == 'yaml'" in requirement]
    assert [requirement.lower().startswith("pyyaml") for requirement in needed] == [True]


@pytest.mark.parametrize("args", [[], ["-j"], ["-j", ""], ["-f", "empty.txt"]])
def test_main_nothing_to_guess(
    capsys: CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    (tmp_path / "empty.txt").write_text("\n\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHON_COLORS", "0")
    code, out, err = _exit(capsys, *args)
    assert (code, out) == (2, "")
    assert err.startswith("usage: ")
    assert "nothing to guess" in err.splitlines()[-1]
    assert "Disable user configuration" not in err


@pytest.mark.parametrize("flag", ["-p", "-V", "--schema", "--json-schema", "--version"])
def test_main_information_flag_needs_no_name(capsys: CaptureFixture[str], flag: str) -> None:
    main([flag])
    out, err = capsys.readouterr()
    assert out
    assert err == ""


@pytest.mark.parametrize("args", [[], [NAME], ["-p"]])
@pytest.mark.parametrize("content", [None, b"Movie.\xff.mkv"])
def test_main_refuses_a_bad_input_file(
    capsys: CaptureFixture[str], tmp_path: Path, content: bytes | None, args: list[str]
) -> None:
    path = tmp_path / "names.txt"
    if content is not None:
        path.write_bytes(content)
    assert f'Input file "{path}" cannot be read' in _refused(capsys, "-f", str(path), *args)


def test_main_refuses_an_input_file_that_is_not_a_string(capsys: CaptureFixture[str]) -> None:
    assert "input_file takes a string" in _refused(capsys, "-c", '{"input_file": ["names.txt"]}', NAME)


@pytest.mark.usefixtures("broken_name")
def test_main_guesses_the_other_names_of_a_batch(capsys: CaptureFixture[str]) -> None:
    code, out, err = _exit(capsys, "-j", "-T", "The 100", NAME, BROKEN_NAME, "Other.2021.mkv")
    assert code == 1
    assert [json.loads(line)["title"] for line in out.splitlines()] == ["Movie", "Other"]
    assert f"string={BROKEN_NAME}\n" in err
    assert "options={'expected_title': ['The 100'], 'json': True}\n" in err
    assert "RuntimeError: broken rule" in err
    assert "advanced_config" not in err


@pytest.mark.usefixtures("broken_name")
@pytest.mark.parametrize("options", [None, "-T Show", {"expected_title": ["Show"]}])
def test_internal_error_reports_the_options_of_the_caller(options: Any) -> None:
    with pytest.raises(package.GuessitException) as excinfo:
        guessit(BROKEN_NAME, options)
    assert excinfo.value.options == options
    message = str(excinfo.value)
    assert f"options={options}\n" in message
    assert "advanced_config" not in message
    assert "RuntimeError: broken rule" in message


def test_name_in_bytes_that_is_not_ascii_raises_value_error() -> None:
    with pytest.raises(ValueError, match="ascii"):
        guessit("Amélie.2001.mkv".encode())


def test_options_in_bytes_that_are_not_ascii_raise() -> None:
    with pytest.raises(ConfigurationException, match="ASCII"):
        guessit(NAME, {"expected_title": ["Amélie".encode()]})


def test_exceptions_are_exported() -> None:
    assert package.GuessitException is GuessitException


@pytest.mark.parametrize(
    ("prop", "synonyms", "wrong"),
    [
        ("language", {"xx": ["zorglub"]}, "'xx'"),
        ("language", {"FRA": ["zorglub"]}, "'FRA'"),
        ("language", {"xx": []}, "'xx'"),
        ("language", {"por_XX": ["zorglub"]}, "'XX'"),
        ("language", {"fra_CA_QC": ["zorglub"]}, "'CA_QC'"),
        ("language", {"por_": ["zorglub"]}, "''"),
        ("language", {12: ["zorglub"]}, "12"),
        ("language", {"ita": {"zorglub": 1}}, "'ita'"),
        ("language", {"ita": 12}, "12"),
        ("language", {"ita": ["zorglub", 12]}, "12"),
        ("country", {"us": ["zorglub"]}, "'us'"),
        ("country", {"XX": ["zorglub"]}, "'XX'"),
        ("country", {False: ["zorglub"]}, "False"),
        ("country", {"US": [None, "zorglub"]}, "None"),
    ],
)
def test_wrong_synonyms_are_refused_whatever_the_name(prop: str, synonyms: dict[Any, Any], wrong: str) -> None:
    options = {"advanced_config": {prop: {"synonyms": synonyms}}}

    for name in ("Movie.2020.1080p.mkv", "Movie.2020.Zorglub.1080p.mkv"):
        with pytest.raises(ConfigurationException, match=f"{prop} synonyms.*{wrong}"):
            guessit(name, options)


@pytest.mark.parametrize("code", ["fra", "ita"])
def test_a_string_is_one_language_synonym(code: str) -> None:
    options = {"advanced_config": {"language": {"synonyms": {code: "zorglub"}}}}

    guess = guessit("Movie.Z.2020.Zorglub.1080p.mkv", options)

    assert guess["title"] == "Movie Z"
    assert guess["language"].alpha3 == code


@pytest.mark.parametrize("code", ["GB", "US"])
def test_a_string_is_one_country_synonym(code: str) -> None:
    options = {"advanced_config": {"country": {"synonyms": {code: "zorglub"}}}}

    guess = guessit("Show.Z.Zorglub.S01E02.mkv", options)

    assert guess["title"] == "Show Z"
    assert guess["country"].alpha2 == code


def test_null_synonyms_are_none() -> None:
    options = {"advanced_config": {"language": {"synonyms": {"ita": None}}}}

    assert guessit("Movie.2020.Italian.mkv", options)["language"].alpha3 == "ita"


UNUSABLE = {"groups": {"starting": 12}}


@pytest.mark.parametrize("method", ["guessit", "configure", "properties", "schema"])
@pytest.mark.parametrize(
    "advanced_config", [UNUSABLE, {"edition": {"edition": {"Foo": {"regex": "(foo"}}}}], ids=["type", "regex"]
)
def test_value_the_rules_cannot_be_built_from(method: str, advanced_config: dict[str, Any]) -> None:
    api = GuessItApi()
    options = {"advanced_config": advanced_config}
    args = (NAME, options) if method == "guessit" else (options,)

    with pytest.raises(ConfigurationException, match="advanced_config") as raised:
        getattr(api, method)(*args)

    assert raised.value.__cause__ is not None
    assert api.guessit(NAME)["title"] == "Movie"


def test_value_the_rules_cannot_be_built_from_in_a_file(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"advanced_config": UNUSABLE}), encoding="utf-8")

    with pytest.raises(SystemExit) as raised:
        main(["-c", str(config), NAME])

    out, err = capsys.readouterr()
    assert raised.value.code == 2
    assert out == ""
    assert ": error: Option advanced_config has a value the rules cannot be built from: " in err
    assert len(err.splitlines()) == 1


@pytest.mark.parametrize("options", [None, {}, {"no_default_config": True}, {"type": "movie"}])
def test_rules_that_cannot_be_built_from_the_default_configuration(options: Any) -> None:
    def failing(advanced_config: dict[str, Any]) -> Rebulk:
        advanced_config.clear()
        raise RuntimeError("broken builder")

    with pytest.raises(RuntimeError, match="broken builder"):
        GuessItApi().configure(options, rules_builder=failing)
