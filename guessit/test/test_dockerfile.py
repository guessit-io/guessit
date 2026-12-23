"""Tests of the Docker image's definition: what it is built from and with which rights it runs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "Dockerfile"

pytestmark = pytest.mark.skipif(not DOCKERFILE.is_file(), reason="needs a checkout of the repository")

FROM = re.compile(r"^FROM\s+(?P<image>\S+)(?:\s+AS\s+(?P<stage>\S+))?$", re.MULTILINE)
PINNED = re.compile(r"[\w./-]+:\d+\.\d+\.\d+[\w.-]*@sha256:[0-9a-f]{64}")


def _instructions(name: str) -> list[str]:
    lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()
    return [line for line in lines if line.startswith(f"{name} ")]


def test_base_images_are_pinned_by_version_and_digest() -> None:
    froms = [match.groupdict() for line in _instructions("FROM") if (match := FROM.fullmatch(line))]
    assert len(froms) == len(_instructions("FROM"))
    stages = {line["stage"] for line in froms}
    bases = [line["image"] for line in froms if line["image"] not in stages]
    assert len(bases) == 2
    assert [image for image in bases if not PINNED.fullmatch(image)] == []


def test_files_are_copied_only_from_stages() -> None:
    """Dependabot reads the images of the ``FROM`` lines only."""
    stages = {match["stage"] for match in FROM.finditer(DOCKERFILE.read_text(encoding="utf-8"))}
    sources = re.findall(r"--from=(\S+)", DOCKERFILE.read_text(encoding="utf-8"))
    assert sources
    assert set(sources) <= stages


def test_the_process_has_no_privileges() -> None:
    final_stage = DOCKERFILE.read_text(encoding="utf-8").rpartition("\nFROM ")[2]
    users = re.findall(r"^USER\s+(\S+)$", final_stage, re.MULTILINE)
    assert users
    # By number, as Kubernetes needs to tell that the user is not root.
    assert re.fullmatch(r"[1-9]\d*", users[-1])


def test_dependabot_follows_the_base_images() -> None:
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    assert "docker" in {update["package-ecosystem"] for update in config["updates"]}
