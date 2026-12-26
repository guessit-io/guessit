---
issue: 1102
date: 2026-12-24
paths: ["guessit/api.py", "guessit/options.py"]
---
# The name is matched, and its values returned, in Unicode NFC

**Why**: Other sources of titles use NFC. Normalizing the name once covers every word, character class and user pattern, and gives one spelling of each value. The path of a configuration file stays as given: its other form can name another file.

**Ruled out**: patterns that accept both forms, as every word and user pattern would need it and the values would still differ; NFKC, which also rewrites characters such as `º` or full-width digits.
