---
issue: 1030
date: 2026-12-23
paths: ["guessit/rules/processors.py", "guessit/rules/common/pattern.py", "guessit/rules/common/priorities.py", "docs/api.md"]
---
# The result of includes and excludes is strict, and joined patterns stay joined

**Why**: Properties read by one pattern (`S02E05`) or deduced from another have to be included together, and the documentation lists them. A last rule removes from the result what the options leave out. The patterns of a property that is left out stay off, so its text goes back to the others, such as the title.

**Ruled out**: Detecting everything and filtering at the end only: it changes results the corpus pins, and the text of an excluded property would no longer go to the title.
