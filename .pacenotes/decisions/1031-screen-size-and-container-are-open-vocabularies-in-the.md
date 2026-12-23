---
issue: 1031
date: 2026-12-23
paths: ["scripts/gen_schema.py", "guessit/schema_builder.py"]
---
# screen_size and container are open vocabularies in the schema

**Why**: Guessit emits any `<width>x<height>` and any `.rNN` split volume. A closed list, even one completed with what the corpus shows, rejects legitimate guesses. The known values stay available through `properties()`.

**Ruled out**: A pattern (`^\d+[ip]$|^\d+x\d+$`) or an enum completed from the corpus: the first freezes a format in a published contract, the second changes with each corpus entry and still misses values.
