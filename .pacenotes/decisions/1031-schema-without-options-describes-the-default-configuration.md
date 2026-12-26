---
issue: 1031
date: 2026-12-23
paths: ["guessit/api.py", "docs/api.md"]
---
# schema() without options describes the default configuration

**Why**: `schema()` returns the published schema, the same on every machine, and `guessit/data/output-schema.json` is its JSON form. `schema({})`, like any call with options, describes the configuration in use. The difference is documented.

**Ruled out**: Making `schema()` read the configuration files: it would change what existing callers get, and `schema({})` already gives it.
