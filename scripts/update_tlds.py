#!/usr/bin/env python
"""Refresh the bundled IANA top-level-domain list.

The ``website`` property matches hosts against ``guessit/data/tlds-alpha-by-domain.txt``,
the authoritative list published by IANA. New gTLDs are added over time, so a stale file
makes guessit miss modern release-site hosts (``www.<host>.party`` and friends), which then
leak into the ``title``.

The ``update-tlds`` workflow runs it every month and opens a pull request when the list has
changed. To run it by hand (needs the network):

    uv run python scripts/update_tlds.py
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

TLDS_URL = "https://data.iana.org/TLD/tlds-alpha-by-domain.txt"
TARGET = Path(__file__).resolve().parent.parent / "guessit" / "data" / "tlds-alpha-by-domain.txt"


def _tlds(content: str) -> list[str]:
    return [line for line in content.splitlines() if line and not line.startswith("#")]


def main() -> None:
    """Download the current IANA TLD list and overwrite the bundled copy when its TLDs differ."""
    req = urllib.request.Request(TLDS_URL, headers={"User-Agent": "guessit-tld-updater"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        content = resp.read().decode("utf-8")

    if not content.startswith("# Version "):
        raise SystemExit(f"{TLDS_URL} did not answer with the TLD list")

    tlds = _tlds(content)
    if tlds == _tlds(TARGET.read_text(encoding="utf-8")):
        print(f"Already up to date: {len(tlds)} TLDs")
        return

    header = content.splitlines()[0]
    TARGET.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
    print(f"Updated {TARGET.relative_to(TARGET.parents[2])}: {len(tlds)} TLDs ({header.lstrip('# ')})")


if __name__ == "__main__":
    main()
