#!/usr/bin/env python
"""
Options
"""

from __future__ import annotations

import copy
import json
import os
import shlex
from argparse import ArgumentParser
from collections.abc import Iterable, Mapping
from importlib.resources import files
from typing import Any, NoReturn, cast

TYPES = ("movie", "episode")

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
        help="Allowed language (can be used multiple times)",
    )
    naming_opts.add_argument(
        "-C",
        "--allowed-countries",
        action="append",
        dest="allowed_countries",
        default=None,
        help="Allowed country (can be used multiple times)",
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
        help="Expected title to parse (can be used multiple times)",
    )
    naming_opts.add_argument(
        "-G",
        "--expected-group",
        action="append",
        dest="expected_group",
        default=None,
        help="Expected release group (can be used multiple times)",
    )
    naming_opts.add_argument(
        "--includes", action="append", dest="includes", default=None, help="List of properties to be detected"
    )
    naming_opts.add_argument(
        "--excludes", action="append", dest="excludes", default=None, help="List of properties to be ignored"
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
        "-v", "--verbose", action="store_true", dest="verbose", default=None, help="Display debug output"
    )
    output_opts.add_argument(
        "-P",
        "--show-property",
        dest="show_property",
        default=None,
        help="Display the value of a single property (title, season, video_codec, year, ...)",
    )
    output_opts.add_argument(
        "-a",
        "--advanced",
        dest="advanced",
        action="store_true",
        default=None,
        help="Display advanced information for filename guesses, as json output",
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
        help="Display information for filename guesses as yaml output",
    )
    output_opts.add_argument(
        "-i",
        "--output-input-string",
        dest="output_input_string",
        action="store_true",
        default=False,
        help="Add input_string property in the output",
    )

    conf_opts = opts.add_argument_group("Configuration")
    conf_opts.add_argument(
        "-c",
        "--config",
        dest="config",
        action="append",
        default=None,
        help="Filepath to configuration file. Configuration file contains the same "
        'options as those from command line options, but option names have "-" characters '
        'replaced with "_". This configuration will be merged with default and user '
        "configuration files.",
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
        "--version", dest="version", action="store_true", default=None, help="Display the guessit version."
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


def normalize_options(options: dict[str, Any]) -> dict[str, Any]:
    """
    Give each list option the list of its strings, and refuse options of a wrong type.

    A single string is one value, and an empty one is no value, except as the path of a configuration file.
    :param options:
    :type options:
    :return: the given options when there is nothing to change, else a copy
    :rtype:
    """
    changes = {}
    for option in LIST_OPTIONS:
        value = options.get(option)
        if value:
            values = [item for item in _as_iterable(option, value) if item is not None]
            for item in values:
                if not isinstance(item, str):
                    raise ConfigurationException(f"Option {option} takes strings, not {item!r}")
            if option != "config":
                values = [item for item in values if item]
            if values != value:
                changes[option] = values
    advanced_config = options.get("advanced_config")
    if advanced_config is not None:
        _check_mapping("advanced_config", advanced_config)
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
    configurations: list[Any] = []

    if not options.get("no_default_config"):
        default_options_data = read_text("guessit.config", "options.json")
        default_options = json.loads(default_options_data)
        configurations.append(default_options)

    config_files: list[str] = []

    if not options.get("no_user_config"):
        home_directory = os.path.expanduser("~")
        cwd = os.getcwd()
        yaml_supported = False
        try:
            import yaml  # noqa: F401

            yaml_supported = True
        except ImportError:
            pass

        config_file_locations = get_options_file_locations(home_directory, cwd, yaml_supported)
        config_files = [f for f in config_file_locations if os.path.exists(f)]

    custom_config_files = options.get("config")
    if custom_config_files:
        config_files = [*config_files, *custom_config_files]

    for config_file in config_files:
        config_file_options = load_config_file(config_file)
        if config_file_options:
            configurations.append(normalize_options(config_file_options))

    config: dict[str, Any] = {}
    if configurations:
        config = merge_options(*configurations)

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
            for val in _as_iterable(option, value):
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
        with open(filepath, encoding="utf-8") as config_file_data:
            return json.load(config_file_data)
    if filepath.endswith((".yaml", ".yml")):
        try:
            import yaml

            with open(filepath, encoding="utf-8") as config_file_data:
                return yaml.load(config_file_data, yaml.SafeLoader)
        except ImportError as err:  # pragma: no cover
            raise ConfigurationException(
                "Configuration file extension is not supported. "
                f'PyYAML should be installed to support "{filepath}" file'
            ) from err

    try:
        # Try to load input as JSON
        return json.loads(filepath)
    except Exception:
        pass

    raise ConfigurationException(f'Configuration file extension is not supported for "{filepath}" file.')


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
