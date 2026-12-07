"""Write ``llms-full.txt``: every docs page in Markdown, in the zensical nav order."""

import re
import sys
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parent.parent
FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n+", re.DOTALL)


def nav_pages(nav: list[dict[str, str]]) -> list[tuple[str, str]]:
    return [(title, page) for entry in nav for title, page in entry.items()]


def main() -> None:
    config = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))["project"]
    site_url = config["site_url"].rstrip("/")
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site" / "llms-full.txt"

    parts = [f"# {config['site_name']}\n\n> {config['site_description']}\n"]
    for title, page in nav_pages(config["nav"]):
        url = f"{site_url}/" if page == "index.md" else f"{site_url}/{page.removesuffix('.md')}/"
        body = FRONT_MATTER.sub("", (ROOT / "docs" / page).read_text(encoding="utf-8")).strip()
        parts.append(f"<!-- {title}: {url} -->\n\n{body}\n")

    output.write_text("\n---\n\n".join(parts), encoding="utf-8")


if __name__ == "__main__":
    main()
