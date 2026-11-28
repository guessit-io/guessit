#!/usr/bin/env python
"""
Generate the machine-readable property schema and JSON Schema.

Source of truth (self-contained — no guessit-js needed):
  - the values the rules declare  → enum lists
  - guessit/test/**/*.yml inputs  → runtime type
  - SINGLE_VALUED                 → cardinality (array/scalar)

Outputs (committed):
  - guessit/schema_generated.py   → GUESSIT_SCHEMA (typed dict) + PropertySchema
  - guessit/data/output-schema.json → JSON Schema (draft-07) of the output

Run:  uv run python scripts/gen_schema.py
Keep the outputs in sync; a test asserts they don't drift.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

import babelfish
import yaml

from guessit import api
from guessit.rules.common.quantity import BitRate, FrameRate, Size
from guessit.schema_builder import build_json_schema, enum_values
from guessit.yamlutils import OrderedDictYAMLLoader

if TYPE_CHECKING:
    from collections.abc import Iterable

ROOT = Path(__file__).resolve().parent.parent
TEST_DIR = ROOT / "guessit" / "test"
SCHEMA_PY = ROOT / "guessit" / "schema_generated.py"
OUTPUT_SCHEMA_JSON = ROOT / "guessit" / "data" / "output-schema.json"

# Closed-vocabulary properties: these expose an `enum`. Everything else is free
# text / numeric / structured and gets a type only. (Mirrors guessit-js.)
#
# `screen_size` and `container` are open: guessit emits any `<width>x<height>` and any `.rNN`.
#
# `mimetype` is deliberately NOT constrained: it is computed by the stdlib
# `mimetypes.guess_type`, whose vocabulary depends on the Python version and the
# host's mime database (/etc/mime.types). Pinning its enum would make the schema
# environment-specific and the drift test fail across the CI Python matrix.
VALUE_CONSTRAINED = {
    "source", "video_codec", "audio_codec", "audio_channels",
    "audio_profile", "video_profile", "video_api", "color_depth",
    "other", "edition", "type", "streaming_service",
    "episode_details", "episode_format", "language_variant",
}  # fmt: skip

# Properties rendered as a language/country object (or its string code).
LANGUAGE_PROPS = {"language", "subtitle_language", "country"}

# Properties given by a single match. Any other property is a list as soon as a name gives
# several values for it, whether or not a corpus entry does.
SINGLE_VALUED = {"type", "mimetype", "date", "proper_count", "bonus_title", "film_title"}

# The generated files describe the default configuration.
_OPTIONS = {"no_user_config": True}

_TOKEN_PREFIX = re.compile(r"^[ +-]+")


def _base_type(value: Any) -> str:
    """Map a runtime value to a schema base type."""
    if isinstance(value, babelfish.Language | babelfish.Country):
        return "Language"
    if isinstance(value, bool):  # before int — bool is a subclass of int
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, Size | BitRate | FrameRate):
        return "string"  # quantities render as strings
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    return "string"


def _corpus_inputs() -> list[str]:
    """All input strings from the YAML corpus, token prefixes stripped."""
    inputs: list[str] = []
    for path in sorted(TEST_DIR.rglob("*.yml")) + sorted(TEST_DIR.rglob("*.yaml")):
        with open(path, encoding="utf-8") as stream:
            data = yaml.load(stream, OrderedDictYAMLLoader)
        if not isinstance(data, dict):
            continue
        for key in data:
            text = key if isinstance(key, str) else str(key)
            inputs.append(_TOKEN_PREFIX.sub("", text))
    return inputs


def corpus_guesses() -> list[tuple[str, dict[str, Any]]]:
    """Every input of the corpus, with what guessit returns for it."""
    guesses: list[tuple[str, dict[str, Any]]] = []
    for string in _corpus_inputs():
        try:
            guesses.append((string, api.guessit(string, _OPTIONS)))
        except Exception:  # a single bad input must not abort generation
            continue
    return guesses


def build_schema(guesses: Iterable[dict[str, Any]], options: dict[str, Any] = _OPTIONS) -> dict[str, dict[str, Any]]:
    """Build the GUESSIT_SCHEMA mapping: enums from the rules, types from the guesses."""
    declared = api.default_api._declared_properties(options)

    types: dict[str, set[str]] = defaultdict(set)
    for guess in guesses:
        for name, value in guess.items():
            types[name].update(_base_type(item) for item in (value if isinstance(value, list) else [value]))

    schema: dict[str, dict[str, Any]] = {}
    for name in sorted(set(declared) | set(types)):
        enum = sorted(enum_values(declared.get(name)), key=str) if name in VALUE_CONSTRAINED else []

        base = sorted(types.get(name, set()))
        if name in LANGUAGE_PROPS:
            base = ["Language"]
        elif not base:  # never emitted by the corpus → fall back to a plausible type
            base = (
                ["number"] if all(isinstance(v, int) and not isinstance(v, bool) for v in enum) and enum else ["string"]
            )

        entry: dict[str, Any] = {
            "type": base,
            "array": name not in SINGLE_VALUED,
            "scalar": True,
        }
        if enum:
            entry["enum"] = enum
        schema[name] = entry
    return schema


def render_schema_py(schema: dict[str, dict[str, Any]]) -> str:
    """Render guessit/schema_generated.py (Python literal; `ruff format` prettifies it)."""
    body = repr(schema)
    return (
        "#!/usr/bin/env python\n"
        '"""Machine-readable schema of every property guessit can emit.\n\n'
        "AUTO-GENERATED by scripts/gen_schema.py — do not edit by hand.\n"
        "Regenerate: uv run python scripts/gen_schema.py\n"
        '"""\n\n'
        "from __future__ import annotations\n\n"
        "from typing import Literal, TypedDict\n\n"
        'PropertyType = Literal["string", "number", "boolean", "Language", "object"]\n\n\n'
        "class PropertySchema(TypedDict, total=False):\n"
        '    """Description of a single property guessit can emit."""\n\n'
        "    type: list[PropertyType]\n"
        "    array: bool\n"
        "    scalar: bool\n"
        "    enum: list[str | int]\n\n\n"
        f"GUESSIT_SCHEMA: dict[str, PropertySchema] = {body}\n"
    )


def main() -> None:
    schema = build_schema(guess for _, guess in corpus_guesses())
    SCHEMA_PY.write_text(render_schema_py(schema), encoding="utf-8")
    OUTPUT_SCHEMA_JSON.write_text(
        json.dumps(build_json_schema(schema), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Wrote {SCHEMA_PY} and {OUTPUT_SCHEMA_JSON} ({len(schema)} properties)")


if __name__ == "__main__":
    main()
