---
issue: 1050
date: 2026-12-22
paths: ["guessit/config/__init__.py", "guessit/config/options.json"]
---
# Configuration values name functions of a fixed registry and are never evaluated nor imported

**Why**: Evaluated or imported values let any configuration run code. The expressions the default configuration of 4.5.5 held are still recognised, so a copied default section keeps loading and the change ships as a fix in 4.x.

**Ruled out**: - An opt-in flag for expressions: settable from the configuration an attacker controls. - A restricted expression evaluator: more code to trust than a list of names. - A breaking 5.0: the mechanism was never documented, and waiting leaves the hole open.
