#!/usr/bin/env python
"""Tests for the machine-readable property schema."""

from __future__ import annotations

import datetime
import functools
import importlib.util
import json
import re
from pathlib import Path
from typing import Any, ClassVar

import babelfish
import fastjsonschema
import pytest
import yaml
from rebulk import Rebulk, Rule

from guessit import api
from guessit.api import GuessItApi
from guessit.jsonutils import GuessitEncoder
from guessit.options import load_config
from guessit.rules import rebulk_builder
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


def _cardinalities(schema: dict[str, Any]) -> dict[str, tuple[bool, bool]]:
    return {name: (spec["array"], spec["scalar"]) for name, spec in schema.items()}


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


def test_properties_doc_lists_the_values_of_every_closed_vocabulary() -> None:
    """docs/properties.md must list the values of each enum, all of them and no other, once each."""
    _, *parts = re.split(r"^-   \*\*([^*]+)\*\*$", PROPERTIES_DOC.read_text(encoding="utf-8"), flags=re.MULTILINE)
    documented = {
        name.replace("\\", ""): [
            value
            for line in re.findall(r"^ {4}- +(.*)$", section, flags=re.MULTILINE)
            for value in re.findall(r"`([^`]+)`", line)
        ]
        for name, section in zip(parts[::2], parts[1::2], strict=True)
    }

    for name, enum in _enums(api.schema()).items():
        assert sorted(documented[name]) == sorted(enum), f"docs/properties.md is out of date for {name}"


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


@pytest.mark.parametrize(
    ("prop", "name", "options"),
    [
        ("aspect_ratio", "1280x720.1440x1080", None),
        ("audio_bit_rate", "Movie.448kbps.384kbps.mkv", None),
        ("bonus", "Movie-x01.x02.1080p.mkv", None),
        ("cd", "Movie.2010.CD1.Extras.CD2.avi", None),
        ("cd_count", "Movie.2010.2CD.cd 1of3", None),
        ("color_depth", "Movie.2020.10bit.8bit.mkv", None),
        ("country", "The.Office.US.UK.1x03.mkv", None),
        ("crc32", "[Group] Show - 07 [44419534] [5DDC1352].mkv", None),
        ("credits_number", "Show_NCED01_OP02.mkv", None),
        ("episode_count", "Show.1of12.2of13.mkv", None),
        ("film", "Movie.f01.1080p.f02.mkv", None),
        ("frame_rate", "Movie.1080p.30fps.24fps.mkv", None),
        ("imdb_id", "Movie.2010.tt1234567.tt7654321.mkv", None),
        ("release_group", "Movie.2010.AAA.x264.BBB.mkv", {"expected_group": ["AAA", "BBB"]}),
        ("screen_size", "Movie.AC3.2010.1080p/Movie.AC3.(1080p 2010).x264.720p.mkv", None),
        ("size", "Movie.177MB.4.3GB.mkv", None),
        ("streaming_service", "Movie.NF.WEB-DL.1080p.AMZN.WEB-DL.mkv", None),
        ("title", "Alpha.Show.Beta.S01E01.mkv", {"expected_title": ["Alpha", "Beta"]}),
        ("tmdb_id", "Movie {tmdb-123} {tmdb-456}.mkv", None),
        ("tvdb_id", "Movie [tvdbid-123] [tvdbid-456].mkv", None),
        ("uuid", "Movie/42e7e8a48eb7454aaebebcf49705ce41.XD607ebb-BRc59935-5155473f-1c5f49.mkv", None),
        ("version", "Show.S01E01v2.S01E02v3.mkv", None),
        ("video_bit_rate", "Movie.1080i.HDTV.20.Mbps.480p.1.5Mbps.mkv", None),
        ("video_codec", "Movie.2020.H264.H265.mkv", None),
        ("volume", "Manga.vol.3.vol.127.mkv", None),
        ("website", "[www.one.com] Movie [www.two.com].mkv", None),
        ("week", "Show.Week.12.Week.13.mkv", None),
    ],
)
def test_guess_with_several_values_validates(prop: str, name: str, options: Any) -> None:
    guess = api.guessit(name, options)

    assert isinstance(guess[prop], list)
    fastjsonschema.validate(api.json_schema(), _as_json(guess))


@pytest.mark.parametrize(
    ("prop", "name", "expected"),
    [
        ("type", "Movie.2010/Show.S01E01.mkv", "episode"),
        ("mimetype", "Movie.mkv/Movie.mp4", "video/mp4"),
        ("date", "Show.2010-01-02.2011-03-04.mkv", datetime.date(2010, 1, 2)),
        ("proper_count", "Movie.PROPER.1080p.REAL.REPACK.mkv", 3),
        ("bonus_title", "Movie Title-x01-One.1080p.x02-Two.mkv", "One"),
        ("film_title", "Movie One-f01-Movie Two.1080p-f02-Two.mkv", "Movie One"),
    ],
)
def test_property_of_a_single_match_is_a_scalar(prop: str, name: str, expected: Any) -> None:
    guess = api.guessit(name)

    assert guess[prop] == expected
    assert (GUESSIT_SCHEMA[prop]["array"], GUESSIT_SCHEMA[prop]["scalar"]) == (False, True)
    fastjsonschema.validate(api.json_schema(), _as_json(guess))
    with pytest.raises(fastjsonschema.JsonSchemaValueException):
        fastjsonschema.validate(api.json_schema(), _as_json({prop: [expected, expected]}))


def test_only_the_properties_of_a_single_match_refuse_a_list() -> None:
    assert {name for name, spec in GUESSIT_SCHEMA.items() if not spec["array"]} == _load_generator().SINGLE_VALUED
    assert all(spec["scalar"] for spec in GUESSIT_SCHEMA.values())


def test_cardinality_does_not_depend_on_the_corpus() -> None:
    build_schema = _load_generator().build_schema
    expected = _cardinalities(GUESSIT_SCHEMA)

    without_guess = _cardinalities(build_schema([]))
    assert without_guess == {name: expected[name] for name in without_guess}
    assert _cardinalities(build_schema([dict.fromkeys(GUESSIT_SCHEMA, "value")])) == expected
    assert _cardinalities(build_schema([{name: ["one", "two"] for name in GUESSIT_SCHEMA}])) == expected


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
    # babelfish < 0.7 gives the name of a country in capitals
    assert f"JSON output gives its name ({names})".lower() in description.lower()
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

    json_enum = api.json_schema(options)["properties"]["streaming_service"]["oneOf"][0]["enum"]
    assert "MyOwnTV" in json_enum

    # Only the values change.
    assert api.schema(options)["streaming_service"]["array"] == GUESSIT_SCHEMA["streaming_service"]["array"]
    assert "MyOwnTV" not in GUESSIT_SCHEMA["streaming_service"]["enum"]  # the constant stays untouched


def test_overlay_adds_property_absent_from_the_base() -> None:
    """A property surfaced by a custom rules_builder (absent from the frozen base) is added
    with an inferred type, as one value or a list; free-form values yield no enum."""
    base = {"title": {"type": ["string"], "array": False, "scalar": True}}
    properties = {"title": [None], "custom_index": [1, 2, 3], "custom_free": [None]}

    result = overlay_config_enums(base, properties)

    assert result["custom_index"] == {"type": ["number"], "array": True, "scalar": True, "enum": [1, 2, 3]}
    assert result["custom_free"] == {"type": ["string"], "array": True, "scalar": True}
    assert list(result) == sorted(result)  # keys stay alphabetically ordered


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Movie.2020.ALPHA.x264.mkv", "Alpha"), ("Movie.2020.ALPHA.x264.BETA.mkv", ["Alpha", "Beta"])],
)
def test_property_added_by_a_configuration_accepts_one_value_or_a_list(name: str, expected: Any) -> None:
    studios = {studio: {"string": studio.upper(), "name": "studio"} for studio in ("Alpha", "Beta")}
    options = {"advanced_config": {"edition": {"edition": studios}}}

    guess = api.guessit(name, options)
    spec = api.schema(options)["studio"]

    assert guess["studio"] == expected
    assert (spec["array"], spec["scalar"], spec["enum"]) == (True, True, ["Alpha", "Beta"])
    fastjsonschema.validate(api.json_schema(options), _as_json(guess))


def test_schema_py_is_not_stale() -> None:
    """guessit/schema_generated.py must match what scripts/gen_schema.py produces."""
    assert _built_schema() == GUESSIT_SCHEMA


def test_output_schema_json_is_not_stale() -> None:
    """guessit/data/output-schema.json must match the generator output."""
    expected = _load_generator().build_json_schema(_built_schema())
    with open(OUTPUT_SCHEMA_JSON, encoding="utf-8") as stream:
        committed = json.load(stream)
    assert committed == expected


def _edition(**entries: Any) -> dict[str, Any]:
    return {"advanced_config": {"edition": {"edition": entries}}}


STUDIO = _edition(Foo={"string": "FOO", "name": "studio"}, _x={"regex": r"STU\d", "name": "studio"})
RANK = _edition(Five={"string": "FIVE", "name": "rank", "value": 5}, _x={"regex": r"RANK\d", "name": "rank"})
FREE_EDITION = _edition(_x={"regex": r"EDI\d", "name": "edition"})
TWO_FILM_TITLES = _edition(Foo={"string": "FOO", "name": "film_title"}, Bar={"string": "BARR", "name": "film_title"})


@pytest.mark.parametrize(
    ("name", "options", "expected"),
    [
        ("Movie.2010.STU5.x264.mkv", STUDIO, {"studio": "STU5"}),
        ("Movie.2010.FOO.x264.mkv", STUDIO, {"studio": "Foo"}),
        ("Movie.2010.EDI5.x264.mkv", FREE_EDITION, {"edition": "EDI5"}),
        ("Movie.2010.FOO.x264.BARR.mkv", TWO_FILM_TITLES, {"film_title": ["Foo", "Bar"]}),
        ("Movie.2010.FOO.x264.mkv", TWO_FILM_TITLES, {"film_title": "Foo"}),
        ("Movie.2010.foo.x264.mkv", _edition(_x={"string": "FOO"}), {"edition": "foo"}),
        (
            "Movie.2010.ZED.5.BA.x264.mkv",
            _edition(
                _x={
                    "regex": r"ZED-(?P<edition>\d)-(?P<other>BA)",
                    "children": True,
                    "private_parent": True,
                    "value": {"other": "B"},
                }
            ),
            {"edition": "5", "other": "B"},
        ),
        ("Movie.2010.ZED.5.x264.mkv", _edition(_x={"regex": r"ZED-(\d)", "children": True}), {"edition": "5"}),
        (
            "Movie.2010.SRC5.x264.mkv",
            {"advanced_config": {"source": {"source": {"_x": {"regex": r"SRC\d", "rip_suffix": "optional"}}}}},
            {"source": "SRC5"},
        ),
        ("Movie.2010.RANK5.x264.mkv", RANK, {"rank": "RANK5"}),
        ("Movie.2010.FIVE.x264.mkv", RANK, {"rank": 5}),
        ("Movie.2010.PROPER.mkv", {"enforce_list": True}, {"type": ["movie"], "proper_count": [1]}),
        ("Show.2010-01-02.French.mkv", {"enforce_list": True}, {"date": [datetime.date(2010, 1, 2)]}),
        ("Movie.2010.STU5.x264.mkv", {**STUDIO, "enforce_list": True}, {"studio": ["STU5"]}),
        ("Movie.2010.FRENCH.ENGLISH.mkv", {"enforce_list": True, "single_value": True}, {"year": [2010]}),
    ],
)
def test_guess_validates_against_the_schema_of_its_options(name: str, options: Any, expected: Any) -> None:
    guess = api.guessit(name, options)

    assert {key: guess[key] for key in expected} == expected
    fastjsonschema.validate(api.json_schema(options), _as_json(guess))


def test_a_free_value_only_opens_its_own_property() -> None:
    default = api.schema()

    assert {name for name, spec in api.schema(FREE_EDITION).items() if spec != default[name]} == {"edition"}
    assert "enum" not in api.schema(STUDIO)["studio"]
    assert api.schema(_edition(Foo={"string": "FOO", "name": "studio"}))["studio"]["enum"] == ["Foo"]


def test_a_pattern_opens_only_the_cardinality_of_its_property() -> None:
    default = api.schema()

    assert {name for name, spec in api.schema(TWO_FILM_TITLES).items() if spec != default[name]} == {"film_title"}


def test_enforce_list_refuses_a_single_value() -> None:
    schema = api.json_schema({"enforce_list": True})

    with pytest.raises(fastjsonschema.JsonSchemaValueException):
        fastjsonschema.validate(schema, {"type": "movie"})
    assert api.schema() == GUESSIT_SCHEMA


@pytest.mark.parametrize(
    ("entry", "opened"),
    [
        ({"regex": r"(?P<studio>ZED\d)", "children": True, "private_parent": True}, {"studio"}),
        ({"regex": r"ZED(?P<source>\d)"}, {"edition"}),
        ({"regex": r"ZED(?P<source>\d)", "every": True}, {"edition", "source"}),
        ({"regex": r"ZED(?P<source>\d)", "every": True, "private_names": ["source"]}, {"edition"}),
        ({"regex": r"ZED(?P<source>\d)", "every": True, "private_children": True}, {"edition"}),
        ({"regex": r"ZED\d", "private": True}, set()),
    ],
)
def test_a_pattern_opens_only_the_properties_it_gives(entry: dict[str, Any], opened: set[str]) -> None:
    default = api.schema()

    assert {name for name, spec in api.schema(_edition(_x=entry)).items() if spec != default.get(name)} == opened


@pytest.mark.parametrize("kind", ["functional", "rule"])
def test_a_free_value_of_a_custom_builder_opens_its_property(kind: str) -> None:
    class FreeEdition(Rule):
        properties: ClassVar[dict[str, list[Any]]] = {"edition": [None]}

        def when(self, matches: Any, context: Any) -> Any:
            return False

    def builder(advanced_config: dict[str, Any]) -> Rebulk:
        rebulk = rebulk_builder(advanced_config)
        if kind == "rule":
            return rebulk.rules(FreeEdition)
        return rebulk.functional(lambda string: (string.index("ZED5"), string.index("ZED5") + 4), name="edition")

    custom = GuessItApi()
    custom.configure({}, rules_builder=builder)

    assert "enum" not in custom.schema({})["edition"]
    assert "enum" in custom.schema({})["source"]
    if kind == "functional":
        guess = custom.guessit("Movie.2010.ZED5.x264.mkv")
        assert guess["edition"] == "ZED5"
        fastjsonschema.validate(custom.json_schema({}), _as_json(guess))


def test_a_chain_of_a_custom_builder_opens_what_it_declares() -> None:
    def builder(advanced_config: dict[str, Any]) -> Rebulk:
        rebulk = rebulk_builder(advanced_config)
        rebulk.chain(properties={"film_title": ["Foo", "Bar"], "edition": [None], "studio": []}).regex(r"ZED\d")
        return rebulk

    custom = GuessItApi()
    custom.configure({}, rules_builder=builder)
    schema = custom.schema({})

    assert schema["film_title"]["array"]
    assert "enum" not in schema["edition"]
    assert "enum" not in schema["studio"]
