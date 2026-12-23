"""Configuration values name functions of a fixed registry; they are never evaluated nor imported."""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Any

import pytest
from rebulk import Rebulk

from ..api import GuessItApi
from ..config import legacy_expressions, load_config_patterns
from ..options import ConfigurationException
from ..rules.common import conflict_solvers, validators

if TYPE_CHECKING:
    from pathlib import Path


def _edition_config(option: str, value: Any) -> dict[str, Any]:
    return {"advanced_config": {"edition": {"edition": {"Probe": {"string": "probe", option: value}}}}}


def _guess(options: dict[str, Any]) -> dict[str, Any]:
    return GuessItApi().guessit("Movie.2020.probe.mkv", {"no_user_config": True, **options})


def test_cwd_config_with_expression_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = tmp_path / "evaluated"
    config = _edition_config("validator", f"eval:open({str(marker)!r}, 'w')")
    (tmp_path / "guessit.options.json").write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))

    with pytest.raises(ConfigurationException, match="eval:open"):
        GuessItApi().guessit("Movie.2020.probe.mkv")

    assert not marker.exists()


@pytest.mark.parametrize("prefix", ["eval:", "lambda match: ", "lambda: "])
@pytest.mark.parametrize("option", ["validator", "formatter", "conflict_solver"])
def test_expression_is_refused_and_not_evaluated(tmp_path: Path, option: str, prefix: str) -> None:
    marker = tmp_path / "evaluated"
    expression = f"{prefix}open({str(marker)!r}, 'w')"

    with pytest.raises(ConfigurationException) as error:
        _guess(_edition_config(option, expression))

    assert repr(expression) in str(error.value)
    assert not marker.exists()


@pytest.mark.parametrize(
    "value",
    [
        "import:config_probe_module:probe",
        "import:config_probe_module",
        "import:os:system",
        "import:guessit.rules.common.validators:chars_surround",
        "import:partial",
        "import:no_such_validator",
        "no_such_validator",
    ],
)
def test_unregistered_import_is_refused_and_not_imported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    (tmp_path / "config_probe_module.py").write_text("def probe(*args):\n    return True\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))

    with pytest.raises(ConfigurationException) as error:
        _guess(_edition_config("validator", value))

    assert repr(value) in str(error.value)
    assert "config_probe_module" not in sys.modules


def test_unregistered_callable_is_refused_and_not_imported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "config_probe_module.py").write_text("def probe(rebulk, **kwargs):\n    pass\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    config = {"advanced_config": {"edition": {"edition": {"_probe": {"callable": "import:config_probe_module:probe"}}}}}

    with pytest.raises(ConfigurationException, match="config_probe_module"):
        _guess(config)

    assert "config_probe_module" not in sys.modules


@pytest.mark.parametrize(
    "value",
    ["seps_surround", "import:seps_surround", "import:guessit.rules.common.validators:seps_surround"],
)
def test_registered_validator_is_used(value: str) -> None:
    kept = _guess(_edition_config("validator", value))
    assert kept["edition"] == "Probe"

    glued = GuessItApi().guessit(
        "Movie.2020.xprobex.mkv", {"no_user_config": True, **_edition_config("validator", value)}
    )
    assert "edition" not in glued


def test_registered_names_resolve_to_their_functions() -> None:
    captured: dict[str, Any] = {}

    class Recorder(Rebulk):
        def string(self, *pattern: str, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return self

    load_config_patterns(
        Recorder(),
        {
            "Probe": {
                "string": "probe",
                "validator": {"__parent__": "import:seps_after", "probe": "between_1_and_99"},
                "conflict_solver": "other_if_audio_codec",
                "formatter": "import:cleanup",
            }
        },
    )

    assert captured["validator"] == {"__parent__": validators.seps_after, "probe": validators.between_1_and_99}
    assert captured["conflict_solver"] is conflict_solvers.other_if_audio_codec
    assert callable(captured["formatter"])


def test_registered_callable_is_called() -> None:
    config = {
        "advanced_config": {
            "other": {
                "other": {
                    "_complete_words": {
                        "callable": "complete_words",
                        "complete_marker_words": ["Whole"],
                        "season_words": ["seasons?"],
                        "complete_article_words": ["The"],
                        "complete_prefix_words": [],
                        "season_number_separators": ["&"],
                    }
                }
            }
        }
    }

    guess = GuessItApi().guessit("Show.Whole.Season.2.720p", {"no_user_config": True, **config})

    assert guess["other"] == "Complete"


class _Probe:
    def __init__(self, name: str = "", value: Any = None, tags: tuple[str, ...] = ()) -> None:
        self.name = name
        self.value = value
        self.tags = list(tags)


_SAMPLES = [
    _Probe(),
    _Probe("audio_codec", "DTS"),
    _Probe("audio_channels", "5.1"),
    _Probe("audio_channels", "5.1", ("weak-audio_channels",)),
    _Probe("video_codec", "H.264"),
    _Probe("episode", 1),
    _Probe("episode", 1, ("weak-episode",)),
    _Probe("episode_details", "Special"),
    _Probe("episode_details", "Pilot"),
]


def test_source_solver_removes_other_and_release_group_only() -> None:
    match = _Probe("source", "HDTV")

    for name, removed in (("other", True), ("release_group", True), ("source", False), ("title", False)):
        conflicting = _Probe(name)
        result = conflict_solvers.other_if_other_or_release_group(match, conflicting)  # type: ignore[arg-type]
        assert result is conflicting if removed else result == "__default__"


_LEGACY = [(kind, expression) for kind, expressions in legacy_expressions().items() for expression in expressions]


@pytest.mark.parametrize(("kind", "expression"), _LEGACY)
def test_legacy_expression_behaves_as_before(kind: str, expression: str) -> None:
    """The strings shipped in 4.5.5 keep working; the reference is each expression, evaluated here by the test."""
    reference = eval(expression)
    replacement = legacy_expressions()[kind][expression]
    match = _Probe("probe")

    if expression.startswith("lambda match:"):
        for value in (-1, 0, 1, 50, 99, 100, 101):
            assert replacement(_Probe("cd", value)) == reference(_Probe("cd", value))
        return

    for sample in _SAMPLES:
        assert replacement(match, sample) is reference(match, sample)


def test_legacy_expression_loads_from_user_configuration() -> None:
    expression = "lambda match, other: other if other.name == 'audio_codec' else '__default__'"
    assert expression in legacy_expressions()["conflict_solver"]

    guess = _guess(_edition_config("conflict_solver", expression))

    assert guess["edition"] == "Probe"


def test_default_configuration_holds_no_expression() -> None:
    from importlib.resources import files

    text = files("guessit.config").joinpath("options.json").read_text(encoding="utf-8")

    assert "lambda" not in text
    assert "eval:" not in text


def test_config_module_does_not_evaluate_nor_import() -> None:
    import ast
    from importlib.resources import files

    tree = ast.parse(files("guessit.config").joinpath("__init__.py").read_text(encoding="utf-8"))
    called = {
        node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
    }

    assert not called & {"eval", "exec", "compile", "import_module", "__import__"}


_REFUSED = _edition_config("validator", "eval:1")
_PLAIN = {"no_user_config": True}


def test_refused_configuration_is_refused_at_each_call() -> None:
    api = GuessItApi()
    assert "edition" not in api.guessit("Movie.2020.probe.mkv", _PLAIN)

    for _ in range(3):
        with pytest.raises(ConfigurationException):
            api.guessit("Movie.2020.probe.mkv", {**_PLAIN, **_REFUSED})


def test_refused_configuration_is_refused_again_on_a_new_api() -> None:
    api = GuessItApi()

    for _ in range(2):
        with pytest.raises(ConfigurationException):
            api.guessit("Movie.2020.probe.mkv", {**_PLAIN, **_REFUSED})


def test_refused_configuration_leaves_the_previous_one_usable() -> None:
    api = GuessItApi()
    accepted = {**_PLAIN, **_edition_config("validator", "seps_surround")}
    assert api.guessit("Movie.2020.probe.mkv", accepted)["edition"] == "Probe"

    with pytest.raises(ConfigurationException):
        api.guessit("Movie.2020.probe.mkv", {**_PLAIN, **_REFUSED})

    assert api.guessit("Movie.2020.probe.mkv", accepted)["edition"] == "Probe"
    assert "edition" not in api.guessit("Movie.2020.probe.mkv", _PLAIN)


def test_refused_configuration_file_is_refused_at_each_call(tmp_path: Path) -> None:
    config_file = tmp_path / "refused.json"
    config_file.write_text(json.dumps(_REFUSED), encoding="utf-8")
    api = GuessItApi()
    api.guessit("Movie.2020.probe.mkv", _PLAIN)

    for _ in range(2):
        with pytest.raises(ConfigurationException):
            api.guessit("Movie.2020.probe.mkv", {**_PLAIN, "config": [str(config_file)]})


def test_rules_are_built_once_for_one_advanced_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    from .. import api as api_module
    from ..rules import rebulk_builder as real_builder

    builds: list[Any] = []

    def counting_builder(advanced_config: Any) -> Any:
        builds.append(advanced_config)
        return real_builder(advanced_config)

    monkeypatch.setattr(api_module, "rebulk_builder", counting_builder)
    api = GuessItApi()

    api.guessit("Movie.2020.probe.mkv", _PLAIN)
    api.guessit("Movie.2020.probe.mkv", _PLAIN)
    api.guessit("Movie.2020.probe.mkv", {**_PLAIN, "type": "movie"})

    assert len(builds) == 1


@pytest.mark.parametrize(("kind", "expression"), _LEGACY)
def test_legacy_expression_is_refused_under_another_kind(kind: str, expression: str) -> None:
    other_kind = "conflict_solver" if kind == "validator" else "validator"

    with pytest.raises(ConfigurationException, match=f"unknown {other_kind}"):
        _guess(_edition_config(other_kind, expression))


def test_legacy_expression_is_refused_as_a_callable() -> None:
    config = {"advanced_config": {"edition": {"edition": {"_probe": {"callable": _LEGACY[0][1]}}}}}

    with pytest.raises(ConfigurationException, match="unknown callable"):
        _guess(config)
