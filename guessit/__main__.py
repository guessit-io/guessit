#!/usr/bin/env python
"""
Entry point module
"""

from __future__ import annotations

# pragma: no cover
import json
import logging
import sys
import warnings
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

from rebulk.__version__ import __version__ as __rebulk_version__

from guessit import api
from guessit.__version__ import __version__
from guessit.jsonutils import GuessitEncoder
from guessit.options import (
    INSTALL_YAML,
    ConfigurationException,
    argument_parser,
    is_yaml_supported,
    load_config,
    merge_options,
    parse_options,
    read_file,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

_INFORMATION_FLAGS = ("properties", "values", "schema", "json_schema")


def _output_format(options: Mapping[str, Any]) -> str | None:
    if options.get("json"):
        return "json"
    if options.get("yaml"):
        return "yaml"
    return None


def guess_filename(filename: str, options: dict[str, Any], explicit_start: bool = False) -> None:
    """
    Guess a single filename using given options
    :param filename: filename to parse
    :type filename: str
    :param options:
    :type options: dict
    :param explicit_start: whether a YAML guess starts with a document marker
    :type explicit_start: bool
    :return:
    :rtype:
    """
    show_property = options.get("show_property")
    output_format = _output_format(options)
    if not output_format and not show_property:
        _print_text(f"For: {filename}")

    guess = api.guessit(filename, options)

    if show_property:
        if output_format == "json":
            _print_json(guess.get(show_property))
        elif output_format == "yaml":
            # The marker keeps the values of several names apart.
            print(_dump_yaml(guess.get(show_property), explicit_start=True), end="")
        else:
            _print_text(str(guess.get(show_property, "")))
    elif output_format == "json":
        _print_json(guess)
    elif output_format == "yaml":
        if explicit_start:
            print("---")
        _print_yaml_guess(filename, guess)
    else:
        _print_text("GuessIt found: " + json.dumps(guess, cls=GuessitEncoder, indent=4, ensure_ascii=False))


def _print_text(text: str) -> None:
    """
    Print text for a human, escaping what stdout cannot encode
    """
    encoding = getattr(sys.stdout, "encoding", None)
    if encoding:
        try:
            text.encode(encoding, sys.stdout.errors or "strict")
        except UnicodeEncodeError:
            text = text.encode(encoding, "backslashreplace").decode(encoding)
    print(text)


def _print_json(data: Any, indent: int | None = None) -> None:
    text = json.dumps(data, cls=GuessitEncoder, indent=indent, ensure_ascii=False)
    if not _survives_stdout(text):
        text = json.dumps(data, cls=GuessitEncoder, indent=indent)
    print(text)


def _dump_yaml(data: Any, **kwargs: Any) -> str:
    import yaml

    from guessit import yamlutils

    def dump(allow_unicode: bool) -> str:
        text: str = yaml.dump(
            data, Dumper=yamlutils.CustomDumper, default_flow_style=False, allow_unicode=allow_unicode, **kwargs
        )
        return text

    text = dump(allow_unicode=True)
    return text if _survives_stdout(text) else dump(allow_unicode=False)


def _print_yaml_guess(filename: str, guess: Mapping[str, Any]) -> None:
    """
    Print a guess under its filename, as an explicit "? name" key
    """
    text = _dump_yaml({filename: OrderedDict(guess)})
    # PyYAML writes a long name as an explicit key by itself.
    if guess and not text.startswith("? "):
        key, _, value = text.partition("\n")
        text = f"? {key[:-1]}\n:{value[1:]}"
    print(text, end="")


def _survives_stdout(text: str) -> bool:
    """
    Whether text is read back unchanged from stdout

    Some encodings, such as cp932, write a character as another one without any error.
    """
    encoding = getattr(sys.stdout, "encoding", None)
    if not encoding:
        return True
    try:
        return text.encode(encoding).decode(encoding) == text
    except UnicodeError:
        return False


def display_properties(options: dict[str, Any], explicit_start: bool = False) -> None:
    """
    Display properties
    """
    properties = api.properties(options)
    output_format = _output_format(options)

    if output_format == "json":
        _print_json(properties if options.get("values") else list(properties))
    elif output_format == "yaml":
        print(_dump_yaml(properties if options.get("values") else list(properties), explicit_start=explicit_start))
    else:
        print("GuessIt properties:")

        properties_list = sorted(properties.keys())
        for property_name in properties_list:
            property_values = properties.get(property_name)
            _print_text(2 * " " + f"[+] {property_name}")
            if property_values and options.get("values"):
                for property_value in property_values:
                    _print_text(4 * " " + f"[!] {property_value}")


def display_schema(options: dict[str, Any], explicit_start: bool = False) -> None:
    """
    Display the property schema or its JSON Schema for the effective configuration.
    """
    data = api.json_schema(options) if options.get("json_schema") else api.schema(options)
    output_format = _output_format(options)

    if output_format == "yaml":
        print(_dump_yaml(data, explicit_start=explicit_start))
    else:
        _print_json(data, indent=None if output_format == "json" else 2)


def display_version() -> None:
    """
    Display the versions of guessit and rebulk
    """
    print("+-------------------------------------------------------+")
    print("+                   GuessIt " + __version__ + (28 - len(__version__)) * " " + "+")
    print("+-------------------------------------------------------+")
    print("+                   Rebulk " + __rebulk_version__ + (29 - len(__rebulk_version__)) * " " + "+")
    print("+-------------------------------------------------------+")
    print("|      Please report any bug or feature request at      |")
    print("|     https://github.com/guessit-io/guessit/issues.     |")
    print("+-------------------------------------------------------+")


def main(args: list[str] | None = None) -> None:
    """
    Main function for entry point

    Exits with code 2 for a mistake of the caller, and with code 1 when a name could not be guessed.
    """
    with warnings.catch_warnings():
        warnings.showwarning = _show_warning
        try:
            succeeded = _run(args)
        except (ConfigurationException, Warning) as err:
            argument_parser.exit(2, _error_line(err))
    if not succeeded:
        sys.exit(1)


def _error_line(error: Any) -> str:
    message = " ".join(line.strip() for line in str(error).splitlines())
    return f"{argument_parser.prog}: error: {message}\n"


def _show_warning(message: Warning | str, *_args: Any, **_kwargs: Any) -> None:
    print(f"{argument_parser.prog}: warning: {message}", file=sys.stderr)


def _read_filenames(options: dict[str, Any]) -> list[str]:
    filenames: list[str] = list(options.get("filename") or [])
    input_file = options.get("input_file")
    if input_file:
        if not isinstance(input_file, str):
            raise ConfigurationException(f"Option input_file takes a string, not {input_file!r}")
        filenames.extend(line.strip() for line in read_file(input_file, "Input file").split("\n"))
    return [filename for filename in filenames if filename]


def _writes_yaml(filenames: list[str], options: dict[str, Any]) -> bool:
    if _output_format(options) != "yaml":
        return False
    lists_info = any(options.get(flag) for flag in _INFORMATION_FLAGS)
    return bool(lists_info or (filenames and not options.get("show_property")))


def _prints_yaml_documents(filenames: list[str], options: dict[str, Any], given_options: dict[str, Any]) -> bool:
    """
    Whether more than one of a property list, a schema and guesses is printed as YAML
    """
    if _output_format(options) != "yaml":
        return False
    parts = (
        options.get("properties") or options.get("values"),
        options.get("schema") or options.get("json_schema"),
        filenames and (given_options.get("yaml") or not options.get("show_property")),
    )
    return sum(map(bool, parts)) > 1


def _guess_filenames(
    filenames: list[str], options: dict[str, Any], given_options: dict[str, Any], explicit_start: bool = False
) -> bool:
    """
    Guess each name, reporting on stderr those that fail
    :return: whether every name was guessed
    """
    if options.get("show_property"):
        # A format set by a configuration file is for whole guesses: scripts read the plain value.
        options = {**options, "json": given_options.get("json"), "yaml": given_options.get("yaml")}
    succeeded = True
    for filename in filenames:
        try:
            guess_filename(filename, options, explicit_start)
            # The guesses of all names are a single YAML document.
            explicit_start = False
        except api.GuessitException as err:
            succeeded = False
            print(api.GuessitException(filename, given_options, err.__cause__), file=sys.stderr)
    return succeeded


def _run(args: list[str] | None = None) -> bool:
    """
    Run the command line, letting ConfigurationException out
    :return: whether every name was guessed
    """
    options = parse_options() if args is None else parse_options(args)  # pragma: no cover
    if options.get("version"):
        display_version()
        return True

    given_options = {name: value for name, value in options.items() if value and name != "filename"}

    config = load_config(options)
    options = merge_options(config, options)
    if _output_format(given_options):
        # A format given on the command line replaces any configured one.
        options = {**options, "json": bool(given_options.get("json")), "yaml": bool(given_options.get("yaml"))}

    if options.get("verbose"):
        logging.basicConfig(stream=sys.stderr, format="%(message)s")
        logging.getLogger().setLevel(logging.DEBUG)

    filenames = _read_filenames(options)
    if (given_options.get("yaml") or _writes_yaml(filenames, options)) and not is_yaml_supported():
        raise ConfigurationException(f"--yaml is not available: {INSTALL_YAML}")

    if not filenames and not any(options.get(flag) for flag in _INFORMATION_FLAGS):
        argument_parser.print_usage(sys.stderr)
        raise ConfigurationException("nothing to guess: give a filename or a non-empty --input-file, or see --help")
    if filenames:
        # Refuses invalid options before anything is printed.
        api.configure(options)

    explicit_start = _prints_yaml_documents(filenames, options, given_options)
    if options.get("properties") or options.get("values"):
        display_properties(options, explicit_start)

    if options.get("schema") or options.get("json_schema"):
        display_schema(options, explicit_start)

    return _guess_filenames(filenames, options, given_options, explicit_start)


if __name__ == "__main__":  # pragma: no cover
    main()
