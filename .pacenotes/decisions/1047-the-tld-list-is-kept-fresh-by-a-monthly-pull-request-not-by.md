---
issue: 1047
date: 2026-12-23
paths: [".github/workflows/update-tlds.yml", "scripts/update_tlds.py", "guessit/data/tlds-alpha-by-domain.txt"]
---
# The TLD list is kept fresh by a monthly pull request, not by a test on its age

**Why**: The bundled list only changes through a reviewed pull request, since it changes which hosts are detected as websites. A monthly workflow opens it, so the list no longer depends on somebody thinking of it.

**Ruled out**: A test that fails when the list is too old: it would turn unrelated pull requests red with the passing of time.
