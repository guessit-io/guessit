"""
Config module.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, Any

from ..options import ConfigurationException

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

    from rebulk import Rebulk

_regex_prefix = "re:"
_import_prefix = "import:"
_pattern_types = ("regex", "string")


@cache
def _registries() -> dict[str, tuple[str, dict[str, Any]]]:
    """The functions a configuration value can name, for each kind of option."""
    # Imported here: the rule modules import this one.
    from ..rules.common import conflict_solvers, formatters, validators
    from ..rules.properties import other

    def pick(module: ModuleType, *names: str) -> tuple[str, dict[str, Any]]:
        return module.__name__, {name: getattr(module, name) for name in names}

    return {
        "validator": pick(validators, "seps_before", "seps_after", "seps_surround", "between_1_and_99"),
        "formatter": pick(formatters, "cleanup", "strip", "raw_cleanup", "reorder_title"),
        "conflict_solver": pick(
            conflict_solvers,
            "other_if_audio_codec",
            "other_unless_strong_audio_channels",
            "match_over_video_codec_or_strong_episode",
            "other_if_special_episode_details",
            "other_if_other_or_release_group",
        ),
        "callable": pick(other, "complete_words"),
    }


@cache
def legacy_expressions() -> dict[str, dict[str, Any]]:
    """The expressions the default configuration of guessit 4.5.5 held, for each kind of option, with the function
    that stands for each.

    A user configuration that copied a default section keeps loading; no other expression is accepted.
    """
    validators = _registries()["validator"][1]
    solvers = _registries()["conflict_solver"][1]
    return {
        "validator": {"lambda match: 0 < match.value < 100": validators["between_1_and_99"]},
        "conflict_solver": {
            "lambda match, other: other if other.name == 'audio_codec' else '__default__'": solvers[
                "other_if_audio_codec"
            ],
            "lambda match, other: match if other.name == 'audio_channels' "
            "and 'weak-audio_channels' not in other.tags else other": solvers["other_unless_strong_audio_channels"],
            "lambda match, conflicting: match if conflicting.name in ('video_codec', 'episode') "
            "and 'weak-episode' not in conflicting.tags else '__default__'": solvers[
                "match_over_video_codec_or_strong_episode"
            ],
            "lambda match, other: other if other.name == 'episode_details' "
            "and other.value == 'Special' else '__default__'": solvers["other_if_special_episode_details"],
        },
    }


def _resolve(kind: str, value: Any) -> Any:
    """Return the registered function a configuration value names. Nothing is evaluated nor imported."""
    module_name, functions = _registries()[kind]
    if isinstance(value, str):
        legacy = legacy_expressions().get(kind, {}).get(value)
        if legacy is not None:
            return legacy
        name = value.removeprefix(_import_prefix).removeprefix(module_name + ":")
        if name in functions:
            return functions[name]
    raise ConfigurationException(
        f"Configuration names an unknown {kind}: {value!r}. Expected one of: {', '.join(sorted(functions))}."
    )


def _process_option(name: str, value: Any) -> Any:
    if name in ("validator", "conflict_solver", "formatter"):
        if isinstance(value, dict):
            return {item_key: _process_option(name, item_value) for item_key, item_value in value.items()}
        if value is not None:
            return _resolve(name, value)
    return value


def _process_callable_entry(callable_spec: Any, rebulk: Rebulk, entry: dict[str, Any]) -> None:
    _resolve("callable", callable_spec)(rebulk, **entry)


def _build_entry_decl(entry: Any, options: dict[Any, Any], value: str) -> dict[str, Any]:
    entry_decl = dict(options.get(None, {}))
    if not value.startswith("_"):
        entry_decl["value"] = value
    if isinstance(entry, str):
        if entry.startswith(_regex_prefix):
            entry_decl["regex"] = [entry[len(_regex_prefix) :]]
        else:
            entry_decl["string"] = [entry]
    else:
        entry_decl.update(entry)
    if "pattern" in entry_decl:
        legacy_pattern = entry_decl.pop("pattern")
        if legacy_pattern.startswith(_regex_prefix):
            entry_decl["regex"] = [legacy_pattern[len(_regex_prefix) :]]
        else:
            entry_decl["string"] = [legacy_pattern]
    return entry_decl


def load_patterns(
    rebulk: Rebulk, pattern_type: str, patterns: list[str], options: dict[Any, Any] | None = None
) -> None:
    """
    Load patterns for a prepared config entry
    :param rebulk: Rebulk builder to use.
    :param pattern_type: Pattern type.
    :param patterns: Patterns
    :param options: kwargs options to pass to rebulk pattern function.
    :return:
    """
    default_options = options.get(None) if options else None
    item_options = dict(default_options) if default_options else {}
    pattern_type_option = options.get(pattern_type) if options else None
    if pattern_type_option:
        item_options.update(pattern_type_option)
    item_options = {name: _process_option(name, value) for name, value in item_options.items()}
    getattr(rebulk, pattern_type)(*patterns, **item_options)


def load_config_patterns(
    rebulk: Rebulk,
    config: dict[str, Any] | None,
    options: dict[Any, Any] | None = None,
    prepare: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> None:
    """
    Load patterns defined in given config.
    :param rebulk: Rebulk builder to use.
    :param config: dict containing pattern definition.
    :param options: Additional pattern options to use.
    :type options: Dict[Dict[str, str]] A dict where key is the pattern type (regex, string, functional) and value is
    the default kwargs options to pass.
    :param prepare: Called with the declaration of each entry, its value and patterns included, to return the one to
    load.
    :return:
    """
    if config is None:
        return

    if options is None:
        options = {}

    for value, raw_entries in config.items():
        entries = raw_entries if isinstance(raw_entries, list) else [raw_entries]
        for entry in entries:
            if isinstance(entry, dict) and "callable" in entry:
                arguments = {name: argument for name, argument in entry.items() if name != "callable"}
                _process_callable_entry(entry["callable"], rebulk, arguments)
                continue
            entry_decl = _build_entry_decl(entry, options, value)
            if prepare:
                entry_decl = prepare(entry_decl)

            for pattern_type in _pattern_types:
                patterns = entry_decl.get(pattern_type)
                if not patterns:
                    continue
                if not isinstance(patterns, list):
                    patterns = [patterns]
                patterns_entry_decl = dict(entry_decl)

                for pattern_type_to_remove in _pattern_types:
                    patterns_entry_decl.pop(pattern_type_to_remove, None)

                current_pattern_options = dict(options)
                current_pattern_options[None] = patterns_entry_decl

                load_patterns(rebulk, pattern_type, patterns, current_pattern_options)
