#!/usr/bin/env python
"""Tests for the machine-readable property schema."""

from __future__ import annotations

import functools
import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import babelfish
import fastjsonschema
import pytest
import yaml

from guessit import api
from guessit.jsonutils import GuessitEncoder
from guessit.options import load_config
from guessit.schema_builder import overlay_config_enums
from guessit.schema_generated import GUESSIT_SCHEMA
from guessit.yamlutils import CustomDumper

ROOT = Path(__file__).resolve().parent.parent.parent
OUTPUT_SCHEMA_JSON = ROOT / "guessit" / "data" / "output-schema.json"
PROPERTIES_DOC = ROOT / "docs" / "properties.md"


@functools.lru_cache(maxsize=1)
def _load_generator() -> Any:
    """Import scripts/gen_schema.py (a standalone script, not an installed module)."""
    spec = importlib.util.spec_from_file_location("gen_schema", ROOT / "scripts" / "gen_schema.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.lru_cache(maxsize=1)
def _corpus_guesses() -> list[tuple[str, dict[str, Any]]]:
    """Guess every corpus input once; reused by every test that needs them."""
    guesses: list[tuple[str, dict[str, Any]]] = _load_generator().corpus_guesses()
    return guesses


@functools.lru_cache(maxsize=1)
def _built_schema() -> Any:
    """Run the generator once; reused across the drift tests."""
    return _load_generator().build_schema(guess for _, guess in _corpus_guesses())


def _enums(schema: dict[str, Any]) -> dict[str, Any]:
    return {name: spec["enum"] for name, spec in schema.items() if "enum" in spec}


def _as_json(guess: dict[str, Any]) -> Any:
    return json.loads(json.dumps(guess, cls=GuessitEncoder))


def test_properties_advertises_every_schema_property() -> None:
    props = api.properties()
    for name in GUESSIT_SCHEMA:
        assert name in props, f"properties() missing {name}"
    assert len(props) == len(GUESSIT_SCHEMA)


def test_properties_doc_documents_every_schema_property() -> None:
    """docs/properties.md must carry an entry for every schema property."""
    doc = PROPERTIES_DOC.read_text(encoding="utf-8")
    documented = {match.replace("\\", "") for match in re.findall(r"\*\*([^*]+)\*\*", doc)}
    missing = [name for name in GUESSIT_SCHEMA if name not in documented]
    assert not missing, f"docs/properties.md missing entries for: {sorted(missing)}"


def test_value_constrained_properties_expose_a_non_empty_enum() -> None:
    assert "Blu-ray" in GUESSIT_SCHEMA["source"]["enum"]
    assert GUESSIT_SCHEMA["type"]["enum"] == ["episode", "movie"]
    assert "H.264" in GUESSIT_SCHEMA["video_codec"]["enum"]
    assert "Web" in api.properties()["source"]


def test_enums_are_code_complete() -> None:
    # These source values are declared in the rules but absent from the corpus;
    # the enum must still list them (introspection-driven completeness).
    for value in ["Workprint", "Telecine", "Telesync", "Pay-per-view", "Video on Demand"]:
        assert value in GUESSIT_SCHEMA["source"]["enum"], f"source enum missing {value}"


def test_every_emitted_property_is_in_the_schema() -> None:
    unknown: set[str] = set()
    for _string, guess in _corpus_guesses():
        unknown.update(key for key in guess if key not in GUESSIT_SCHEMA)
    assert not unknown, f"emitted properties absent from schema: {sorted(unknown)}"


def test_every_emitted_enum_value_is_allowed() -> None:
    violations: list[str] = []
    for string, guess in _corpus_guesses():
        for key, value in guess.items():
            spec = GUESSIT_SCHEMA.get(key)
            enum = spec.get("enum") if spec else None
            if not enum:
                continue
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, str | int) and not isinstance(item, bool) and item not in enum:
                    violations.append(f"{key}={item!r} ({string[:60]})")
    assert not violations, f"emitted values not in schema enum: {violations[:10]}"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Movie.1916x1036.AVI", {"screen_size": "1916x1036", "container": "avi"}),
        ("x.r01", {"container": "r01"}),
        ("x.R99", {"container": "r99"}),
        ("x.ASS", {"container": "ass"}),
    ],
)
def test_guess_with_an_open_value_validates(name: str, expected: dict[str, str]) -> None:
    guess = api.guessit(name)

    assert {key: guess[key] for key in expected} == expected
    fastjsonschema.validate(api.json_schema(), _as_json(guess))


def test_every_corpus_guess_validates() -> None:
    validate = fastjsonschema.compile(api.json_schema())
    refused: list[str] = []
    for string, guess in _corpus_guesses():
        try:
            validate(_as_json(guess))
        except fastjsonschema.JsonSchemaValueException as error:
            refused.append(f"{error.message} ({string[:60]})")
    assert not refused, f"guesses the JSON schema refuses: {refused[:10]}"


def test_json_schema_refuses_an_unknown_value() -> None:
    with pytest.raises(fastjsonschema.JsonSchemaValueException):
        fastjsonschema.validate(api.json_schema(), {"source": "Unknown"})


def test_open_and_closed_vocabularies() -> None:
    enums = _enums(GUESSIT_SCHEMA)
    assert enums["episode_details"] == ["Final", "Pilot", "Special", "Unaired"]
    assert not {"screen_size", "container", "scan_type"} & set(enums)


@pytest.mark.parametrize("options", [None, {"excludes": ["screen_size", "container"]}, {"includes": ["title"]}])
def test_properties_lists_the_known_values_of_open_vocabularies(options: Any) -> None:
    config = load_config({"no_user_config": True})["advanced_config"]
    sizes, containers = config["screen_size"], config["container"]

    props = api.properties(options)

    assert set(props["screen_size"]) - {None} == {f"{height}i" for height in sizes["interlaced"]} | {
        f"{height}p" for height in sizes["progressive"]
    }
    assert set(props["container"]) - {None} == {ext for exts in containers.values() for ext in exts}


def test_properties_lists_a_custom_container_as_it_is_returned() -> None:
    options = {"advanced_config": {"container": {"videos": ["XYZ"]}}}

    assert api.guessit("Movie.XYZ", options)["container"] == "xyz"
    containers = api.properties(options)["container"]
    assert "xyz" in containers
    assert "XYZ" not in containers


def test_enums_do_not_depend_on_the_corpus() -> None:
    assert _enums(_load_generator().build_schema([])) == _enums(GUESSIT_SCHEMA)


def test_generator_drops_a_value_removed_from_the_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_config({"no_user_config": True})
    del config["advanced_config"]["other"]["other"]["Proof"]
    config_path = tmp_path / "options.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    generator = _load_generator()
    build_schema = functools.partial(
        generator.build_schema,
        options={"no_user_config": True, "no_default_config": True, "config": [str(config_path)]},
    )
    monkeypatch.setattr(generator, "build_schema", build_schema)
    monkeypatch.setattr(generator, "corpus_guesses", _corpus_guesses)
    monkeypatch.setattr(generator, "SCHEMA_PY", tmp_path / "schema_generated.py")
    monkeypatch.setattr(generator, "OUTPUT_SCHEMA_JSON", tmp_path / "output-schema.json")

    generator.main()

    namespace: dict[str, Any] = {}
    exec((tmp_path / "schema_generated.py").read_text(encoding="utf-8"), namespace)
    remaining = [value for value in GUESSIT_SCHEMA["other"]["enum"] if value != "Proof"]
    assert len(remaining) == len(GUESSIT_SCHEMA["other"]["enum"]) - 1
    assert namespace["GUESSIT_SCHEMA"] == {**GUESSIT_SCHEMA, "other": {**GUESSIT_SCHEMA["other"], "enum": remaining}}
    json_schema = json.loads((tmp_path / "output-schema.json").read_text(encoding="utf-8"))
    assert json_schema["properties"]["other"]["oneOf"][0]["enum"] == remaining


def test_output_schema_json_is_draft07_describing_all_properties() -> None:
    with open(OUTPUT_SCHEMA_JSON, encoding="utf-8") as stream:
        output_schema = json.load(stream)
    assert "draft-07" in output_schema["$schema"]
    for name in GUESSIT_SCHEMA:
        assert name in output_schema["properties"], f"JSON schema missing {name}"


def test_json_schema_tells_the_form_of_a_language_and_of_a_country() -> None:
    description = api.json_schema()["definitions"]["Language"]["description"]
    values = [babelfish.Language("fra"), babelfish.Country("FR")]
    names = ", ".join(json.loads(json.dumps(values, cls=GuessitEncoder)))
    codes = ", ".join(yaml.safe_load(yaml.dump(values, Dumper=CustomDumper)))
    assert f"JSON output gives its name ({names})" in description
    assert f"YAML output its code ({codes})" in description


def test_guessit_schema_constant_is_deprecated() -> None:
    """The public ``guessit.GUESSIT_SCHEMA`` still works but warns; ``schema()`` replaces it."""
    import guessit

    with pytest.warns(DeprecationWarning, match="GUESSIT_SCHEMA"):
        deprecated = guessit.GUESSIT_SCHEMA
    assert deprecated == GUESSIT_SCHEMA


def test_schema_accessor_without_options_matches_frozen_schema() -> None:
    result = api.schema()
    assert result == GUESSIT_SCHEMA
    assert result is not GUESSIT_SCHEMA  # a copy, never the shared constant


def test_json_schema_accessor_without_options_matches_committed_file() -> None:
    with open(OUTPUT_SCHEMA_JSON, encoding="utf-8") as stream:
        committed = json.load(stream)
    assert api.json_schema() == committed


def test_schema_accessor_is_configuration_aware() -> None:
    """A custom advanced_config vocabulary is overlaid onto the enums, defaults kept."""
    options = {"advanced_config": {"streaming_service": {"MyOwnTV": "myowntv"}}}

    enum = api.schema(options)["streaming_service"]["enum"]
    assert "MyOwnTV" in enum
    assert "Netflix" in enum  # a default value is never dropped

    json_enum = api.json_schema(options)["properties"]["streaming_service"]["enum"]
    assert "MyOwnTV" in json_enum

    # Type and cardinality are configuration invariants.
    assert api.schema(options)["streaming_service"]["array"] == GUESSIT_SCHEMA["streaming_service"]["array"]
    assert "MyOwnTV" not in GUESSIT_SCHEMA["streaming_service"]["enum"]  # the constant stays untouched


def test_overlay_adds_property_absent_from_the_base() -> None:
    """A property surfaced by a custom rules_builder (absent from the frozen base) is added
    with an inferred type; free-form values yield no enum."""
    base = {"title": {"type": ["string"], "array": False, "scalar": True}}
    properties = {"title": [None], "custom_index": [1, 2, 3], "custom_free": [None]}

    result = overlay_config_enums(base, properties)

    assert result["custom_index"] == {"type": ["number"], "array": False, "scalar": True, "enum": [1, 2, 3]}
    assert result["custom_free"] == {"type": ["string"], "array": False, "scalar": True}
    assert list(result) == sorted(result)  # keys stay alphabetically ordered


def test_schema_py_is_not_stale() -> None:
    """guessit/schema_generated.py must match what scripts/gen_schema.py produces."""
    assert _built_schema() == GUESSIT_SCHEMA


def test_output_schema_json_is_not_stale() -> None:
    """guessit/data/output-schema.json must match the generator output."""
    expected = _load_generator().build_json_schema(_built_schema())
    with open(OUTPUT_SCHEMA_JSON, encoding="utf-8") as stream:
        committed = json.load(stream)
    assert committed == expected
