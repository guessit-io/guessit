---
issue: 1026
date: 2026-12-23
paths: [".github/workflows/ci.yml"]
---
# The upload to PyPI is a job that runs no project code

**Why**: `id-token: write` is the right to publish guessit to PyPI. In a job of its own, which runs only `uv publish` on files built earlier, no dependency of guessit nor of its release tooling ever runs with it. The same job cannot write to the repository.

**Ruled out**: One release job holding both `contents: write` and `id-token: write`: python-semantic-release and its dependencies would run with the right to publish.
