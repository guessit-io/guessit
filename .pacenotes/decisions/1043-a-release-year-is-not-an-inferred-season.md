---
issue: 1043
date: 2026-12-24
paths: ["guessit/rules/processors.py", "guessit/test/episodes.yml", "guessit/test/test_includes_excludes.py", "docs/api.md"]
---
# A release year is not an inferred season

**Why**: As decided in issue #1043, a filename with a release year and an episode number but no season must not invent the season from the year. This prevents lookup of nonexistent seasons and keeps explicitly written year-numbered seasons (such as S2014E18) unchanged.

**Ruled out**: Keeping the old inference, or waiting for a major release. The maintainer decided this is a 4.x bug fix, not a new metadata model.
