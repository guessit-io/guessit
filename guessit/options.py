#!/usr/bin/env python
"""
Options
"""

from __future__ import annotations

import copy
import json
import os
import shlex
import unicodedata
import warnings
from argparse import ArgumentParser
from collections.abc import Callable, Iterable, Mapping
from importlib.resources import files
from typing import Any, NoReturn, cast

TYPES = ("movie", "episode")

YAML_EXTENSIONS = (".yaml", ".yml")

INSTALL_YAML = 'install PyYAML, for example with: pip install "guessit[yaml]"'

LIST_OPTIONS = (
    "allowed_countries",
    "allowed_languages",
    "config",
    "excludes",
    "expected_group",
    "expected_title",
    "includes",
)


class ConfigurationException(Exception):
    """
    Exception raised for a mistake in the options or in a configuration file.
    """


class OptionsParser(ArgumentParser):
    """
    Argument parser that raises ConfigurationException for invalid arguments instead of exiting the process.
    """

    def error(self, message: str) -> NoReturn:
        raise ConfigurationException(message)


# importlib.resources.read_text() is deprecated since Python 3.11.
def read_text(package: str, filename: str) -> str:
    """
    Should behave like deprecated importlib.resources.read_text()
    """
    return str(files(package).joinpath(filename).read_text(encoding="utf-8"))


def build_argument_parser(add_help: bool = True) -> ArgumentParser:
    """
    Builds the argument parser
    :param add_help: whether the parser has the --help option, which prints the help and exits the process
    :type add_help: bool
    :return: the argument parser
    :rtype: ArgumentParser
    """
    opts = OptionsParser(add_help=add_help)
    opts.add_argument(dest="filename", help="Filename or release name to guess", nargs="*")

    naming_opts = opts.add_argument_group("Naming")
    naming_opts.add_argument(
        "-t",
        "--type",
        dest="type",
        choices=TYPES,
        default=None,
        help="The suggested file type: movie, episode. If undefined, type will be guessed.",
    )
    naming_opts.add_argument(
        "-n",
        "--name-only",
        dest="name_only",
        action="store_true",
        default=None,
        help='Parse files as name only, considering "/" and "\\" like other separators.',
    )
    naming_opts.add_argument(
        "-Y",
        "--date-year-first",
        action="store_true",
        dest="date_year_first",
        default=None,
        help="If short date is found, consider the first digits as the year.",
    )
    naming_opts.add_argument(
        "-D",
        "--date-day-first",
        action="store_true",
        dest="date_day_first",
        default=None,
        help="If short date is found, consider the second digits as the day.",
    )
    naming_opts.add_argument(
        "-L",
        "--allowed-languages",
        action="append",
        dest="allowed_languages",
        default=None,
        help="Language to recognize, added to the configured ones (can be used multiple times)",
    )
    naming_opts.add_argument(
        "-C",
        "--allowed-countries",
        action="append",
        dest="allowed_countries",
        default=None,
        help="Country to recognize, added to the configured ones (can be used multiple times)",
    )
    naming_opts.add_argument(
        "-E",
        "--episode-prefer-number",
        action="store_true",
        dest="episode_prefer_number",
        default=None,
        help='Guess "serie.213.avi" as the episode 213. Without this option, '
        "it will be guessed as season 2, episode 13",
    )
    naming_opts.add_argument(
        "-T",
        "--expected-title",
        action="append",
        dest="expected_title",
        default=None,
        help="Expected title to parse (can be used multiple times). "
        'A "re:" prefix starts a regular expression, which must come from a trusted source; '
        'write "re:re:" for a value that itself starts with "re:"',
    )
    naming_opts.add_argument(
        "-G",
        "--expected-group",
        action="append",
        dest="expected_group",
        default=None,
        help="Expected release group (can be used multiple times). "
        'A "re:" prefix starts a regular expression, which must come from a trusted source; '
        'write "re:re:" for a value that itself starts with "re:"',
    )
    naming_opts.add_argument(
        "--includes",
        action="append",
        dest="includes",
        default=None,
        help="Name of a property to detect, those not named being left out (can be used multiple times)",
    )
    naming_opts.add_argument(
        "--excludes",
        action="append",
        dest="excludes",
        default=None,
        help="Name of a property to leave out (can be used multiple times)",
    )

    input_opts = opts.add_argument_group("Input")
    input_opts.add_argument(
        "-f",
        "--input-file",
        dest="input_file",
        default=None,
        help="Read filenames from an input text file. File should use UTF-8 charset.",
    )

    output_opts = opts.add_argument_group("Output")
    output_opts.add_argument(
        "-v", "--verbose", action="store_true", dest="verbose", default=None, help="Display debug output on stderr"
    )
    output_opts.add_argument(
        "-P",
        "--show-property",
        dest="show_property",
        default=None,
        help="Display the value of a single property (title, season, video_codec, year, ...), "
        "in the format of --json or --yaml when given on the command line",
    )
    output_opts.add_argument(
        "-a",
        "--advanced",
        dest="advanced",
        action="store_true",
        default=None,
        help="Give the raw text and the position in the name of each value found, in the format of --json or --yaml "
        "when given",
    )
    output_opts.add_argument(
        "-s",
        "--single-value",
        dest="single_value",
        action="store_true",
        default=None,
        help="Keep only first value found for each property",
    )
    output_opts.add_argument(
        "-l",
        "--enforce-list",
        dest="enforce_list",
        action="store_true",
        default=None,
        help="Wrap each found value in a list even when property has a single value",
    )
    output_opts.add_argument(
        "-j",
        "--json",
        dest="json",
        action="store_true",
        default=None,
        help="Display information for filename guesses as json output",
    )
    output_opts.add_argument(
        "-y",
        "--yaml",
        dest="yaml",
        action="store_true",
        default=None,
        help="Display information for filename guesses as yaml output (needs the guessit[yaml] extra)",
    )
    output_opts.add_argument(
        "-i",
        "--output-input-string",
        dest="output_input_string",
        action="store_true",
        default=None,
        help="Add input_string property in the output",
    )

    conf_opts = opts.add_argument_group("Configuration")
    conf_opts.add_argument(
        "-c",
        "--config",
        dest="config",
        action="append",
        default=None,
        help="Path of a configuration file (.json, .yaml or .yml), or configuration written as a JSON string "
        "(can be used multiple times). It contains the same options as those from command line options, "
        'but option names have "-" characters replaced with "_". This configuration will be merged with '
        "default and user configuration files.",
    )
    conf_opts.add_argument(
        "--no-user-config",
        dest="no_user_config",
        action="store_true",
        default=None,
        help="Disable user configuration. If not defined, guessit tries to read configuration files "
        "at ~/.guessit/options.(json|yml|yaml), ~/.config/guessit/options.(json|yml|yaml) "
        "and guessit.options.(json|yml|yaml) in the current directory",
    )
    conf_opts.add_argument(
        "--no-default-config",
        dest="no_default_config",
        action="store_true",
        default=None,
        help="Disable default configuration. This should be done only if you are providing a full "
        'configuration through user configuration or --config option. If no "advanced_config" '
        "is provided by another configuration file, it will still be loaded from default "
        "configuration.",
    )

    information_opts = opts.add_argument_group("Information")
    information_opts.add_argument(
        "-p",
        "--properties",
        dest="properties",
        action="store_true",
        default=None,
        help="Display properties that can be guessed.",
    )
    information_opts.add_argument(
        "-V",
        "--values",
        dest="values",
        action="store_true",
        default=None,
        help="Display property values that can be guessed.",
    )
    information_opts.add_argument(
        "--schema",
        dest="schema",
        action="store_true",
        default=None,
        help="Display the property schema (type, cardinality and allowed values per property) "
        "for the effective configuration.",
    )
    information_opts.add_argument(
        "--json-schema",
        dest="json_schema",
        action="store_true",
        default=None,
        help="Display the draft-07 JSON Schema of the output for the effective configuration.",
    )
    information_opts.add_argument(
        "--version",
        dest="version",
        action="store_true",
        default=None,
        help="Display the guessit version and stop.",
    )

    return opts


def parse_options(options: Any = None, api: bool = False) -> dict[str, Any]:
    """
    Parse given option string

    :param options:
    :type options:
    :param api: whether the options come from a library call, which has no --help
    :type api: boolean
    :return:
    :rtype:
    """
    if isinstance(options, dict):
        return cast("dict[str, Any]", options)
    if options is None:
        return {} if api else vars(argument_parser.parse_args())
    return vars((api_argument_parser if api else argument_parser).parse_args(_split_arguments(options)))


def _split_arguments(options: Any) -> list[str]:
    if isinstance(options, str):
        try:
            return shlex.split(options)
        except ValueError as err:
            raise ConfigurationException(f"Invalid options {options!r}: {err}") from err
    if isinstance(options, Iterable) and not isinstance(options, Mapping):
        args = list(options)
        if all(isinstance(arg, str) for arg in args):
            return args
    raise ConfigurationException(f"Options must be a dict, a string or a list of strings, not {options!r}")


argument_parser = build_argument_parser()
api_argument_parser = build_argument_parser(add_help=False)


def compose(value: Any) -> Any:
    """
    Put the strings of a value in Unicode NFC, those of its mappings and collections included

    The values of two keys that are the same in that form are merged as those of two configurations are.
    :param value:
    :type value:
    :return:
    :rtype:
    """
    if isinstance(value, str):
        # normalize() turns an instance of a subclass into a plain string.
        return value if unicodedata.is_normalized("NFC", value) else unicodedata.normalize("NFC", value)
    if isinstance(value, Mapping):
        composed: dict[Any, Any] = {}
        for key, item in value.items():
            composed_key = compose(key)
            if composed_key in composed:
                merge_option_value(composed_key, compose(item), composed)
            else:
                composed[composed_key] = compose(item)
        return composed
    for collection in (list, tuple, set, frozenset):
        if isinstance(value, collection):
            return collection(compose(item) for item in value)
    return value


def normalize_options(options: dict[str, Any]) -> dict[str, Any]:
    """
    Give each list option the list of its strings, and refuse options of a wrong type.

    A single string is one value, and an empty one is no value, except as the path of a configuration file.
    The strings to match, those of the list options and of ``advanced_config``, are put in Unicode NFC. The path of a
    configuration file is not: its other form can name another file.
    :param options:
    :type options:
    :return: the given options when there is nothing to change, else a copy
    :rtype:
    """
    changes: dict[str, Any] = {}
    for option in LIST_OPTIONS:
        value = options.get(option)
        if value:
            values = [item for item in _as_iterable(option, value) if item is not None]
            for item in values:
                if not isinstance(item, str):
                    raise ConfigurationException(f"Option {option} takes strings, not {item!r}")
            if option != "config":
                values = [compose(item) for item in values if item]
            if values != value:
                changes[option] = values
    advanced_config = options.get("advanced_config")
    if advanced_config is not None:
        _check_mapping("advanced_config", advanced_config)
        composed = compose(advanced_config)
        if composed != advanced_config:
            changes["advanced_config"] = composed
    return {**options, **changes} if changes else options


def _as_iterable(option: str, value: Any) -> Iterable[Any]:
    if isinstance(value, str):
        return [value] if value else []
    if not isinstance(value, Iterable):
        raise ConfigurationException(f"Option {option} takes a list, not {value!r}")
    return value


def _check_mapping(option: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        raise ConfigurationException(f"Option {option} takes a mapping, not {value!r}")


def load_config(options: dict[str, Any]) -> dict[str, Any]:
    """
    Load options from configuration files, if defined and present.
    :param options:
    :type options:
    :return:
    :rtype:
    """
    options = normalize_options(options)
    config: dict[str, Any] = {}

    if not options.get("no_default_config"):
        default_options_data = read_text("guessit.config", "options.json")
        config = json.loads(default_options_data)

    config_files: list[str] = []

    if not options.get("no_user_config"):
        home_directory = os.path.expanduser("~")
        cwd = os.getcwd()
        config_files = [f for f in get_options_file_locations(home_directory, cwd, True) if os.path.exists(f)]
        if not is_yaml_supported():
            for config_file in [f for f in config_files if f.endswith(YAML_EXTENSIONS)]:
                config_files.remove(config_file)
                # Located here for Python to show it once, whoever loads the configuration again.
                warnings.warn(f'Configuration file "{config_file}" is ignored: {INSTALL_YAML}', stacklevel=1)

    custom_config_files = options.get("config")
    if custom_config_files:
        config_files = [*config_files, *custom_config_files]

    for config_file in config_files:
        config_file_options = load_config_file(config_file)
        if config_file_options:
            try:
                if not isinstance(config_file_options, Mapping):
                    raise ConfigurationException(f"it must hold a mapping of options, not {config_file_options!r}")
                config = merge_options(config, normalize_options(cast("dict[str, Any]", config_file_options)))
            except ConfigurationException as err:
                raise ConfigurationException(f'Configuration file "{config_file}" is invalid: {err}') from err

    if "advanced_config" not in config:
        # Guessit doesn't work without advanced_config, so we use default if no configuration files provides it.
        default_options_data = read_text("guessit.config", "options.json")
        default_options = json.loads(default_options_data)
        config["advanced_config"] = default_options["advanced_config"]

    return config


def merge_options(*options: Any) -> dict[str, Any]:
    """
    Merge options into a single options dict.
    :param options:
    :type options:
    :return:
    :rtype:
    """

    merged: dict[str, Any] = {}
    if options:
        if options[0]:
            merged.update(copy.deepcopy(options[0]))

        for option_set in options[1:]:
            if option_set:
                pristine = option_set.get("pristine")

                if pristine is True:
                    merged = {}
                elif pristine:
                    for to_reset in _as_iterable("pristine", pristine):
                        if to_reset in merged:
                            del merged[to_reset]

                for option, value in option_set.items():
                    merge_option_value(option, value, merged)

    return merged


def merge_option_value(option: str, value: Any, merged: dict[str, Any]) -> None:
    """
    Merge option value
    :param option:
    :param value:
    :param merged:
    :return:
    """
    if value is not None and option != "pristine":
        if option in merged and isinstance(merged[option], list):
            for val in [value] if isinstance(value, Mapping) else _as_iterable(option, value):
                if val not in merged[option] and val is not None:
                    merged[option].append(val)
        elif option in merged and isinstance(merged[option], dict):
            _check_mapping(option, value)
            merged[option] = merge_options(merged[option], value)
        elif isinstance(value, list):
            merged[option] = list(value)
        else:
            merged[option] = value


def load_config_file(filepath: str) -> Any:
    """
    Load a configuration as an options dict.

    Format of the file is given with filepath extension.
    :param filepath:
    :type filepath:
    :return:
    :rtype:
    """
    if filepath.endswith(".json"):
        return _parse_config_file(filepath, "JSON", json.loads)
    if filepath.endswith(YAML_EXTENSIONS):
        return _parse_config_file(filepath, "YAML", _load_yaml)

    try:
        # Try to load input as JSON
        return json.loads(filepath)
    except Exception:
        pass

    if not os.path.exists(filepath):
        raise ConfigurationException(f'Configuration "{filepath}" is neither an existing file nor valid JSON')
    raise ConfigurationException(f'Configuration file extension is not supported for "{filepath}" file.')


def _parse_config_file(filepath: str, syntax: str, parse: Callable[[str], Any]) -> Any:
    content = read_file(filepath, "Configuration file")
    try:
        config = parse(content)
    except ConfigurationException as err:
        raise ConfigurationException(f'Configuration file "{filepath}" cannot be read: {err}') from err
    except Exception as err:  # PyYAML lets errors of several types out for a value that does not match its tag.
        raise ConfigurationException(f'Configuration file "{filepath}" is not valid {syntax}: {err}') from err
    if config is not None and not isinstance(config, Mapping):
        raise ConfigurationException(f'Configuration file "{filepath}" must hold a mapping of options, not {config!r}')
    return config


def _load_yaml(content: str) -> Any:
    if not is_yaml_supported():
        raise ConfigurationException(INSTALL_YAML)
    import yaml

    return yaml.load(content, yaml.SafeLoader)


def is_yaml_supported() -> bool:
    """
    Whether PyYAML is installed
    """
    try:
        import yaml  # noqa: F401
    except ImportError:
        return False
    return True


def read_file(filepath: str, description: str) -> str:
    """
    Read a UTF-8 text file given by the caller, without its byte order mark

    Raises ConfigurationException when it cannot be read.
    :param filepath:
    :type filepath: str
    :param description: what the file is, to name it in the error
    :type description: str
    :return:
    :rtype: str
    """
    try:
        with open(filepath, encoding="utf-8-sig") as file:
            return file.read()
    except (OSError, ValueError) as err:
        reason = err.strerror if isinstance(err, OSError) else err
        raise ConfigurationException(f'{description} "{filepath}" cannot be read: {reason}') from err


def get_options_file_locations(homedir: str, cwd: str, yaml_supported: bool = False) -> list[str]:
    """
    Get all possible locations for options file.
    :param homedir: user home directory
    :type homedir: basestring
    :param cwd: current working directory
    :type homedir: basestring
    :return:
    :rtype: list
    """
    locations: list[str] = []

    configdirs = [
        (os.path.join(homedir, ".guessit"), "options"),
        (os.path.join(homedir, ".config", "guessit"), "options"),
        (cwd, "guessit.options"),
    ]
    configexts = ["json"]

    if yaml_supported:
        configexts.append("yaml")
        configexts.append("yml")

    for configdir in configdirs:
        for configext in configexts:
            locations.append(os.path.join(configdir[0], configdir[1] + "." + configext))

    return locations
