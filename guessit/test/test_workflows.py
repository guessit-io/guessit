"""Tests of the GitHub workflows: what they run and with which rights."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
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


def test_the_jobs_of_a_release_restore_no_uv_cache() -> None:
    cached = {
        name
        for name, job in _load("ci.yml")["jobs"].items()
        for step in job["steps"]
        if step.get("uses", "").startswith("astral-sh/setup-uv@") and step["with"].get("enable-cache") is not False
    }
    assert cached == {"ci", "lowest-dependencies", "cross-parser", "doctest-docs", "pre-commit", "commitizen"}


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


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("git")), reason="needs bash and git")
class TestReleaseOfTheCommit:
    """The step of the release job that tells whether the pushed commit has a release to publish."""

    @pytest.fixture
    def repository(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        for role in ("AUTHOR", "COMMITTER"):
            monkeypatch.setenv(f"GIT_{role}_NAME", "test")
            monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.invalid")
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        self._git(tmp_path, "init", "--quiet")
        (tmp_path / "dist").mkdir()
        return tmp_path

    @staticmethod
    def _git(repository: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=repository, check=True, capture_output=True, text=True).stdout.strip()

    def _commit(self, repository: Path, tag: str | None = None) -> str:
        self._git(repository, "commit", "--quiet", "--allow-empty", "--message", "commit")
        if tag:
            self._git(repository, "tag", tag)
        return self._git(repository, "rev-parse", "HEAD")

    @staticmethod
    def _run_step(repository: Path, tag: str, pushed: str) -> tuple[int, str, str]:
        step = next(step for step in _load("ci.yml")["jobs"]["release"]["steps"] if step.get("id") == "released")
        output = repository / "output"
        output.touch()
        env = {**os.environ, "TAG": tag, "GITHUB_SHA": pushed, "GITHUB_OUTPUT": str(output)}
        result = subprocess.run(
            ["bash", "-e", "-c", step["run"]], cwd=repository, env=env, capture_output=True, text=True
        )
        return result.returncode, output.read_text(encoding="utf-8"), result.stdout

    def test_release_just_made(self, repository: Path) -> None:
        pushed = self._commit(repository)
        self._commit(repository, "v1.0.1")
        (repository / "dist" / "guessit-1.0.1.tar.gz").touch()
        assert self._run_step(repository, "v1.0.1", pushed)[:2] == (0, "tag=v1.0.1\n")

    def test_re_run_after_the_tag(self, repository: Path) -> None:
        pushed = self._commit(repository)
        self._commit(repository, "v1.0.1")
        self._git(repository, "checkout", "--quiet", pushed)
        (repository / "dist" / "guessit-1.0.1.tar.gz").touch()
        assert self._run_step(repository, "v1.0.1", pushed)[:2] == (0, "tag=v1.0.1\n")

    def test_nothing_to_release(self, repository: Path) -> None:
        self._commit(repository)
        self._commit(repository, "v1.0.1")
        (repository / "dist" / "guessit-1.0.1.tar.gz").touch()
        assert self._run_step(repository, "v1.0.1", self._commit(repository))[:2] == (0, "")

    def test_files_rebuilt_without_the_new_version(self, repository: Path) -> None:
        pushed = self._commit(repository)
        self._commit(repository, "v1.0.1")
        (repository / "dist" / "guessit-1.0.0.tar.gz").touch()
        code, output, message = self._run_step(repository, "v1.0.1", pushed)
        assert (code, output) == (1, "")
        assert "publish v1.0.1 by hand" in message
