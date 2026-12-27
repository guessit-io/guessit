# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

GuessIt is a Python library that extracts metadata (title, season, episode, codec, release group, etc.) from video filenames using pattern matching. It uses the **Rebulk** library as its rule engine.

## Common Commands

This project uses **uv** for packaging, dependencies, and builds (PEP 621 `pyproject.toml` + `uv.lock`, hatchling backend). There is no `setup.py` or `requirements.txt`. Multi-version testing uses `tox` (with `tox-uv`, see `tox.ini`).

```bash
# Create the dev environment (virtualenv + dev/test dependencies, from uv.lock)
uv sync

# Run all tests (includes doctests)
uv run pytest

# Run a single test file
uv run pytest guessit/test/test_api.py

# Run a single test by name
uv run pytest -k test_default

# Run only the YAML-driven matcher tests
uv run pytest guessit/test/test_yml.py

# Run the opt-in cross-parser tests (excluded from the default run)
uv run pytest -m cross_parser
# Regenerate the cross-parser baseline after an intentional behaviour change (no network)
uv run python scripts/import_cross_parser_tests.py --baseline-only
# Re-import / refresh the cross-parser datasets + baseline (needs network; run rarely)
uv run python scripts/import_cross_parser_tests.py

# Lint (ruff, config in pyproject.toml [tool.ruff])
uv run ruff check guessit
# Auto-fix lint issues
uv run ruff check guessit --fix
# Format
uv run ruff format
# Type-check (mypy strict, config in pyproject.toml [tool.mypy])
uv run mypy

# Install the git hooks (pre-commit: ruff check + format + mypy; commit-msg: commitizen)
uv run pre-commit install
# Run all file hooks manually (what the CI `pre-commit` job runs)
uv run pre-commit run --all-files

# Run tests on a specific Python version
uv run --python 3.11 pytest
# Run the full multi-version test matrix locally (tox-uv)
uv run tox
# ... or a single environment
uv run tox -e py312
# ... or the suite on the `regex` module instead of the standard `re`
uv run tox -e py311-regex

# Run the suite on the lowest declared versions of the runtime dependencies (`uv sync` restores the locked ones)
uv pip compile pyproject.toml --upgrade --resolution lowest-direct --python-version 3.10 -o /tmp/lowest.txt
uv pip install -r /tmp/lowest.txt && uv run --no-sync pytest

# Build the sdist + wheel
uv build

# Regenerate the property schema (guessit/schema_generated.py + guessit/data/output-schema.json)
uv run python scripts/gen_schema.py

# CLI usage (use --json / --yaml for structured output)
uv run guessit "Treme.1x03.HDTV.XviD-NoTV.avi"
```

The pytest config lives in `pyproject.toml` (`[tool.pytest.ini_options]`) and enables `--doctest-modules` and `--doctest-glob='*.md'`, so docstring examples and those of `README.md` and `docs/*.md` are executed as part of the suite (the Markdown ones on Python 3.12+ only, see the root `conftest.py`) — keep them accurate when editing.

The suite never reads the user's configuration files: a session fixture of the root `conftest.py` gives it an empty home and current folder. `uv run pytest --cov=guessit` fails under the `fail_under` threshold of `[tool.coverage.report]`, so it is meant for whole runs.

## Architecture

### Rule Engine (Rebulk-based)

The core parsing is built on **Rebulk**, a declarative pattern matching library. Each media property (episodes, codec, language, etc.) has its own rule module under `guessit/rules/properties/`, exposing a factory function that takes a config dict and returns a configured `Rebulk` instance. All rules are composed together in `guessit/rules/__init__.py:rebulk_builder()`.

**Rule ordering matters.** `rebulk_builder()` registers properties in a deliberate sequence, and later rules can post-process or override earlier matches. Across
modules the order comes first from each rule's `priority`: use the bands named in
`guessit/rules/common/priorities.py`, and declare a `dependency` only on a rule of the same band. When adding a property, create a module under `rules/properties/`, then import and register it in `rebulk_builder()` at the right position. `rules/processors.py` and `rules/markers/` (path, groups) handle cross-cutting post-processing of the match set; `rules/common/` holds shared validators/formatters.

### API Layers

- **Public API** (`guessit/__init__.py`): `guessit()`, `properties()`, `schema()`, `json_schema()`, `suggested_expected()`
- **GuessItApi class** (`guessit/api.py`): Core implementation, manages Rebulk configuration and execution
- **CLI** (`guessit/__main__.py`): Command-line interface, supports JSON/YAML output

### Property schema

`guessit/schema_generated.py` (`GUESSIT_SCHEMA`) and `guessit/data/output-schema.json` (JSON Schema draft-07) are the machine-readable description of every property guessit can emit — type, cardinality, and closed-vocabulary enums. **Both are generated** by `scripts/gen_schema.py`; never hand-edit them: enums are the values the rules declare (Rebulk introspection of the pattern values and of the `properties` of patterns and rules), types come from the YAML corpus, and every property accepts one value or a list except those of `SINGLE_VALUED` in the generator. A rule that emits a value of a closed vocabulary must therefore declare it, or `test_schema.py` fails. `screen_size` and `container` are open: no enum, but `properties()` lists their known values. They describe the **default configuration**. The public accessors `schema(options)` / `json_schema(options)` (in `api.py`, exported from `guessit`) build a **configuration-aware** schema on top of that frozen base: enums are overlaid from `properties(options)`, `enforce_list` makes every property a list, and the patterns of the configuration open the enum and the cardinality of what they give (see `guessit/schema_builder.py`). The bare `guessit.GUESSIT_SCHEMA` constant is still exported but **deprecated** in favour of `schema()`. `GuessItApi.properties()` uses the schema to stay code-complete (advertises every property and its full enum). `test_schema.py` fails if the committed files drift from the generator, or if `docs/properties.md` does not list exactly the values of each enum.

### Configuration

- Default config: `guessit/config/options.json`
- Users can customize via `--config` CLI flag or programmatic `options` dict
- Options are merged: default → user config → programmatic options
- **All tokens and word lists must live in the configuration** (`options.json`, under
  `advanced_config.<property>`), never hard-coded in a rule module. A rule reads its lists from
  the `config` dict its builder receives; this keeps every vocabulary user-overridable. When
  adding a feature that needs keywords/stop-words/function-words, add them to `advanced_config`
  and thread them through the property builder — do not inline a `frozenset`/list literal.
- **Do not base rules on letter case.** Guessit is case-insensitive by design (patterns match
  regardless of case), so a rule must not use casing as a discriminator (`re.match(r"^[A-Z]...")`,
  `.isupper()`, etc.). Real release names come in Title-Case, lowercase and UPPERCASE alike;
  keying on case makes a rule silently miss the other spellings. Prefer a structural signal
  (position relative to an anchor, separators, neighbouring matches, a config tag). Rare, clearly
  justified exceptions live in `guessit/rules/common/words.py`:
  - The title rules distinguish a capitalized word (Us, Élite) from a release tag (US) and
    preserve long all-caps language and country names as tags.
  - The language rules keep a lowercase subtitle code (e.g. .no.srt) even for common words.
  - The processors choose a spelling for equivalent titles with different capitalization.
  - The credits patterns in other.py match short markers as configured (ED versus Ed).
    Longer creditless forms remain case-insensitive.

### Tests

Tests live in `guessit/test/`. The YAML files (`episodes.yml`, `movies.yml`, `various.yml`, etc.) are the primary regression corpus: `test_yml.py` discovers every `.yml`/`.yaml` file and parametrizes one pytest case per entry, mapping a filename to its expected parsed properties. **To cover a new filename pattern or fix, add an entry to the relevant YAML file** rather than writing a new Python test. Entry strings support token prefixes parsed by `parse_token_options` (e.g. negation and "global match" checks). A property an entry lists is compared exactly (a list in order, a scalar with a scalar), except behind a `-`, where order and shape are ignored; a null value means it must not be found; a property it leaves out is not checked. Python test files (`test_api.py`, `test_main.py`, `test_options.py`) handle API, CLI and options.

`test_shared_names.py` reads in the source of the rules the tags and values they compare matches with, and fails on one that neither the default configuration nor a rule gives. Write such a name as a literal, a constant, a class attribute or the variable of a loop on these: a tag it cannot read is refused, a value it cannot read is not checked.

**Cross-parser tests** (`test_cross_parser.py`, marker `cross_parser`, opt-in via `pytest -m cross_parser`, excluded from the default run): thousands of `(release_name → expected fields)` assertions imported from the test fixtures of other permissively-licensed parsers (PTT, anitomy, scene-release-parser, PTN, go-ptn) and mapped into the guessit vocabulary by `scripts/import_cross_parser_tests.py`. The vendored data lives in `guessit/test/cross_parser/*.json` (generated — do not hand-edit; see `cross_parser/NOTICE.md` for MIT/MPL-2.0 attribution). There is **one test per external parser**. Independent parsers legitimately disagree, so these tests are not meant to make guessit match every label: every field guessit does not currently satisfy is recorded in `cross_parser/baseline.json` with the value guessit returns for it, and a parser's test fails on a **new** divergence, on a recorded value that **changed**, and on a **stale** entry (the field no longer diverges). After an intentional behaviour change, regenerate the baseline with `uv run python scripts/import_cross_parser_tests.py --baseline-only` (no network, datasets untouched) and review its diff: one line per changed value.

## GitHub workflows

- Third-party actions are pinned by full commit SHA, their version in a comment; Dependabot updates both. uv's version is
  `SETUP_UV_VERSION`, the same in every workflow, and is bumped by hand, to a version whose checksum the pinned
  `setup-uv` knows: it refuses any other. `test_workflows.py` checks the pins.
- A release on `main` is three jobs of `ci.yml`: `release` (bump, tag, GitHub release), then `pypi` and
  `merge-to-develop`. When one fails, use "Re-run failed jobs", never "Re-run all jobs": the files would be rebuilt
  without the new version, and the release left to publish by hand from its tag.

## Branch Strategy

- **develop**: main development branch (PR target)
- **main**: release branch (triggers semantic-release automation)
- Conventional commits required — enforced locally by the commitizen commit-msg
  hook (`.pre-commit-config.yaml`) and in CI by the `commitizen` job (`cz check`).
  Config: `[tool.commitizen]` in `pyproject.toml`. Versioning/releases stay owned
  by python-semantic-release, not commitizen.
- To auto-close the related issue when a PR merges, use a GitHub closing keyword
  (`closes #NNN` / `fixes #NNN`) in the commit message or PR body. A bare `(#NNN)`
  only references the issue — it does **not** close it.

Decisions taken on this repository's issues are in `.pacenotes/decisions/`, one file each: read those about what you change, and ask before going against one. <!-- pacenotes:decisions -->
