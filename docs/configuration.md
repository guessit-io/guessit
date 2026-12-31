---
description: "GuessIt configuration files: where they are loaded from, how they are merged, and how to override the advanced configuration (word lists, tags)."
---

# Configuration files

Guessit supports configuration through configuration files.

Default configuration file is bundled inside guessit package from
[config/options.json][] file.

It is possible to disable the default configuration with
`--no-default-config` option, but you have then to provide a full
configuration file based on the default one.

Configuration files are loaded from the following paths:

> -   `~/.guessit/options.(json|yml|yaml)`
> -   `~/.config/guessit/options.(json|yml|yaml)`
> -   `guessit.options.(json|yml|yaml)` in the current working directory

These files are read for the command line and for calls to `guessit()` alike.
A configuration file changes what guessit detects, so only keep one you
trust in those places, the current directory included.

YAML files need PyYAML, which `pip install "guessit[yaml]"` installs. Without it,
a YAML file of those places is ignored with a warning, and one given with
`-c`/`--config` is refused.

A configuration file that cannot be read, is not valid JSON or YAML, or holds an
option of the wrong kind raises `ConfigurationException`, whose message names the
file. An unknown `type` or property name raises it too, but is looked for once
everything is merged: the message names the option only.

It is also possible to disable those user configuration files with
`--no-user-config` option.

Additional configuration files can be included using the `-c`/`--config`
option, which also takes a configuration written as a JSON string.

As many configuration files can be involved, they are deeply merged to
keep all values inside the effective configuration. The options passed
programmatically to `guessit()` are merged last, on top of the files.

# Merging and overriding values

Merging keeps values from every source rather than replacing them:

> -   scalar values (string, number, boolean) are replaced by the later source;
> -   list values are concatenated (the later values are appended to the
>     existing ones, skipping duplicates), a dict given for a list being one
>     more value;
> -   dict values are deeply merged, key by key.

Because lists are concatenated, you cannot override a list option (such as
`allowed_countries` or `allowed_languages`) simply by providing a new list:
your values are added to the defaults instead of replacing them.

```python
>>> from guessit import guessit
>>> guessit('SS-GB.S01E01.1080p.x265-MeGusta.mkv', {'allowed_countries': []})['country']
<Country [GB]>

```

To drop the inherited value before merging, use the `pristine` option. Set it
to `True` to reset the whole configuration, or to a list of option names to
reset only those:

```python
>>> guessit('SS-GB.S01E01.1080p.x265-MeGusta.mkv',
...         {'pristine': ['allowed_countries'], 'allowed_countries': []})['title']
'SS-GB'

```

`pristine` is applied per source, resetting the matching options accumulated
from the previous sources before the current one is merged in. It is available
in configuration files and in the programmatic options, but not as a
command-line flag.

# Advanced configuration

Configuration files contains all options available through the command
line, but also an additional one named `advanced_config`.

This advanced configuration contains all internal parameters and they
are exposed to help you tweaking guessit to better fit your needs.

If no `advanced_config` is declared through all effective configuration
files, the default one will be used even when `--no-default-config` is
used. When one is declared, the sections `container`, `episodes`, `numerals`,
`other`, `screen_size`, `source`, `title`, `video_codec` and `year` are completed from the default
ones: a section or a key which is missing, or null, has its default value. A key
given empty stays empty, and an empty section (`{}`) empties each of its lists and
mappings.

We're willing to keep it backwards compatible, but in order to enhance
Guessit, these parameters might change without prior notice.

## What you can tune

`advanced_config` is a nested dict, grouped by property. The complete set of
keys and default values lives in [config/options.json][]; the sections you are
most likely to tweak are:

> -   `common_words` — short words ignored as noise anywhere in the name.
> -   `episodes` — season/episode/disc markers and ranges, including the per-language
>     keywords behind the [supported languages](languages.md), `episode_details` and
>     `episode_format`; the number that ends the title of a fansub release stays in it
>     after one of the `title_number_words` (`[Group] Title Part 2`), and before or after one of the
>     `whole_release_words` (`[Group] Title 2 [Batch]`, `[Group] Title Movie 2`).
> -   `numerals` — the numbers written in words and in CJK numerals.
> -   `other` — the values of `other`, the image keywords (`art`) and the markers of the
>     opening and ending credits.
> -   `language` — synonyms, prefixes and suffixes for spoken/subtitle language tags. The key of a
>     synonym is an ISO 639-3 code in lowercase, with or without a country (`fra`, `por_BR`).
> -   `country` — synonyms of the countries, by ISO 3166-1 alpha-2 code in uppercase (`GB`).
> -   `title` — `articles` and `title_stop_words` used when isolating the title,
>     `bracket_tags` the words that are never the title of a name whose parts are all in
>     brackets (`[Title][END]`), `leading_title_words` the tags that are the title of a name
>     that has no other one (`Cam.2018.mkv`).
> -   `streaming_service` — mapping of each service name to the tags that trigger it.
> -   `video_codec` — the names of the video codecs, profiles, APIs and color depths.
> -   `source` — the names of the sources, and the rip words that come with them.
> -   `release_group` — `forbidden_names` and `ignored_seps` when isolating the group.
> -   `screen_size` — `frame_rates`, the interlaced/progressive tags,
>     `bare_after_year` and the `min_ar`/`max_ar` aspect-ratio bounds.
> -   `website` — `safe_tlds`, `safe_subdomains` and prefixes used to detect a website.

## Overriding advanced values

`advanced_config` follows the same [merge rules](#merging-and-overriding-values)
as the rest of the configuration: nested dicts are deep-merged, and lists are
concatenated. A value the rules cannot be built from raises `ConfigurationException`.

Adding to a mapping (deep-merge) — register a streaming service:

```python
>>> from guessit import guessit
>>> options = {'advanced_config': {'streaming_service': {'MyTV': ['mytv']}}}
>>> guessit('Show.S01E01.MYTV.WEB-DL.mkv', options)['streaming_service']
'MyTV'

```

Adding a video codec — each value is given the words that stand for it, a plain
string or, after `re:`, a regular expression whose `-` matches any separator:

```python
>>> options = {'advanced_config': {'video_codec': {'video_codec': {'ProRes': ['re:Pro-?Res', 'APCN']}}}}
>>> guessit('Movie.2020.1080p.Pro.Res-GRP.mkv', options)['video_codec']
'ProRes'

```

The words given to a value that guessit already knows join its own. A word that
needs options is a mapping, `{'string': ...}` or `{'regex': ...}`, alone or in the
list. The other vocabularies of this section, `video_profile`, `video_api` and
`color_depth`, have the same form.

Adding episode details — `episode_details` and `episode_format`, in `episodes`, have
the same form:

```python
>>> options = {'advanced_config': {'episodes': {'episode_details': {'Recap': 'Recap'}}}}
>>> guessit('Show.S01E02.Recap.720p.mkv', options)['episode_details']
'Recap'

```

Adding a number word — `words` gives each number the words that stand for it, which
season, episode and part numbers accept. They are plain words, not regular
expressions. A word that is also a Roman numeral, like `dix`, is read as the word.
`cjk` does the same for the numerals from 0 to 10, which make the numbers up to 99:

```python
>>> options = {'advanced_config': {'numerals': {'words': {'1': 'eins', '2': ['zwei', 'zwo']}}}}
>>> guessit('Show.Staffel.Zwei.mkv', options)['season']
2

```

Adding a source — `rip_suffix` and `rip_prefix` tell whether `Rip` comes after or
before the word: `optional`, `required`, or never when they are left out:

```python
>>> options = {'advanced_config': {'source': {'source': {'Betamax': {'string': 'Betamax', 'rip_suffix': 'optional'}}}}}
>>> guessit('Movie.1985.Betamax.x264-GRP.mkv', options)['source']
'Betamax'
>>> guess = guessit('Movie.1985.BetamaxRip.x264-GRP.mkv', options)
>>> guess['source'], guess['other']
('Betamax', 'Rip')

```

An entry takes one of the two: when `Rip` can come on either side, give a list of
two entries. The whole pattern is the source, unless it holds a group named `source`. Any other
group has to be a named or a non-capturing one, `(?:...)`.

Overriding an entry — drop the default one with `pristine`, in the mapping that
holds it:

```python
>>> options = {'advanced_config': {'source': {'source': {'pristine': ['Camera'], 'Camera': 'CAMERA'}}}}
>>> 'source' in guessit('Movie.2020.CAM.x264-GRP.mkv', options)
False
>>> guessit('Movie.2020.Camera.x264-GRP.mkv', options)['source']
'Camera'

```

Adding to a list (concatenation) — stop a token from being read as the release group:

```python
>>> options = {'advanced_config': {'release_group': {'forbidden_names': ['mygroup']}}}
>>> 'release_group' in guessit('Show.S01E01.x264-mygroup.mkv', options)
False

```

Adding a marker of the opening or ending credits — `creditless_opening`,
`creditless_ending`, `opening_credits`, `ending_credits` and `opening_ending_credits`,
in `other`, are lists of regular expressions. The last three are matched in the case
they are written in, or the name "Ed" would be a marker:

```python
>>> options = {'advanced_config': {'other': {'creditless_opening': ['textless-?op']}}}
>>> guessit('[Grp] Show - Textless OP2 [1080p].mkv', options)['other']
['Opening Credits', 'Creditless']

```

The words and the markers of `episodes` are regular expressions too: `season_extras_words` come right
after a season (`S01Extras`), and `season_episode_words` before a season and an episode
written as one number (`Cap.102`). In any of these lists, a group has to be a
non-capturing one, `(?:...)`.

To replace a default list instead of appending to it, reset it first with the
`pristine` option, exactly as for top-level options. To
have none, give it empty as well:

```python
>>> options = {'advanced_config': {'title': {'pristine': ['articles'], 'articles': []}}}
>>> guessit('The.Collector.S01E02.mkv', options)['title']
'The'

```

## Validators, formatters and conflict solvers

A pattern entry can carry a `validator`, a `formatter` or a `conflict_solver`.
Its value is the name of a function guessit provides; a configuration cannot
hold code. An unknown name, a `lambda`, an `eval:` expression or the import of
another module raises `ConfigurationException`.

| Option | Names |
|---|---|
| `validator` | `seps_before`, `seps_after`, `seps_surround`, `between_1_and_99` |
| `formatter` | `cleanup`, `strip`, `raw_cleanup`, `reorder_title` |
| `conflict_solver` | `other_if_audio_codec`, `other_unless_strong_audio_channels`, `match_over_video_codec_or_strong_episode`, `other_if_special_episode_details`, `other_if_other_or_release_group` |
| `callable` | `complete_words` |

```python
>>> options = {'advanced_config': {'edition': {'edition': {'Roadshow': {'string': 'roadshow', 'validator': 'seps_surround'}}}}}
>>> guessit('Movie.2020.Roadshow.1080p.mkv', options)['edition']
'Roadshow'

```

A name may be written with the `import:` prefix (`import:seps_surround`), as
earlier versions did. The `lambda` expressions the default configuration of
guessit 4.5.5 contained are still recognised, so a configuration that copied
a default section keeps loading; any other expression has to be replaced by
one of the names above.

  [config/options.json]: https://github.com/guessit-io/guessit/blob/main/guessit/config/options.json/
