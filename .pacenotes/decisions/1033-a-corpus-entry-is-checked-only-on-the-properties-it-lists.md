---
issue: 1033
date: 2026-12-23
paths: ["guessit/test/test_yml.py"]
---
# A corpus entry is checked only on the properties it lists

**Why**: Entries of the YAML corpus are partial by design: most of them leave out at least one property guessit emits, mainly `type`, `mimetype` and `container`. The harness checks strictly what an entry lists, and says nothing of what it leaves out.

**Ruled out**: A strict mode reporting the properties an entry does not list: 1,656 of the 2,308 entries would have to be extended with values that are not what they are about.
