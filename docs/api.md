---
description: "How to use GuessIt from the command line and from Python: guessit(), GuessItApi, properties(), schema(), json_schema() and the full options reference."
---

# API and options

GuessIt can be used from the command line or as a Python library. Both accept
the same set of options — on the command line as flags, in Python as a dict (or
a CLI-style string).

## Command line

```bash
$ guessit "Treme.1x03.Right.Place,.Wrong.Time.HDTV.XviD-NoTV.avi"
```

Useful flags:

- `--json` / `-j`, `--yaml` / `-y` — structured output. `--yaml` needs PyYAML:
  `pip install "guessit[yaml]"`.
- `--advanced` / `-a` — include each match's raw span and position.
- `--show-property <name>` / `-P` — print a single property value, as JSON or
  YAML when `--json` or `--yaml` is given on the command line: `null` when the
  property is not found.
- `--input-file <path>` / `-f` — read filenames from a UTF-8 text file, with or
  without a byte order mark.
- `--verbose` / `-v` — print debug output on stderr.
- `--version` — print the version, without guessing anything.
- `--properties` / `-p`, `--values` / `-V` — list what GuessIt can detect (see
  [Discovering properties and values](#discovering-properties-and-values)).
- `--schema`, `--json-schema` — print the property schema, or its
  [JSON Schema](https://json-schema.org/) (draft-07), for the effective
  configuration. Both honour `--json` / `--yaml` and reflect `--config`.

Run `guessit --help` for the complete list.

`--json` prints one document per line, one for each name. `--yaml` prints a mapping
of each name to its guess, or one document per name with `--show-property`. A property
list, a schema and guesses printed by the same `--yaml` command are separate documents,
each after a `---` line. Logs, warnings and errors go to stderr.

A language or a country is written as its name in JSON (`French`, `France`), and as
its code in YAML (`fr`, `FR`). `--show-property` without a format gives the code of a
single language: use it with `--json` or `--yaml` to read several. A name leaves out what
a code can add: `pt-BR` is `Portuguese` in JSON.

Characters that the encoding of stdout does not have are escaped in JSON and YAML, which
hold the same values once parsed. The other formats escape them too, unless stdout has an
error handler that replaces them.

The exit code tells what happened, and the reason is written on stderr:

| Code | Meaning |
| ---- | ------- |
| 0    | every name was guessed, or the information asked was printed |
| 1    | at least one name could not be guessed; the others were |
| 2    | a mistake in the command: an invalid option, a configuration or input file that is missing or malformed, PyYAML missing for `--yaml`, or nothing to guess |

## Python API

### `guessit(string, options=None)`

Parse a filename or release name and return a `MatchesDict` — an ordered dict of
the detected properties:

```python
>>> from guessit import guessit
>>> guessit('Treme.1x03.Right.Place,.Wrong.Time.HDTV.XviD-NoTV.avi')
MatchesDict({'title': 'Treme', 'season': 1, 'episode': 3, 'episode_title': 'Right Place, Wrong Time', 'source': 'HDTV', 'video_codec': 'Xvid', 'release_group': 'NoTV', 'container': 'avi', 'mimetype': 'video/x-msvideo', 'type': 'episode'})

```

A property whose value is a list keeps every match; `enforce_list` (below) forces
every property to a list for uniform handling.

An accented letter can be stored as one character (Unicode NFC) or as a letter
followed by its accent (NFD), as some macOS tools write file names. Both give the
same guess, whose values are in NFC: to look for a title inside your own name, put
that name in NFC first. The positions of the matches, given with `advanced`, are
those in the name in NFC, which is the `input_string` of each match.

```python
>>> import unicodedata
>>> name = unicodedata.normalize('NFD', 'Amélie.2001.Français.mkv')
>>> guess = guessit(name)
>>> guess['title'], guess['language']
('Amélie', <Language [fr]>)
>>> guess['title'] in name, guess['title'] in unicodedata.normalize('NFC', name)
(False, True)
>>> guessit(name, {'advanced': True})['title'].input_string
'Amélie.2001.Français.mkv'

```

The values of `expected_title`, `expected_group` and `advanced_config` match in either
form too. In a regular expression, an accented letter is one character, however it is
written: `é?` is an optional `é`, and `[eé]` an `e` with or without its accent. The path
of a configuration file is used as given.

The name can have any length, and a long one crafted for it can take many seconds
to parse. Bound the length of names that come from an untrusted source before
parsing them: most filesystems limit a file name to 255 bytes.

### Passing options

The second argument accepts either a dict or a command-line-style string. These
are equivalent:

```python
guessit('Movie.2020.1080p.mkv', {'type': 'movie', 'excludes': ['screen_size']})
guessit('Movie.2020.1080p.mkv', '--type movie --excludes screen_size')
```

Options coming from configuration files are merged with the ones passed here;
see [Configuration](configuration.md) for the merge rules and the `pristine`
override.

An option that takes several values also accepts a single string, as one value:
`{'expected_title': 'The 100'}` is `{'expected_title': ['The 100']}`. An empty
string is no value.

A mistake in the options raises `guessit.ConfigurationException`, whose message
names the option and the value: an unknown flag, a `type` other than `movie` or
`episode`, a value of the wrong kind, or a property name that
[`properties()`](#discovering-properties-and-values) does not list. `--help` is for the command
line only, and is an unknown flag here. A configuration file that is missing or
malformed raises it too, and the message names the file. The command line prints
the message on one line and exits with code 2.

```python
>>> guessit('Movie.2020.1080p.mkv', {'excludes': ['sesaon']})
Traceback (most recent call last):
    ...
guessit.options.ConfigurationException: Option excludes names an unknown property: 'sesaon'

```

A name in bytes that is not ASCII raises `ValueError`. Any other failure raises
`guessit.GuessitException`: an internal error, whose message is a report to send with
[an issue](https://github.com/guessit-io/guessit/issues).

### `GuessItApi`

`guessit()` delegates to a shared default instance. Building your own instance
lets you parse many names while reusing the compiled configuration. An instance
keeps the merged options of the last 16 option sets it was called with, so
alternating between a few option sets (for example a `type` hint per name) costs
nothing after the first call of each. Option sets with a different
`advanced_config` each need their own rules, and only the last 2 are kept.
Calls from several threads each use their own options.

The two limits are the `configured_cache_size` and `rule_set_cache_size`
attributes; setting either to 0 disables the cache. `reset()` empties it, along
with the loaded configuration.

```python
from guessit import GuessItApi

api = GuessItApi()
options = {'expected_title': ['The 100']}
api.guessit('The 100', options)
api.guessit('The 100 S01E01', options)  # reuses the cached configuration
```

### Discovering properties and values

Several mechanisms expose what GuessIt can emit:

- `properties(options=None)` — a dict mapping every property to the list of
  values it can produce. A free-form property has `[None]`. `None` can also come with
  known values, as for `screen_size`, which accepts others than those listed.
- `schema(options=None)` — a mapping of each property to its type, cardinality
  and (for closed vocabularies) allowed values. Without options, it describes the
  default configuration and reads no configuration file; with options, even an empty
  dict, it describes the effective configuration.
- `json_schema(options=None)` — the same information as a
  [JSON Schema](https://json-schema.org/) (draft-07), for the same configuration.
- `guessit.GUESSIT_SCHEMA` — **deprecated** (removed in a future major release;
  use `schema()`): the frozen schema for the default configuration, i.e. what
  `schema()` returns with no options. `guessit/data/output-schema.json` is its
  JSON Schema counterpart.
- On the command line, `guessit -p` lists the properties, `guessit -V` lists
  their possible values, and `guessit --schema` / `guessit --json-schema` print
  the two schema forms.

For example:

```python
>>> from guessit import properties
>>> 'Blu-ray' in properties()['source']
True

```

`schema()` and `json_schema()` are **configuration-aware**: the closed-vocabulary enums
hold the default values plus those of the effective configuration, so a custom
`advanced_config` value shows up in the returned schema. A property to which your
configuration adds a pattern without a fixed value has no enum, as it can take any value.
The type of a property never changes, so a pattern must give values of that type.
A property accepts one value or a list of values (`array` and `scalar` are both true),
unless guessit only ever gives a single value for it, as for `type` or `date`. With the
`enforce_list` option, every property accepts a list only. The schema does not describe
the match objects of the `advanced` option.
`schema({})` describes the configuration in use: your configuration files are read.
`schema()`, without options, always describes the default one:

```python
>>> from guessit import schema
>>> options = {'advanced_config': {'streaming_service': {'MyOwnTV': 'myowntv'}}}
>>> 'MyOwnTV' in schema(options)['streaming_service']['enum']
True
>>> 'MyOwnTV' in schema()['streaming_service']['enum']
False

```

`properties()`, `schema()`, `json_schema()` and `suggested_expected()` are all
exported from the top-level `guessit` package and are also available as methods on
`GuessItApi`. The `GUESSIT_SCHEMA` constant remains exported for backward
compatibility but is deprecated in favour of `schema()`.

### `suggested_expected(titles, options=None)`

Given an iterable of known titles, return the subset that GuessIt would
mis-parse into extra properties — good candidates to feed back as
`expected_title`. The titles are parsed with `options`, the same as those of
`guessit()`:

```python
>>> from guessit import suggested_expected
>>> suggested_expected(['OSS 117', 'The 100', 'Normal Movie Title'])
['The 100']

```

Here `The 100` is otherwise read as season 1 / episode 0; declaring it as an
expected title fixes the guess:

```python
guessit('The 100', {'expected_title': ['The 100']})
# -> title 'The 100', type 'movie'
```

## Options reference

Command-line flags map to dict keys by replacing `-` with `_` (e.g.
`--allowed-languages` → `allowed_languages`). Options that take several values
can be repeated on the command line and are lists in the dict form.

### Naming

- **`type`** (`-t`) — force the file type, `movie` or `episode`, instead of
  guessing it.
- **`name_only`** (`-n`) — treat the whole string as a name, so `/` and `\` are
  ordinary separators rather than path boundaries.
- **`date_year_first`** (`-Y`) / **`date_day_first`** (`-D`) — disambiguate a
  short date by fixing whether the leading digits are the year or the day.
- **`episode_prefer_number`** (`-E`) — parse `serie.213.avi` as episode 213
  rather than season 2 / episode 13.
- **`expected_title`** (`-T`) — titles that must be parsed verbatim, protecting
  titles that would otherwise be split into properties (see
  [`suggested_expected`](#suggested_expectedtitles-optionsnone)).
- **`expected_group`** (`-G`) — release-group names to always recognise.

    In both `expected_title` and `expected_group`, a value starting with `re:` is
    not taken literally: the rest of it is a case-insensitive regular expression,
    in which a space or a `-` also matches the usual separators. This applies
    inside brackets too, so a range such as `[0-9]` cannot be used: write `\d`
    instead. To expect a value that itself starts with `re:`, write it as an
    expression, for example `re:re:zero` for the title `Re:Zero`. An invalid
    expression raises `ConfigurationException`. These expressions are run as
    given, so they must come from a trusted source.
- **`allowed_languages`** (`-L`) / **`allowed_countries`** (`-C`) — languages /
  countries to recognise. They are added to the default ones; to replace those, use
  `pristine` in a configuration file (see
  [Languages](languages.md#allowed-languages-and-countries)).
- **`includes`** / **`excludes`** — restrict detection to, or skip, the named
  properties (see [Including and excluding properties](#including-and-excluding-properties)).

### Including and excluding properties

The result never holds a property that `excludes` names, nor, when `includes` is
given, one it does not name:

```python
>>> dict(guessit('Movie.2020.tmdbid-1234.mkv', {'includes': ['tmdb_id']}))
{'tmdb_id': 1234}

```

The text of a property that is not detected goes back to the others: a title can
take it.

Some properties are read together or deduced from one another. Include them
together, as one alone gives nothing or can read the wrong number:

```python
>>> dict(guessit('Show.S02E05.mkv', {'includes': ['episode']}))
{}
>>> dict(guessit('Show.S02E05.mkv', {'includes': ['season', 'episode']}))
{'season': 2, 'episode': 5}

```

| To get | Also include |
| --- | --- |
| `season`, `episode` | each other, when one marker holds both (`S02E05`, `2x05`) |
| `year` | `season` and `episode`, when the season stands for it (`S2020E05`) |
| `disc` | `season` and `episode` (`S01D02`) |
| `absolute_episode` | `episode`, and `season` when one marker holds both |
| `episode_count`, `season_count` | `episode` or `season`, the one that is counted |
| `version` | the `episode` or the `other` it is glued to (`E05v2`, `ED2v2`), with what that one needs |
| `credits_number` | `other` |
| `bonus_title`, `film_title` | `bonus`, `film` |
| `alternative_title` | `title` |
| `aspect_ratio` | `screen_size` |
| `frame_rate` | `screen_size`, when glued to it (`1080p25`) |
| `video_profile`, `color_depth` | `video_codec`, when read next to it (`h265-HP`, `hevc10`) |
| `audio_profile` | `audio_codec` |
| `audio_codec`, `audio_channels` | each other, when glued (`DD5.1`) |
| `video_bit_rate` | `audio_bit_rate`, the `source`, `screen_size` or `video_codec` before it (`1080p.20Mbps`) and the `audio_codec` that can follow |
| `streaming_service` | the `source` next to it (`NF.WEBRip`) |
| `other` | `source`, when the source holds it (`DVDRip`); `title` and `container` for an artwork (`poster.jpg`) |

The table gives the usual cases. More generally, a value glued to another one may
need it (`WEB-DLx264`), and a few words only count next to a detected property:
`PROPER` gives a `proper_count` with `year` included in `Movie.2020.PROPER.mkv`,
while `REPACK` does alone. `episode_title` and `release_group` are found by their
position, and `type` is deduced from the other properties. When in doubt, exclude
what you do not want rather than including what you want.

An excluded property takes with it those that can only be read or deduced from it, and
leaves its text to the others: without `audio_channels`, `5.1x2` is read as `1x2`.

### Output shaping

- **`single_value`** (`-s`) — keep only the first value found for each property.
- **`enforce_list`** (`-l`) — wrap every value in a list, even single ones.
- **`output_input_string`** (`-i`) — add the original `input_string` to the
  result, exactly as given.

### Configuration

- **`config`** (`-c`), **`no_user_config`**, **`no_default_config`** — control
  which configuration files are loaded. `config` also takes a configuration written as
  a JSON string. See [Configuration](configuration.md).
