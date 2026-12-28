#!/usr/bin/env python3
"""Put the website live from `main`, or take it back a step.

Runs on the server as the `ropaca` user, with Python 3.11 or later and nothing installed.

    release.py update      build the newest commit on main that passed CI, unless it is already live
    release.py rollback    return to the previous release, and skip the bad commit from now on
"""

import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

GITHUB = "rohitjg13/ropaca"
ROOT = Path(os.environ.get("ROPACA_ROOT", "/srv/ropaca"))
REPO = os.environ.get("ROPACA_REPO", f"https://github.com/{GITHUB}.git")
# `event=push` leaves out pull requests, so a stranger's code is never built here.
RUNS = os.environ.get(
    "ROPACA_RUNS",
    f"https://api.github.com/repos/{GITHUB}/actions/workflows/ci.yml/runs"
    "?branch=main&event=push&status=success&per_page=1",
)
KEEP = 5
MAX_MB = 200

RELEASES = ROOT / "releases"
SHARED = ROOT / "shared"
CURRENT = ROOT / "current"
SKIP = SHARED / "skip"


def run(*command: str | Path) -> None:
    subprocess.run(command, check=True)


def releases() -> list[Path]:
    """Every release, oldest first. Names start with the time they were built."""
    return sorted(RELEASES.iterdir())


def commit_of(release: Path) -> str:
    return str(json.loads((release / "build.json").read_text())["commit"])


def newest_passing_commit() -> str | None:
    with urllib.request.urlopen(RUNS, timeout=30) as reply:
        runs = json.load(reply)["workflow_runs"]
    return runs[0]["head_sha"] if runs else None


def is_older(git: Path, commit: str, than: str) -> bool:
    command = ("git", "-C", git, "merge-base", "--is-ancestor", commit, than)
    return subprocess.run(command).returncode == 0


def go_live(release: Path) -> None:
    """Switch the `current` link in one step, so no visitor sees a half-finished site."""
    link = ROOT / "current.new"
    link.unlink(missing_ok=True)
    link.symlink_to(release.relative_to(ROOT))
    link.replace(CURRENT)
    print(f"Live: {release.name}")


def check(site: Path) -> None:
    files = list(site.rglob("*"))
    if any(f.is_symlink() for f in files):
        sys.exit("Refused: the build contains a symbolic link.")
    if sum(f.stat().st_size for f in files) > MAX_MB * 1024 * 1024:
        sys.exit(f"Refused: the build is larger than {MAX_MB} MB.")
    if "ropaca" not in (site / "index.html").read_text():
        sys.exit("Refused: the home page looks wrong.")


def update() -> None:
    commit = newest_passing_commit()
    if commit is None or (CURRENT.exists() and commit == commit_of(CURRENT)):
        return
    if SKIP.exists() and commit in SKIP.read_text().split():
        return

    git = SHARED / "repo.git"
    if not git.exists():
        run("git", "init", "--quiet", "--bare", git)
    run("git", "-C", git, "fetch", "--quiet", REPO, "+refs/heads/main:refs/heads/main")
    # Only commits that are really on main, whatever the web answer said.
    run("git", "-C", git, "merge-base", "--is-ancestor", commit, "main")
    # While CI runs again for the live commit, the newest one that passed is an older one.
    if CURRENT.exists() and is_older(git, commit, commit_of(CURRENT)):
        return

    for stopped in SHARED.glob("build-*"):  # systemd ended an earlier build before it could tidy up
        shutil.rmtree(stopped)
    with tempfile.TemporaryDirectory(dir=SHARED, prefix="build-") as folder:
        source, site = Path(folder, "source"), Path(folder, "site")
        source.mkdir()
        archive = Path(folder, "source.tar")
        run("git", "-C", git, "archive", "--output", archive, commit)
        run("tar", "-xf", archive, "-C", source)
        run("bash", source / "website/build.sh", site)
        check(site)
        now = datetime.now(UTC)
        build = {"commit": commit, "built_at": now.isoformat(timespec="seconds")}
        (site / "build.json").write_text(json.dumps(build))
        release = RELEASES / f"{now:%Y%m%dT%H%M%S.%f}-{commit[:12]}"
        site.rename(release)

    go_live(release)
    for old in releases()[:-KEEP]:
        shutil.rmtree(old)


def rollback() -> None:
    live = CURRENT.resolve()
    older = [release for release in releases() if release.name < live.name]
    if not older:
        sys.exit("There is no older release to return to.")
    # ropaca downloads this one. In an older one, some harmful robot skills aren't revoked yet.
    if (index := live / "index/v1.json").is_file():
        (older[-1] / "index").mkdir(exist_ok=True)
        shutil.copy(index, older[-1] / "index/v1.json")
    with SKIP.open("a") as skip:
        skip.write(commit_of(live) + "\n")
    go_live(older[-1])


def main() -> None:
    actions = {"update": update, "rollback": rollback}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit(__doc__)
    with (SHARED / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        actions[sys.argv[1]]()


if __name__ == "__main__":
    main()
