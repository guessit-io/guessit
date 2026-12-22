---
issue: 1050
date: 2026-12-22
paths: ["guessit/options.py"]
---
# A configuration file in the current directory is still loaded, and documented

**Why**: Once a configuration cannot carry code, a file found in the working directory can only change what guessit detects. The docs now list the location and say to keep only trusted files there.

**Ruled out**: - Removing the lookup: no longer needed for safety, and it breaks tools that ship a `guessit.options.json` next to their data. - Keeping it for the command line only: a separate behaviour change for library callers.
