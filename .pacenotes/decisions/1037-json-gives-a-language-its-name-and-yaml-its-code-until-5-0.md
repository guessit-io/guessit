---
issue: 1037
date: 2026-12-23
paths: ["guessit/jsonutils.py", "guessit/yamlutils.py"]
---
# JSON gives a language its name, and YAML its code, until 5.0

**Why**: Scripts read one form or the other today, and changing either one would break them in a minor release. The documentation and the JSON Schema tell the two forms apart instead. JSON moves to the codes in 5.0 (#1056).

**Ruled out**: writing the codes in JSON in 4.x, which breaks every script that reads `French`; writing the names in YAML, as a name loses what the code adds, `pt-BR` being `Portuguese`.
