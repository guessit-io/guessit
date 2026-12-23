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
from typing import Any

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


def guess_filename(filename: str, options: dict[str, Any]) -> None:
    """
    Guess a single filename using given options
    :param filename: filename to parse
    :type filename: str
    :param options:
    :type options: dict
    :return:
    :rtype:
    """
    if not options.get("yaml") and not options.get("json") and not options.get("show_property"):
        print(f"For: {filename}")

    guess = api.guessit(filename, options)

    show_property = options.get("show_property")
    if show_property:
        print(guess.get(show_property, ""))
        return

    if options.get("json"):
        print(json.dumps(guess, cls=GuessitEncoder, ensure_ascii=False))
    elif options.get("yaml"):
        import yaml

        from guessit import yamlutils

        ystr = yaml.dump(
            {filename: OrderedDict(guess)}, Dumper=yamlutils.CustomDumper, default_flow_style=False, allow_unicode=True
        )
        # PyYAML writes a long name as an explicit "? name" key instead of "name:", and its next
        # lines are not the simple key's value block: print that output as is instead of reshaping it.
        explicit_key = ystr.startswith("? ")
        for i, yline in enumerate(ystr.splitlines()):
            if explicit_key:
                print(yline)
            elif i == 0:
                print("? " + yline[:-1])
            elif i == 1:
                print(":" + yline[1:])
            else:
                print(yline)
    else:
        print("GuessIt found:", json.dumps(guess, cls=GuessitEncoder, indent=4, ensure_ascii=False))


def display_properties(options: dict[str, Any]) -> None:
    """
    Display properties
    """
    properties = api.properties(options)

    if options.get("json"):
        if options.get("values"):
            print(json.dumps(properties, cls=GuessitEncoder, ensure_ascii=False))
        else:
            print(json.dumps(list(properties.keys()), cls=GuessitEncoder, ensure_ascii=False))
    elif options.get("yaml"):
        import yaml

        from guessit import yamlutils

        if options.get("values"):
            print(yaml.dump(properties, Dumper=yamlutils.CustomDumper, default_flow_style=False, allow_unicode=True))
        else:
            print(
                yaml.dump(
                    list(properties.keys()), Dumper=yamlutils.CustomDumper, default_flow_style=False, allow_unicode=True
                )
            )
    else:
        print("GuessIt properties:")

        properties_list = sorted(properties.keys())
        for property_name in properties_list:
            property_values = properties.get(property_name)
            print(2 * " " + f"[+] {property_name}")
            if property_values and options.get("values"):
                for property_value in property_values:
                    print(4 * " " + f"[!] {property_value}")


def display_schema(options: dict[str, Any]) -> None:
    """
    Display the property schema or its JSON Schema for the effective configuration.
    """
    data = api.json_schema(options) if options.get("json_schema") else api.schema(options)

    if options.get("yaml"):
        import yaml

        from guessit import yamlutils

        print(yaml.dump(data, Dumper=yamlutils.CustomDumper, default_flow_style=False, allow_unicode=True))
    else:
        indent = None if options.get("json") else 2
        print(json.dumps(data, cls=GuessitEncoder, indent=indent, ensure_ascii=False))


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
    if not options.get("yaml"):
        return False
    if options.get("schema") or options.get("json_schema"):
        return True
    if options.get("json"):
        return False
    lists_properties = options.get("properties") or options.get("values")
    return bool(lists_properties or (filenames and not options.get("show_property")))


def _guess_filenames(filenames: list[str], options: dict[str, Any], given_options: dict[str, Any]) -> bool:
    """
    Guess each name, reporting on stderr those that fail
    :return: whether every name was guessed
    """
    succeeded = True
    for filename in filenames:
        try:
            guess_filename(filename, options)
        except api.GuessitException as err:
            succeeded = False
            print(api.GuessitException(filename, given_options, err.__cause__), file=sys.stderr)
        except UnicodeEncodeError as err:
            succeeded = False
            sys.stderr.write(_error_line(f"{filename}: {err}"))
    return succeeded


def _run(args: list[str] | None = None) -> bool:
    """
    Run the command line, letting ConfigurationException out
    :return: whether every name was guessed
    """
    options = parse_options() if args is None else parse_options(args)  # pragma: no cover
    given_options = {name: value for name, value in options.items() if value and name != "filename"}

    config = load_config(options)
    options = merge_options(config, options)

    if options.get("verbose"):
        logging.basicConfig(stream=sys.stdout, format="%(message)s")
        logging.getLogger().setLevel(logging.DEBUG)

    filenames = _read_filenames(options)
    if (given_options.get("yaml") or _writes_yaml(filenames, options)) and not is_yaml_supported():
        raise ConfigurationException(f"--yaml is not available: {INSTALL_YAML}")

    information_flags = ("version", "properties", "values", "schema", "json_schema")
    if not filenames and not any(options.get(flag) for flag in information_flags):
        argument_parser.print_usage(sys.stderr)
        raise ConfigurationException("nothing to guess: give a filename or a non-empty --input-file, or see --help")
    if filenames:
        # Refuses invalid options before anything is printed.
        api.configure(options)

    if options.get("version"):
        print("+-------------------------------------------------------+")
        print("+                   GuessIt " + __version__ + (28 - len(__version__)) * " " + "+")
        print("+-------------------------------------------------------+")
        print("+                   Rebulk " + __rebulk_version__ + (29 - len(__rebulk_version__)) * " " + "+")
        print("+-------------------------------------------------------+")
        print("|      Please report any bug or feature request at      |")
        print("|     https://github.com/guessit-io/guessit/issues.     |")
        print("+-------------------------------------------------------+")

    if options.get("properties") or options.get("values"):
        display_properties(options)

    if options.get("schema") or options.get("json_schema"):
        display_schema(options)

    return _guess_filenames(filenames, options, given_options)


if __name__ == "__main__":  # pragma: no cover
    main()
