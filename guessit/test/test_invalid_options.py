from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from rebulk import CustomRule, Rebulk
from rebulk.utils import find_all

from .. import api as api_module
from ..__main__ import main
from ..api import GuessItApi, guessit, json_schema, properties, schema
from ..options import ConfigurationException, argument_parser, load_config, merge_options
from ..rules import rebulk_builder
from ..rules.common import expected
from ..rules.common.pattern import is_disabled

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from _pytest.capture import CaptureFixture
    from pytest_mock import MockerFixture
    from rebulk.match import Matches

NAME = "Show.S01E02.Pilot.FRENCH.1080p.WEB-DL.x264-GRP.mkv"

LIST_VALUES = {
    "allowed_countries": "fr",
    "allowed_languages": "tr",
    "excludes": "season",
    "expected_group": "The Group",
    "expected_title": "The 100",
    "includes": "title",
}


@pytest.fixture(scope="module")
def shared_api() -> GuessItApi:
    return GuessItApi()


def _custom_builder(config: dict[str, Any]) -> Rebulk:
    mood = Rebulk(disabled=lambda context: is_disabled(context, "mood"))
    mood.string("Pilot", name="mood", value="Hopeful")
    return rebulk_builder(config).rebulk(mood)


@pytest.fixture(scope="module")
def conditional_api() -> GuessItApi:
    """An api whose rules builder adds properties that some options disable."""

    class FromRule(CustomRule):
        properties = {"from_rule": [None]}  # noqa: RUF012

        def when(self, matches: Matches, context: dict[str, Any] | None) -> None:
            return None

        def then(self, matches: Matches, when_response: Any, context: dict[str, Any] | None) -> None:
            return None

    def builder(config: dict[str, Any]) -> Rebulk:
        not_movie = Rebulk(disabled=lambda context: (context or {}).get("type") == "movie")
        not_movie.string("Pilot", name="not_movie").rules(FromRule)
        not_movie.rebulk(Rebulk().string("Pilot", name="nested"))
        episode_only = Rebulk(disabled=lambda context: (context or {}).get("type") != "episode")
        episode_only.string("Pilot", name="episode_only")
        advanced_only = Rebulk(disabled=lambda context: not (context or {}).get("advanced"))
        advanced_only.string("Pilot", name="advanced_only")
        return rebulk_builder(config).rebulk(not_movie, episode_only, advanced_only)

    custom_api = GuessItApi()
    custom_api.configure(rules_builder=builder)
    return custom_api


@pytest.mark.parametrize("call", [guessit, lambda _, options: properties(options), lambda _, options: schema(options)])
@pytest.mark.parametrize(
    ("options", "message"),
    [
        ("--nope", "--nope"),
        (["--nope"], "--nope"),
        ("--help", "--help"),
        ("-h", "-h"),
        ("--type", "--type"),
        ("--type tv", "'tv'.*movie.*episode"),
        ("-T 'The 100", "The 100.*quotation"),
        (12, "not 12"),
        ([12], r"not \[12\]"),
    ],
)
def test_invalid_arguments_raise(
    capsys: CaptureFixture[str], call: Callable[[str, Any], Any], options: Any, message: str
) -> None:
    with pytest.raises(ConfigurationException, match=message):
        call(NAME, options)
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(("option", "value"), LIST_VALUES.items())
def test_single_string_is_one_value(shared_api: GuessItApi, option: str, value: str) -> None:
    guess = shared_api.guessit(NAME, {option: value})
    assert shared_api.effective_options is not None
    allowed = shared_api.effective_options[option]
    assert value in allowed
    assert not set(value) & set(allowed)
    assert guess == shared_api.guessit(NAME, {option: [value]})


def test_single_string_expected_title() -> None:
    assert guessit("The.100.S01E02.mkv", {"expected_title": "The 100"})["title"] == "The 100"


def test_single_string_config(tmp_path: Path) -> None:
    path = tmp_path / "custom.json"
    path.write_text(json.dumps({"excludes": "source", "allowed_languages": "tr"}), encoding="utf-8")

    config = load_config({"config": str(path)})
    assert config["excludes"] == ["source"]
    assert config["allowed_languages"][-2:] == ["und", "tr"]
    assert "source" not in guessit(NAME, {"config": str(path)})


def test_single_string_config_is_loaded_once(tmp_path: Path, mocker: MockerFixture) -> None:
    path = tmp_path / "custom.json"
    path.write_text(json.dumps({"excludes": "source"}), encoding="utf-8")
    custom_api = GuessItApi()
    load = mocker.spy(api_module, "load_config")
    for _ in range(3):
        custom_api.guessit(NAME, {"config": str(path)})
    assert load.call_count == 1


def test_single_string_does_not_change_the_options_of_the_caller() -> None:
    options = {"excludes": "source"}
    guessit(NAME, options)
    assert options == {"excludes": "source"}


@pytest.mark.parametrize("option", LIST_VALUES)
def test_empty_string_is_no_value(shared_api: GuessItApi, option: str) -> None:
    assert shared_api.guessit(NAME, {option: ""}) == shared_api.guessit(NAME)


@pytest.fixture
def refuse_empty_search(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail on a search for an empty string, which never ends, instead of filling the memory."""

    def checked(string: str, sub: str, **kwargs: Any) -> Any:
        assert sub, "search for an empty string"
        return find_all(string, sub, **kwargs)

    monkeypatch.setattr(expected, "find_all", checked)


@pytest.mark.usefixtures("refuse_empty_search")
@pytest.mark.parametrize("option", LIST_VALUES)
def test_empty_strings_of_a_list_are_no_value(shared_api: GuessItApi, tmp_path: Path, option: str) -> None:
    path = tmp_path / "custom.json"
    path.write_text(json.dumps({option: ["", ""]}), encoding="utf-8")

    guess = shared_api.guessit(NAME)
    assert shared_api.guessit(NAME, {option: [""]}) == guess
    assert shared_api.guessit(NAME, ["--" + option.replace("_", "-"), ""]) == guess
    assert shared_api.guessit(NAME, {"config": [str(path)]}) == guess


@pytest.mark.usefixtures("refuse_empty_search")
@pytest.mark.parametrize("flag", ["-T", "-G", "--includes", "--excludes"])
def test_main_ignores_an_empty_value(capsys: CaptureFixture[str], flag: str) -> None:
    main([flag, "", "-P", "title", NAME])
    assert capsys.readouterr().out == "Show\n"


def test_empty_config_path_is_refused() -> None:
    with pytest.raises(ConfigurationException, match="neither an existing file nor valid JSON"):
        guessit(NAME, {"config": [""]})


def test_single_string_in_advanced_config_and_pristine() -> None:
    merged = merge_options({"words": ["a"], "other": ["b"]}, {"pristine": "other", "words": "the", "other": ["of"]})
    assert merged == {"words": ["a", "the"], "other": ["of"]}


@pytest.mark.parametrize("option", [*LIST_VALUES, "config"])
def test_list_option_of_another_type_raises(shared_api: GuessItApi, option: str) -> None:
    with pytest.raises(ConfigurationException, match=f"{option} takes a list, not 12"):
        shared_api.guessit(NAME, {option: 12})


@pytest.mark.parametrize("option", [*LIST_VALUES, "config"])
@pytest.mark.parametrize("value", [["title", 1923], (1923,)])
def test_list_option_of_other_than_strings_raises(shared_api: GuessItApi, option: str, value: Any) -> None:
    with pytest.raises(ConfigurationException, match=f"{option} takes strings, not 1923"):
        shared_api.configure({option: value})


@pytest.mark.parametrize("values", [("Show",), {"Show"}, {"Show": 1}.keys(), ["Show", None]])
def test_list_option_accepts_any_collection(shared_api: GuessItApi, values: Any) -> None:
    shared_api.configure({"expected_group": values})
    assert shared_api.effective_options is not None
    assert shared_api.effective_options["expected_group"] == ["Show"]


@pytest.mark.parametrize("option", LIST_VALUES)
@pytest.mark.parametrize("loaded", [False, True])
def test_list_option_accepts_an_iterator(option: str, loaded: bool) -> None:
    custom_api = GuessItApi()
    if loaded:
        custom_api.configure()
    value = LIST_VALUES[option]
    options = {option: iter([value])}
    for _ in range(2):
        custom_api.configure(options)
        assert custom_api.effective_options is not None
        assert value in custom_api.effective_options[option]


def test_config_accepts_an_iterator(tmp_path: Path) -> None:
    path = tmp_path / "custom.json"
    path.write_text(json.dumps({"excludes": ["source"]}), encoding="utf-8")
    custom_api = GuessItApi()
    options = {"config": iter([str(path)])}
    for _ in range(2):
        assert "source" not in custom_api.guessit(NAME, options)


@pytest.mark.parametrize("value", ["fr", ["fr"], 12, False, []])
def test_mapping_option_of_another_type_raises(shared_api: GuessItApi, value: Any) -> None:
    with pytest.raises(ConfigurationException, match="advanced_config takes a mapping"):
        shared_api.guessit(NAME, {"advanced_config": value})
    with pytest.raises(ConfigurationException, match="language takes a mapping"):
        shared_api.guessit(NAME, {"advanced_config": {"language": value}})


@pytest.mark.parametrize("value", ["tv", "Movie", "", ["movie"]])
def test_unknown_type_raises(shared_api: GuessItApi, value: Any) -> None:
    with pytest.raises(ConfigurationException, match="type must be movie or episode"):
        shared_api.guessit(NAME, {"type": value})


def test_unknown_type_in_a_configuration_file_raises(tmp_path: Path) -> None:
    path = tmp_path / "custom.json"
    path.write_text(json.dumps({"type": "tv"}), encoding="utf-8")
    with pytest.raises(ConfigurationException, match="'tv'"):
        guessit(NAME, {"config": [str(path)]})


@pytest.mark.parametrize("option", ["includes", "excludes", "show_property"])
def test_unknown_property_raises(shared_api: GuessItApi, option: str) -> None:
    value = "sesaon" if option == "show_property" else ["title", "sesaon"]
    with pytest.raises(ConfigurationException, match=f"{option} names an unknown property: 'sesaon'"):
        shared_api.guessit(NAME, {option: value})


@pytest.mark.parametrize("option", ["includes", "excludes", "show_property"])
def test_every_listed_property_is_accepted(shared_api: GuessItApi, option: str) -> None:
    names = list(shared_api.properties())
    for options in [{option: name} for name in names] if option == "show_property" else [{option: names}]:
        shared_api.guessit(NAME, options)


def test_property_of_a_custom_rules_builder_is_accepted() -> None:
    custom_api = GuessItApi()
    with pytest.raises(ConfigurationException, match="'mood'"):
        custom_api.guessit(NAME, {"excludes": ["mood"]})

    custom_api.configure({"excludes": ["mood"]}, rules_builder=_custom_builder, force=True)
    assert "mood" not in custom_api.guessit(NAME, {"excludes": ["mood"]})
    assert custom_api.guessit(NAME, {"show_property": "mood"})["mood"] == "Hopeful"
    assert custom_api.guessit(NAME, {"includes": ["mood"]})["mood"] == "Hopeful"
    with pytest.raises(ConfigurationException, match="'sesaon'"):
        custom_api.guessit(NAME, {"excludes": ["mood", "sesaon"]})


@pytest.mark.parametrize("option", ["includes", "excludes", "show_property"])
@pytest.mark.parametrize(
    "name", ["not_movie", "episode_only", "advanced_only", "nested", "from_rule", "season", "year"]
)
@pytest.mark.parametrize("others", [{}, {"type": "movie"}, {"type": "episode"}, {"advanced": True}])
def test_property_of_a_disabled_rule_is_accepted(
    conditional_api: GuessItApi, option: str, name: str, others: dict[str, Any]
) -> None:
    conditional_api.configure({option: name, **others})
    with pytest.raises(ConfigurationException, match="'sesaon'"):
        conditional_api.configure({option: "sesaon", **others})


def test_property_names_are_checked_once_per_option_set(mocker: MockerFixture) -> None:
    custom_api = GuessItApi()
    custom_api.configure(rules_builder=_custom_builder)
    declared_properties = mocker.spy(api_module, "_declared_properties")

    custom_api.guessit(NAME, {"excludes": ["season"]})
    assert declared_properties.call_count == 0
    for _ in range(3):
        custom_api.guessit(NAME, {"excludes": ["mood"]})
    assert declared_properties.call_count == 1


@pytest.mark.parametrize(
    "options",
    ["--nope", {"type": "tv"}, {"excludes": ["sesaon"]}, {"advanced_config": "fr"}, {"config": ['{"type": "tv"}']}],
)
def test_refused_options_leave_the_api_usable(options: Any) -> None:
    custom_api = GuessItApi()
    expected = guessit(NAME)
    for _ in range(2):
        with pytest.raises(ConfigurationException):
            custom_api.guessit(NAME, options)
        assert custom_api.guessit(NAME) == expected


@pytest.mark.parametrize(
    ("args", "messages"),
    [
        (["--nope"], ["--nope"]),
        (["-t", "tv", NAME], ["--type", "tv", "movie", "episode"]),
        (["--includes", "sesaon", NAME], ["includes", "sesaon"]),
        (["--excludes", "sesaon", NAME], ["excludes", "sesaon"]),
        (["-P", "sesaon", NAME], ["show_property", "sesaon"]),
        (["-P", "input_string", NAME], ["show_property", "input_string"]),
        (["-p", "--includes", "sesaon"], ["includes", "sesaon"]),
        (["--schema", "--includes", "sesaon"], ["includes", "sesaon"]),
        (["-c", '{"type": "tv"}', NAME], ["type", "tv", "movie", "episode"]),
        (["--two\nlines"], ["--two lines"]),
    ],
)
def test_main_refuses_invalid_options_on_one_line(
    capsys: CaptureFixture[str], args: list[str], messages: list[str]
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(args)
    assert excinfo.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert len(err.splitlines()) == 1
    assert ": error: " in err
    for message in messages:
        assert message in err


def test_main_show_input_string(capsys: CaptureFixture[str]) -> None:
    main(["-i", "-P", "input_string", NAME])
    assert capsys.readouterr().out == f"{NAME}\n"


def test_json_schema_refuses_unknown_property() -> None:
    with pytest.raises(ConfigurationException, match="'sesaon'"):
        json_schema({"includes": ["sesaon"]})


def test_help_of_show_property_names_known_properties() -> None:
    action = next(action for action in argument_parser._actions if action.dest == "show_property")
    assert action.help is not None
    names = action.help[action.help.index("(") + 1 : action.help.index(", ...")].split(", ")
    assert set(names) <= set(properties())
