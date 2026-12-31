#!/usr/bin/env python
"""Build the property schema for a given configuration.

The structural base — every property's type and cardinality (``array``/``scalar``)
— is generated offline and frozen in :data:`guessit.schema_generated.GUESSIT_SCHEMA`.
A custom ``advanced_config`` can add values (a ``streaming_service``, an ``edition``) and
patterns, so a configuration-aware schema is the frozen base with its enums overlaid from
``properties(options)``, and a list accepted wherever the patterns can give one.

:func:`build_json_schema` converts such a mapping into a draft-07 JSON Schema and
is the single source used both here and by ``scripts/gen_schema.py``.
"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from rebulk.pattern import FunctionalPattern, RePattern, StringPattern

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from rebulk.introspector import Introspection
    from rebulk.pattern import Pattern


def enum_values(values: Any) -> set[Any]:
    """Flatten a ``properties()`` value list into scalar enum members.

    Compound declared values (e.g. edition's ``['Ultimate', 'Collector']``) are
    flattened; ``None`` (free/computed value marker) is dropped.
    """
    flattened: set[Any] = set()
    for value in values or []:
        if value is None:
            continue
        if isinstance(value, list):
            flattened.update(item for item in value if item is not None)
        else:
            flattened.add(value)
    return flattened


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    return "number" if isinstance(value, int | float) else "string"


def given_values(introspection: Introspection) -> dict[str, list[Any]]:
    """The properties that the patterns give, with their values, ``None`` being a free one.

    A functional pattern is left out: it can give a single match, as the search of a date does.
    """
    given: defaultdict[str, list[Any]] = defaultdict(list)
    for description in introspection.patterns:
        pattern = description.pattern
        if isinstance(pattern, FunctionalPattern):
            continue
        if pattern.properties or not isinstance(pattern, StringPattern | RePattern):
            for name, values in description.properties.items():
                given[name].extend(values)
            continue
        hidden = {None, *pattern.private_names, *pattern.ignore_names}
        gives_children = (pattern.children or pattern.every) and not pattern.private_children
        if (not pattern.children or pattern.every) and not pattern.private_parent and pattern.name not in hidden:
            given[str(pattern.name)].append(_fixed_value(pattern, pattern.name, "__parent__"))
        if gives_children and isinstance(pattern, RePattern):
            for regex in pattern.patterns:
                names = {*regex.groupindex, *([pattern.name] if regex.groups > len(regex.groupindex) else [])}
                for child in names - hidden:
                    given[str(child)].append(_fixed_value(pattern, child, "__children__"))
    return dict(given)


def free_names(introspection: Introspection) -> set[str]:
    """The properties to which a rule or a functional pattern declares a free value."""
    descriptions = [
        *introspection.rules,
        *(item for item in introspection.patterns if isinstance(item.pattern, FunctionalPattern)),
    ]
    return {name for item in descriptions for name, values in item.properties.items() if None in values}


def _fixed_value(pattern: Pattern, name: str | None, kind: str) -> Any:
    return next((pattern.values[key] for key in (name, kind, None) if pattern.values.get(key) is not None), None)


def overlay_config_enums(
    base: dict[str, Any],
    properties: dict[str, Any],
    pattern_values: Mapping[str, Collection[Any]] = MappingProxyType({}),
    open_names: Collection[str] = (),
) -> dict[str, Any]:
    """Overlay the enums from ``properties()`` onto the frozen structural base.

    ``base`` is :data:`GUESSIT_SCHEMA` (type + cardinality per property, plus the
    default enums). ``properties`` is the output of ``api.properties(options)`` for
    the effective configuration. The result keeps the base structure and, for every
    closed-vocabulary property, unions its enum with the configured values — so a
    custom vocabulary shows up without ever dropping a known default value.

    ``pattern_values`` is what the patterns give, as :func:`given_values`
    returns it. Such a pattern can match several times, so its properties accept a list. A
    property with a free value has no enum, nor has one of ``open_names``.

    A property present in ``properties`` but absent from the base (introduced by a
    custom configuration or ``rules_builder``) is added with an inferred type and accepts
    one value or a list, as nothing limits it to a single match.
    """
    schema = deepcopy(base)

    for name, spec in schema.items():
        given = pattern_values.get(name) or ()
        if given:
            spec["array"] = True
        if "enum" not in spec:
            continue
        if None in given or name in open_names:
            del spec["enum"]
        else:
            spec["enum"] = sorted(set(spec["enum"]) | enum_values(properties.get(name)), key=str)

    for name, values in properties.items():
        if name in schema:
            continue
        free = None in values or None in (pattern_values.get(name) or ())
        members = enum_values(values)
        types = {_type_name(item) for item in members} | ({"string"} if free or not members else set())
        entry: dict[str, Any] = {
            "type": sorted(types),
            "array": True,
            "scalar": True,
        }
        if members and not free:
            entry["enum"] = sorted(members, key=str)
        schema[name] = entry

    return dict(sorted(schema.items(), key=lambda item: str(item[0])))


def enforce_lists(schema: dict[str, Any]) -> dict[str, Any]:
    """The same schema, for guesses whose values are all lists."""
    return {name: {**spec, "array": True, "scalar": False} for name, spec in schema.items()}


def build_json_schema(schema: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Build the draft-07 JSON Schema from a ``GUESSIT_SCHEMA``-shaped mapping."""
    language_def = {
        "type": ["object", "string"],
        "description": "A language or a country. The JSON output gives its name (French, France), "
        "the YAML output its code (fr, FR), and the Python API a babelfish object.",
        "properties": {
            "name": {"type": "string"},
            "alpha3": {"type": "string"},
            "alpha2": {"type": "string"},
            "country": {"type": ["string", "null"]},
            "script": {"type": ["string", "null"]},
        },
    }
    json_base = {"string": "string", "number": "number", "boolean": "boolean", "object": "object"}

    def base_fragment(spec: dict[str, Any]) -> dict[str, Any]:
        if "Language" in spec["type"]:
            return {"$ref": "#/definitions/Language"}
        frag: dict[str, Any] = {"type": [json_base[t] for t in spec["type"]]}
        if len(frag["type"]) == 1:
            frag["type"] = frag["type"][0]
        if spec.get("enum"):
            frag["enum"] = list(spec["enum"])
        return frag

    properties: dict[str, Any] = {}
    for name, spec in schema.items():
        base = base_fragment(spec)
        if spec["array"] and spec["scalar"]:
            properties[name] = {"oneOf": [base, {"type": "array", "items": base}]}
        elif spec["array"]:
            properties[name] = {"type": "array", "items": base}
        else:
            properties[name] = base

    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "$id": "https://github.com/guessit-io/guessit/output-schema.json",
        "title": "guessit output",
        "description": "Metadata extracted from a release name. Every property is optional; "
        "presence depends on the input. Generated by scripts/gen_schema.py.",
        "type": "object",
        "definitions": {"Language": language_def},
        "properties": properties,
        "additionalProperties": True,
    }
