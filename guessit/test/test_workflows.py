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


def test_every_workflow_installs_the_same_fixed_and_checked_uv() -> None:
    versions = set()
    for path in GITHUB_DIR.glob("workflows/*.y*ml"):
        workflow = _load(path.name)
        for step in _steps(workflow):
            if step.get("uses", "").startswith("astral-sh/setup-uv@"):
                assert step["with"]["version"] == "${{ env.SETUP_UV_VERSION }}"
                assert step["with"]["require-checksums"] is True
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


def test_the_published_files_are_built_with_the_locked_backend() -> None:
    commands = [
        line.strip()
        for step in _load("ci.yml")["jobs"]["build"]["steps"]
        for line in step.get("run", "").splitlines()
        if line.strip().startswith("uv ") and "semantic-release" not in line
    ]
    assert commands == [
        'uv export --locked --only-group build --no-emit-project --output-file "${RUNNER_TEMP}/build.txt"',
        'uv build --build-constraints "${RUNNER_TEMP}/build.txt" --require-hashes',
    ]


@pytest.mark.parametrize("name", ["zensical.yml", "zensical-develop.yml", "zensical-preview.yml"])
def test_the_documentation_is_built_without_write_permission(name: str) -> None:
    workflow = _load(name)
    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    assert "permissions" not in jobs["build"]
    building = [job for job in jobs if re.search(r"\buvx?\b|python", _commands(jobs[job]))]
    assert building == ["build"]
    assert jobs["deploy"]["needs"] == ["build"]
    assert jobs["deploy"]["permissions"] == {"contents": "write", "actions": "write"}
    assert "touch site/.nojekyll" in _commands(jobs["deploy"])
    upload = next(
        step for step in jobs["build"]["steps"] if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    assert upload["with"]["retention-days"] == 7


def test_the_workflows_never_resolve_the_lock_again() -> None:
    commands = [
        line.strip()
        for path in GITHUB_DIR.glob("workflows/*.y*ml")
        for step in _steps(_load(path.name))
        for line in step.get("run", "").splitlines()
        if re.match(r"\s*uv (run|sync|export) ", line)
    ]
    assert commands
    assert [command for command in commands if not re.search(r" --(locked|no-sync)\b", command)] == []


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


def _release_step(name: str) -> dict[str, Any]:
    jobs = _load("ci.yml")["jobs"]
    step: dict[str, Any] = next(
        step for job in ("release", "merge-to-develop") for step in jobs[job]["steps"] if step.get("name") == name
    )
    return step


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("git")), reason="needs bash and git")
class TestReleaseSteps:
    """The steps of a release that run git commands, in a clone of a repository without network."""

    TAG_LEFT_OUT = "Tag the release commit left without its tag"
    FIND = "Find the release of this commit"
    CREATE = "Create the GitHub release left out"
    UPLOAD = "Upload the files to the GitHub release"
    MERGE = "Merge main to develop"

    @pytest.fixture
    def repository(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        for role in ("AUTHOR", "COMMITTER"):
            monkeypatch.setenv(f"GIT_{role}_NAME", "test")
            monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.invalid")
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        repository = tmp_path / "clone"
        self._git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", "origin")
        self._git(tmp_path, "init", "--quiet", "--initial-branch=main", "clone")
        self._git(repository, "remote", "add", "origin", str(tmp_path / "origin"))
        (repository / "dist").mkdir()
        return repository

    @pytest.fixture
    def commands(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """Replace gh and uv: they log their calls, `gh release list` prints $RELEASES, an upload exits with $UPLOAD."""
        log = tmp_path / "commands"
        log.touch()
        folder = tmp_path / "bin"
        folder.mkdir()
        for name in ("gh", "uv"):
            script = folder / name
            script.write_text(
                f'#!/bin/bash\necho "{name} $*" >> "{log}"\n'
                'case "$2" in list) printf "%s\\n" $RELEASES ;; upload) exit "${UPLOAD:-0}" ;; esac\n',
                encoding="utf-8",
            )
            script.chmod(0o755)
        monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
        return log

    @staticmethod
    def _git(repository: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=repository, check=True, capture_output=True, text=True).stdout.strip()

    def _commit(self, repository: Path, tag: str | None = None, message: str = "commit") -> str:
        self._git(repository, "commit", "--quiet", "--allow-empty", "--message", message)
        if tag:
            self._git(repository, "tag", tag)
        return self._git(repository, "rev-parse", "HEAD")

    def _re_run_from(self, repository: Path, pushed: str) -> None:
        """Push main, then leave the clone as actions/checkout does when the job of an older commit is re-run."""
        self._git(repository, "push", "--quiet", "--tags", "origin", "main")
        self._git(repository, "reset", "--quiet", "--hard", pushed)
        self._git(repository, "update-ref", "refs/remotes/origin/main", pushed)

    @staticmethod
    def _run_step(name: str, repository: Path, **env: str) -> tuple[int, str, str]:
        output = repository / "output"
        output.touch()
        result = subprocess.run(
            ["bash", "-e", "-c", _release_step(name)["run"]],
            cwd=repository,
            env={**os.environ, "GITHUB_OUTPUT": str(output), **env},
            capture_output=True,
            text=True,
        )
        return result.returncode, output.read_text(encoding="utf-8"), result.stdout

    def test_a_release_commit_left_without_its_tag_is_tagged(self, repository: Path) -> None:
        pushed = self._commit(repository)
        released = self._commit(repository, message="chore(release): release v1.0.1")
        self._commit(repository, message="fix: something pushed since")
        self._re_run_from(repository, pushed)
        assert self._run_step(self.TAG_LEFT_OUT, repository, GITHUB_SHA=pushed)[0] == 0
        origin = repository.parent / "origin"
        assert self._git(origin, "rev-parse", "v1.0.1^{commit}") == released
        assert self._git(origin, "cat-file", "-t", "v1.0.1") == "tag"
        (repository / "dist" / "guessit-1.0.1.tar.gz").touch()
        found = self._run_step(self.FIND, repository, TAG="v1.0.1", GITHUB_SHA=pushed)
        assert found[:2] == (0, "tag=v1.0.1\n")

    def test_the_tag_has_the_date_of_the_release_commit(
        self, repository: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pushed = self._commit(repository)
        with monkeypatch.context() as patched:
            patched.setenv("GIT_COMMITTER_DATE", "2026-01-05T10:00:00+01:00")
            self._commit(repository, message="chore(release): release v1.0.1")
        self._re_run_from(repository, pushed)
        assert self._run_step(self.TAG_LEFT_OUT, repository, GITHUB_SHA=pushed)[0] == 0
        date = self._git(repository, "for-each-ref", "--format=%(taggerdate:iso-strict)", "refs/tags/v1.0.1")
        assert date == "2026-01-05T10:00:00+01:00"

    @pytest.mark.parametrize("released_before", [False, True])
    def test_nothing_is_tagged_without_a_release_commit_right_after(
        self, repository: Path, released_before: bool
    ) -> None:
        if released_before:
            self._commit(repository, message="chore(release): release v1.0.1")
        pushed = self._commit(repository)
        self._commit(repository, message="fix: something pushed since")
        self._commit(repository, message="chore(release): release v1.0.2")
        self._re_run_from(repository, pushed)
        assert self._run_step(self.TAG_LEFT_OUT, repository, GITHUB_SHA=pushed)[0] == 0
        assert self._git(repository.parent / "origin", "tag") == ""

    def test_the_first_run_tags_nothing(self, repository: Path) -> None:
        pushed = self._commit(repository)
        self._re_run_from(repository, pushed)
        assert self._run_step(self.TAG_LEFT_OUT, repository, GITHUB_SHA=pushed)[0] == 0
        assert self._git(repository.parent / "origin", "tag") == ""

    def test_a_tag_that_exists_is_left_alone(self, repository: Path) -> None:
        pushed = self._commit(repository)
        self._commit(repository, "v1.0.1", "chore(release): release v1.0.1")
        self._re_run_from(repository, pushed)
        before = self._git(repository, "rev-parse", "v1.0.1")
        assert self._run_step(self.TAG_LEFT_OUT, repository, GITHUB_SHA=pushed)[0] == 0
        assert self._git(repository.parent / "origin", "rev-parse", "v1.0.1") == before

    def test_the_tag_is_repaired_before_the_bump(self) -> None:
        names = [step.get("name") for step in _load("ci.yml")["jobs"]["release"]["steps"]]
        order = [names.index(name) for name in (self.TAG_LEFT_OUT, "Bump version", self.FIND, self.CREATE, self.UPLOAD)]
        assert order == sorted(order)

    def test_release_just_made(self, repository: Path) -> None:
        pushed = self._commit(repository)
        self._commit(repository, "v1.0.1")
        (repository / "dist" / "guessit-1.0.1.tar.gz").touch()
        assert self._run_step(self.FIND, repository, TAG="v1.0.1", GITHUB_SHA=pushed)[:2] == (0, "tag=v1.0.1\n")

    def test_re_run_after_the_tag(self, repository: Path) -> None:
        pushed = self._commit(repository)
        self._commit(repository, "v1.0.1")
        self._git(repository, "checkout", "--quiet", pushed)
        (repository / "dist" / "guessit-1.0.1.tar.gz").touch()
        assert self._run_step(self.FIND, repository, TAG="v1.0.1", GITHUB_SHA=pushed)[:2] == (0, "tag=v1.0.1\n")

    def test_nothing_to_release(self, repository: Path) -> None:
        self._commit(repository)
        self._commit(repository, "v1.0.1")
        (repository / "dist" / "guessit-1.0.1.tar.gz").touch()
        pushed = self._commit(repository)
        assert self._run_step(self.FIND, repository, TAG="v1.0.1", GITHUB_SHA=pushed)[:2] == (0, "")

    def test_files_rebuilt_without_the_new_version(self, repository: Path) -> None:
        pushed = self._commit(repository)
        self._commit(repository, "v1.0.1")
        (repository / "dist" / "guessit-1.0.0.tar.gz").touch()
        code, output, message = self._run_step(self.FIND, repository, TAG="v1.0.1", GITHUB_SHA=pushed)
        assert (code, output) == (1, "")
        assert "publish v1.0.1 by hand" in message

    def test_a_missing_github_release_is_created_from_its_tag(self, repository: Path, commands: Path) -> None:
        pushed = self._commit(repository)
        released = self._commit(repository, "v1.0.1")
        self._re_run_from(repository, pushed)
        assert self._run_step(self.CREATE, repository, TAG="v1.0.1", RELEASES="v1.0.0 v1.0.10")[0] == 0
        created = "uv run --locked --only-group release semantic-release changelog --post-to-release-tag v1.0.1"
        assert commands.read_text(encoding="utf-8").splitlines()[1:] == [created]
        assert self._git(repository, "rev-parse", "HEAD") == released
        assert self._git(repository, "branch", "--show-current") == "main"

    def test_an_existing_github_release_keeps_its_notes(self, repository: Path, commands: Path) -> None:
        self._commit(repository, "v1.0.1")
        assert self._run_step(self.CREATE, repository, TAG="v1.0.1", RELEASES="v1.0.1 v1.0.0")[0] == 0
        assert "semantic-release" not in commands.read_text(encoding="utf-8")

    def test_the_github_release_is_only_looked_for_in_a_re_run(self) -> None:
        condition = "steps.released.outputs.tag != '' && steps.version.outputs.released != 'true'"
        assert _release_step(self.CREATE)["if"] == condition

    @pytest.mark.parametrize("code", [0, 1])
    def test_every_file_is_uploaded_or_the_job_fails(self, repository: Path, commands: Path, code: int) -> None:
        for name in ("guessit-1.0.1.tar.gz", "guessit-linux"):
            (repository / "dist" / name).touch()
        assert self._run_step(self.UPLOAD, repository, TAG="v1.0.1", UPLOAD=str(code))[0] == code
        uploaded = "gh release upload v1.0.1 dist/guessit-1.0.1.tar.gz dist/guessit-linux --clobber"
        assert commands.read_text(encoding="utf-8").splitlines() == [uploaded]
        assert "continue-on-error" not in _release_step(self.UPLOAD)

    def _push_develop(self, repository: Path, *messages: str) -> str:
        """Push develop, main with these commits on top, and leave the clone on main."""
        self._git(repository, "checkout", "--quiet", "-b", "develop")
        for message in messages:
            self._commit(repository, message=message)
        self._git(repository, "push", "--quiet", "origin", "develop")
        head = self._git(repository, "rev-parse", "HEAD")
        self._git(repository, "checkout", "--quiet", "main")
        self._git(repository, "branch", "--quiet", "-D", "develop")
        return head

    @pytest.mark.parametrize("ahead", [(), ("feat: next",)])
    def test_main_is_merged_into_develop(self, repository: Path, ahead: tuple[str, ...]) -> None:
        self._commit(repository)
        develop = self._push_develop(repository, *ahead)
        released = self._commit(repository, message="chore(release): release v1.0.1")
        assert self._run_step(self.MERGE, repository)[0] == 0
        origin = repository.parent / "origin"
        parents = self._git(origin, "rev-list", "--parents", "--max-count=1", "develop").split()[1:]
        assert parents == ([develop, released] if ahead else [develop])
        assert self._git(origin, "merge-base", released, "develop") == released

    def test_a_main_already_merged_changes_nothing(self, repository: Path) -> None:
        self._commit(repository)
        develop = self._push_develop(repository, "feat: next")
        assert self._run_step(self.MERGE, repository)[0] == 0
        assert self._git(repository.parent / "origin", "rev-parse", "develop") == develop

    def test_main_is_not_merged_in_a_fork(self) -> None:
        assert _load("ci.yml")["jobs"]["merge-to-develop"]["if"] == "${{ !github.event.repository.fork }}"

    def test_main_is_merged_without_a_third_party_action(self) -> None:
        steps = _load("ci.yml")["jobs"]["merge-to-develop"]["steps"]
        assert [step["uses"].split("@")[0] for step in steps if "uses" in step] == ["actions/checkout"]


def _preview_step(job: str, name: str) -> dict[str, Any]:
    step: dict[str, Any] = next(
        step for step in _load("zensical-preview.yml")["jobs"][job]["steps"] if step.get("name") == name
    )
    return step


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("git")), reason="needs bash and git")
class TestPreviewSteps:
    """The documentation preview steps, in a clone of a gh-pages branch without network."""

    SLUG = "Compute preview slug"
    CLEANUP = "Remove preview folder"

    @pytest.fixture
    def repository(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        for role in ("AUTHOR", "COMMITTER"):
            monkeypatch.setenv(f"GIT_{role}_NAME", "test")
            monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.invalid")
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        self._git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=gh-pages", "origin")
        repository = tmp_path / "clone"
        self._git(tmp_path, "init", "--quiet", "--initial-branch=gh-pages", "clone")
        self._git(repository, "remote", "add", "origin", str(tmp_path / "origin"))
        for preview in ("my-page", "pr-1136", "other"):
            folder = repository / "preview" / preview
            folder.mkdir(parents=True)
            (folder / "index.html").write_text(preview, encoding="utf-8")
        self._git(repository, "add", ".")
        self._git(repository, "commit", "--quiet", "--message", "previews")
        self._git(repository, "push", "--quiet", "--set-upstream", "origin", "gh-pages")
        return repository

    @staticmethod
    def _git(repository: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=repository, check=True, capture_output=True, text=True).stdout.strip()

    @staticmethod
    def _run_step(step: dict[str, Any], repository: Path, **env: str) -> tuple[int, str, str]:
        assert step["env"]["PR_NUMBER"] == "${{ github.event.pull_request.number }}"
        output = repository / "output"
        output.write_text("", encoding="utf-8")
        result = subprocess.run(
            ["bash", "-e", "-c", step["run"]],
            cwd=repository,
            env={**os.environ, "GITHUB_OUTPUT": str(output), "PR_NUMBER": "1136", **env},
            capture_output=True,
            text=True,
        )
        return result.returncode, output.read_text(encoding="utf-8"), result.stdout

    def _previews(self, repository: Path) -> list[str]:
        origin = repository.parent / "origin"
        listing = self._git(origin, "ls-tree", "-r", "--name-only", "gh-pages")
        return sorted(line.split("/")[1] for line in listing.splitlines() if line.startswith("preview/"))

    @pytest.mark.parametrize(
        ("head_ref", "expected"),
        [
            ("docs/my-page", "my-page"),
            ("docs/guide/intro", "guide-intro"),
            ("docs/文档", "pr-1136"),
        ],
    )
    def test_the_preview_slug(self, repository: Path, head_ref: str, expected: str) -> None:
        code, output, _ = self._run_step(_preview_step("deploy", self.SLUG), repository, GITHUB_HEAD_REF=head_ref)
        assert (code, output) == (0, f"name={expected}\n")

    @pytest.mark.parametrize(
        ("head_ref", "removed"),
        [("docs/my-page", "my-page"), ("docs/文档", "pr-1136")],
    )
    def test_cleanup_removes_only_its_own_preview(self, repository: Path, head_ref: str, removed: str) -> None:
        code, _, _ = self._run_step(_preview_step("cleanup", self.CLEANUP), repository, GITHUB_HEAD_REF=head_ref)
        assert code == 0
        assert self._previews(repository) == sorted({"my-page", "pr-1136", "other"} - {removed})

    def test_cleanup_pushes_again_after_another_workflow_pushed(self, repository: Path) -> None:
        other = repository.parent / "other-clone"
        self._git(repository.parent, "clone", "--quiet", "origin", "other-clone")
        folder = other / "preview" / "new-page"
        folder.mkdir(parents=True)
        (folder / "index.html").write_text("new-page", encoding="utf-8")
        self._git(other, "add", ".")
        self._git(other, "commit", "--quiet", "--message", "another preview")
        self._git(other, "push", "--quiet", "origin", "gh-pages")
        code, _, _ = self._run_step(
            _preview_step("cleanup", self.CLEANUP), repository, GITHUB_HEAD_REF="docs/my-page"
        )
        assert code == 0
        assert self._previews(repository) == ["new-page", "other", "pr-1136"]

    def test_cleanup_without_a_preview_changes_nothing(self, repository: Path) -> None:
        origin = repository.parent / "origin"
        before = self._git(origin, "rev-parse", "gh-pages")
        code, _, message = self._run_step(
            _preview_step("cleanup", self.CLEANUP), repository, GITHUB_HEAD_REF="docs/never-deployed"
        )
        assert code == 0
        assert "No preview folder preview/never-deployed to remove." in message
        assert self._git(origin, "rev-parse", "gh-pages") == before
