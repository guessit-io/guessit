"""Tests of the GitHub workflows: what they run and with which rights."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

GITHUB_DIR = Path(__file__).resolve().parents[2] / ".github"
ACTION_FILES = sorted([*GITHUB_DIR.glob("workflows/*.y*ml"), *GITHUB_DIR.glob("actions/**/action.y*ml")])

pytestmark = pytest.mark.skipif(not GITHUB_DIR.is_dir(), reason="needs a checkout of the repository")

USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<action>.*)$", re.MULTILINE)
PINNED = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+")


def _load(name: str) -> dict[str, Any]:
    workflow: dict[str, Any] = yaml.safe_load((GITHUB_DIR / "workflows" / name).read_text(encoding="utf-8"))
    return workflow


def _steps(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for job in workflow["jobs"].values() for step in job["steps"]]


def _commands(job: dict[str, Any]) -> str:
    return "\n".join(step.get("run", "") for step in job["steps"])


@pytest.mark.parametrize("path", ACTION_FILES, ids=lambda path: str(path.relative_to(GITHUB_DIR)))
def test_third_party_actions_are_pinned_by_commit(path: Path) -> None:
    actions = [match["action"] for match in USES.finditer(path.read_text(encoding="utf-8"))]
    third_party = [action for action in actions if not action.startswith("./")]
    assert [action for action in third_party if not PINNED.fullmatch(action)] == []


def test_every_workflow_installs_the_same_fixed_uv() -> None:
    versions = set()
    for path in GITHUB_DIR.glob("workflows/*.y*ml"):
        workflow = _load(path.name)
        for step in _steps(workflow):
            if step.get("uses", "").startswith("astral-sh/setup-uv@"):
                assert step["with"]["version"] == "${{ env.SETUP_UV_VERSION }}"
                versions.add(workflow["env"]["SETUP_UV_VERSION"])
    assert len(versions) == 1
    assert re.fullmatch(r"\d+\.\d+\.\d+", versions.pop())


def test_semantic_release_runs_from_the_lock() -> None:
    commands = [
        line.strip()
        for step in _steps(_load("ci.yml"))
        for line in step.get("run", "").splitlines()
        if "semantic-release" in line
    ]
    assert commands
    assert [c for c in commands if not c.startswith("uv run --locked --only-group release semantic-release ")] == []


def test_write_permissions_are_only_where_needed() -> None:
    workflow = _load("ci.yml")
    assert workflow["permissions"] == {"contents": "read"}
    assert {name: job["permissions"] for name, job in workflow["jobs"].items() if "permissions" in job} == {
        "release": {"contents": "write"},
        "pypi": {"id-token": "write"},
        "merge-to-develop": {"contents": "write"},
    }
    assert [name for name, job in workflow["jobs"].items() if "uv publish" in _commands(job)] == ["pypi"]


def test_a_release_waits_for_every_check() -> None:
    jobs = _load("ci.yml")["jobs"]
    after_release = {"pypi", "merge-to-develop"}
    assert {name for name in after_release if jobs[name]["needs"] == ["release"]} == after_release

    needed, to_visit = set(), ["release"]
    while to_visit:
        for name in jobs[to_visit.pop()].get("needs", []):
            if name not in needed:
                needed.add(name)
                to_visit.append(name)
    assert needed == set(jobs) - after_release - {"release"}
