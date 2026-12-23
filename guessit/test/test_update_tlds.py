"""Tests of the monthly update of the TLD list: its script and its workflow."""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "update_tlds.py"
WORKFLOW = ROOT / ".github" / "workflows" / "update-tlds.yml"

pytestmark = pytest.mark.skipif(
    not (SCRIPT.is_file() and WORKFLOW.is_file()), reason="needs a checkout of the repository"
)

BUNDLED = "# Version 1, Last Updated Mon\nAAA\nCOM\n"


@pytest.mark.parametrize(
    ("published", "expected"),
    [
        ("# Version 2, Last Updated Tue\nAAA\nCOM\n", BUNDLED),
        ("# Version 2, Last Updated Tue\nAAA\nCOM\nNEW", "# Version 2, Last Updated Tue\nAAA\nCOM\nNEW\n"),
        ("# Version 2, Last Updated Tue\nCOM\n", "# Version 2, Last Updated Tue\nCOM\n"),
    ],
    ids=["only the date", "a new TLD", "a removed TLD"],
)
def test_the_file_is_written_only_when_its_tlds_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, published: str, expected: str
) -> None:
    script, target = _script(tmp_path, monkeypatch, published)

    script.main()

    assert target.read_text(encoding="utf-8") == expected


@pytest.mark.parametrize("answer", ["", "<!DOCTYPE html>\n<title>Maintenance</title>\n"], ids=["empty", "a web page"])
def test_an_answer_that_is_not_the_list_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    script, target = _script(tmp_path, monkeypatch, answer)

    with pytest.raises(SystemExit, match="did not answer with the TLD list"):
        script.main()

    assert target.read_text(encoding="utf-8") == BUNDLED


def _script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, published: str) -> tuple[Any, Path]:
    """The script, with the list bundled in ``tmp_path`` and the one IANA publishes."""
    spec = importlib.util.spec_from_file_location("update_tlds", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    target = tmp_path / "guessit" / "data" / "tlds.txt"
    target.parent.mkdir(parents=True)
    target.write_text(BUNDLED, encoding="utf-8")
    monkeypatch.setattr(script, "TARGET", target)
    monkeypatch.setattr(script.urllib.request, "urlopen", lambda *_, **__: io.BytesIO(published.encode()))
    return script, target


def _workflow() -> dict[str, Any]:
    workflow: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return workflow


def test_only_its_job_may_write() -> None:
    workflow = _workflow()
    assert workflow["permissions"] == {}
    assert {name: job["permissions"] for name, job in workflow["jobs"].items()} == {
        "update-tlds": {"contents": "write", "pull-requests": "write"}
    }


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("git")), reason="needs bash and git")
class TestPullRequest:
    """The step that proposes the update, with a local origin and a stand-in for ``gh``."""

    @pytest.fixture
    def clone(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        clone = tmp_path / "clone"
        self._git(tmp_path, "init", "--quiet", "--bare", "origin")
        self._git(tmp_path, "init", "--quiet", "--initial-branch=develop", "clone")
        self._git(clone, "remote", "add", "origin", str(tmp_path / "origin"))
        (clone / "tlds.txt").write_text(BUNDLED, encoding="utf-8")
        self._git(clone, "add", "tlds.txt")
        self._git(clone, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "--quiet", "-m", "first")
        self._git(clone, "push", "--quiet", "origin", "develop")
        gh = tmp_path / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(
            '#!/usr/bin/env bash\necho "$1 $2" >> "$GH_CALLS"\n'
            'if [ "$2" = list ]; then echo -n "$GH_OPENED"; exit "$GH_LIST_STATUS"; fi\n'
            'printf "%s\\n" "$@" > "$GH_CALLS.create"\n',
            encoding="utf-8",
        )
        gh.chmod(0o755)
        return clone

    @staticmethod
    def _git(folder: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()

    @staticmethod
    def _run_step(clone: Path, opened: str = "", list_status: int = 0) -> tuple[int, list[str]]:
        step = next(step for step in _workflow()["jobs"]["update-tlds"]["steps"] if step.get("id") == "propose")
        calls = clone.parent / "calls"
        calls.write_text("", encoding="utf-8")
        env = {
            **os.environ,
            **step["env"],
            "PATH": os.pathsep.join([str(clone.parent / "bin"), os.environ["PATH"]]),
            "GH_CALLS": str(calls),
            "GH_OPENED": opened,
            "GH_LIST_STATUS": str(list_status),
        }
        result = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=clone, env=env, capture_output=True, text=True)
        return result.returncode, calls.read_text(encoding="utf-8").splitlines()

    def _pushed(self, clone: Path) -> str:
        return self._git(clone, "ls-remote", "origin", "refs/heads/update-tlds")

    def test_unchanged_list(self, clone: Path) -> None:
        assert self._run_step(clone) == (0, [])
        assert self._pushed(clone) == ""

    @pytest.mark.parametrize("left_over", [False, True], ids=["no branch", "a branch left by a closed pull request"])
    def test_changed_list(self, clone: Path, left_over: bool) -> None:
        if left_over:
            unrelated = self._git(
                clone,
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.invalid",
                "commit-tree",
                "HEAD^{tree}",
                "-m",
                "x",
            )
            self._git(clone, "push", "--quiet", "origin", f"{unrelated}:refs/heads/update-tlds")
        (clone / "tlds.txt").write_text(BUNDLED + "NEW\n", encoding="utf-8")

        assert self._run_step(clone) == (0, ["pr list", "pr create"])

        assert self._pushed(clone).split()[0] == self._git(clone, "rev-parse", "HEAD")
        assert self._git(clone, "rev-parse", "HEAD^") == self._git(clone, "rev-parse", "origin/develop")
        assert self._git(clone, "show", "--format=%s", "--name-only", "HEAD").split("\n\n") == [
            "fix(website): refresh the IANA TLD list",
            "tlds.txt",
        ]
        created = (clone.parent / "calls.create").read_text(encoding="utf-8").splitlines()
        assert created[2:8] == [
            "--base",
            "develop",
            "--head",
            "update-tlds",
            "--title",
            "fix(website): refresh the IANA TLD list",
        ]

    @pytest.mark.parametrize(
        ("opened", "list_status", "code"),
        [("https://example.invalid/pull/1", 0, 0), ("", 1, 1)],
        ids=["already proposed", "gh fails"],
    )
    def test_nothing_is_pushed(self, clone: Path, opened: str, list_status: int, code: int) -> None:
        (clone / "tlds.txt").write_text(BUNDLED + "NEW\n", encoding="utf-8")
        assert self._run_step(clone, opened, list_status) == (code, ["pr list"])
        assert self._pushed(clone) == ""
