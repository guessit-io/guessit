---
issue: 1086
date: 2026-12-24
paths: ["scripts/gen_schema.py", "guessit/schema_builder.py"]
---
# Every property of the schema accepts a list, except six

**Why**: Guessit returns a list as soon as a name gives several values for a property, and a corpus only shows the names somebody thought of. A schema that is too strict refuses a legitimate guess, one that is too wide refuses nothing. So every property accepts one value or a list, except the ones named in `SINGLE_VALUED`, which a single match gives: `type`, `mimetype`, `date`, `proper_count`, `bonus_title` and `film_title`.

**Ruled out**: A corpus entry for each property that can be a list: it only covers the names somebody thinks of, and the published contract would change with each entry.
