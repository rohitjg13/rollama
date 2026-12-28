"""The website's update and rollback script, run against a throwaway repository."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

if sys.platform == "win32":
    pytest.skip("the website's server runs Linux", allow_module_level=True)

SCRIPT = Path(__file__).parents[1] / "deploy" / "release.py"
GIT_USER = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
}


class Server:
    def __init__(self, folder: Path) -> None:
        self.repo, self.root, self.runs = folder / "repo", folder / "srv", folder / "runs.json"
        for path in (self.repo / "website", self.root / "releases", self.root / "shared"):
            path.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        env = {**os.environ, **GIT_USER}
        command: list[str | Path] = ["git", "-C", self.repo, *args]
        return subprocess.run(
            command, check=True, capture_output=True, text=True, env=env
        ).stdout.strip()

    def commit(self, page: str, build: str = 'mkdir "$1"; cp index.html "$1"') -> str:
        """Commit a version of the site, and say that it passed CI."""
        (self.repo / "website/index.html").write_text(page)
        (self.repo / "website/build.sh").write_text(f'set -e; cd "$(dirname "$0")"; {build}\n')
        self.git("add", ".")
        self.git("commit", "-q", "-m", page)
        commit = self.git("rev-parse", "HEAD")
        self.passed(commit)
        return commit

    def passed(self, commit: str) -> None:
        self.runs.write_text(json.dumps({"workflow_runs": [{"head_sha": commit}]}))

    def release(self, action: str) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "ROPACA_ROOT": str(self.root),
            "ROPACA_REPO": str(self.repo),
            "ROPACA_RUNS": self.runs.as_uri(),
        }
        return subprocess.run(
            [sys.executable, SCRIPT, action], capture_output=True, text=True, env=env
        )

    @property
    def page(self) -> str:
        return (self.root / "current/index.html").read_text()

    @property
    def names(self) -> list[str]:
        return sorted(p.name for p in (self.root / "releases").iterdir())


@pytest.fixture
def server(tmp_path: Path) -> Server:
    server = Server(tmp_path)
    server.commit("ropaca one")
    assert server.release("update").returncode == 0
    return server


def test_a_new_commit_goes_live_once(server: Server) -> None:
    commit = server.commit("ropaca two")
    server.release("update")
    server.release("update")
    assert server.page == "ropaca two"
    assert len(server.names) == 2
    build = json.loads((server.root / "current/build.json").read_text())
    assert build["commit"] == commit


def test_rollback_stays_back_until_there_is_a_newer_commit(server: Server) -> None:
    server.commit("ropaca two")
    server.release("update")
    assert server.release("rollback").returncode == 0
    assert server.page == "ropaca one"
    server.release("update")
    assert server.page == "ropaca one"
    server.commit("ropaca three")
    server.release("update")
    assert server.page == "ropaca three"


def test_the_list_of_robot_skills_never_goes_back(server: Server) -> None:
    """Or else ropaca would install and run again what has been revoked since."""
    build = 'mkdir -p "$1/index"; cp index.html "$1"; cp index.html "$1/index/v1.json"'
    server.commit("ropaca two", build)
    server.release("update")
    assert server.release("rollback").returncode == 0
    assert server.page == "ropaca one"
    assert (server.root / "current/index/v1.json").read_text() == "ropaca two"


def test_rollback_with_nothing_older_changes_nothing(server: Server) -> None:
    assert server.release("rollback").returncode != 0
    assert server.page == "ropaca one"


@pytest.mark.parametrize(
    ("page", "build"),
    [
        ("ropaca two", "exit 1"),
        ("something else", 'mkdir "$1"; cp index.html "$1"'),
        ("ropaca two", 'mkdir "$1"; cp index.html "$1"; ln -s /etc/passwd "$1/link"'),
    ],
    ids=["build fails", "wrong page", "link to another folder"],
)
def test_a_bad_build_never_goes_live(server: Server, page: str, build: str) -> None:
    server.commit(page, build)
    assert server.release("update").returncode != 0
    assert server.page == "ropaca one"
    assert len(server.names) == 1
    assert not list((server.root / "shared").glob("build-*"))


def test_a_commit_that_is_not_on_main_is_refused(server: Server) -> None:
    server.git("switch", "-q", "-c", "other")
    server.commit("ropaca from elsewhere")
    assert server.release("update").returncode != 0
    assert server.page == "ropaca one"


def test_an_older_commit_never_replaces_a_newer_one(server: Server) -> None:
    """While CI runs again for the live commit, GitHub names the one before it."""
    older = server.git("rev-parse", "HEAD")
    server.commit("ropaca two")
    server.release("update")
    server.passed(older)
    assert server.release("update").returncode == 0
    assert server.page == "ropaca two"


def test_what_a_stopped_build_left_behind_is_removed(server: Server) -> None:
    left = server.root / "shared/build-stopped"
    left.mkdir()
    (left / "source.tar").write_text("half of it")
    server.commit("ropaca two")
    server.release("update")
    assert server.page == "ropaca two"
    assert not left.exists()


def test_only_the_last_five_releases_are_kept(server: Server) -> None:
    # Older releases, so the test doesn't have to wait for the clock.
    for day in range(1, 7):
        old = server.root / "releases" / f"2020010{day}T000000Z-{day:012}"
        old.mkdir()
    server.commit("ropaca two")
    server.release("update")
    assert len(server.names) == 5
    assert server.page == "ropaca two"
