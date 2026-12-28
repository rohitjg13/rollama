"""GitHub and Hugging Face, played by folders, two small programs and a server on this computer.
Nothing here can reach the real ones: Git may only use files, and `gh` and `hf` are ours."""

import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ropaca import installing

UPSTREAM = "rohitjg13/ropaca"

GH = """
import json, os, subprocess, sys
from pathlib import Path
place = Path(os.environ["ONLINE"])
state = json.loads((place / "state.json").read_text())
words = sys.argv[1:]
state["asked"].append(words)
(place / "state.json").write_text(json.dumps(state))
def ends(what):
    print(what, file=sys.stderr)
    sys.exit(1)
if not state["login"]:
    ends("To get started with GitHub CLI, please run:  gh auth login")
assert words[:3] == ["api", "--hostname", "github.com"] and words[3] == "--method", words
method, path, rest = words[4], words[5], words[6:]
fields = dict(each.split("=", 1) for each in rest[1::2])
assert set(rest[::2]) <= {"-f"}, rest
if method != "GET" and state["broken"] in path and state["broken"]:
    ends("gh: Something went wrong (HTTP 502)")
def git(*words):
    subprocess.run(["git", *words], check=True, capture_output=True)
def repo(name):
    folder = place / "github" / f"{name}.git"
    if not folder.exists():
        ends("gh: Not Found (HTTP 404)")
    return {"full_name": name, "private": name in state["private"], "archived": False}
match method, path.split("/"):
    case "GET", ["user"]:
        answer = {"login": state["login"], "id": state["id"]}
    case "GET", ["repos", owner, name]:
        answer = repo(f"{owner}/{name}")
    case "POST", ["user", "repos"]:
        git("init", "-q", "--bare", "-b", "main",
            str(place / "github" / state["login"] / f"{fields['name']}.git"))
        answer = repo(f"{state['login']}/{fields['name']}")
    case "POST", ["repos", owner, name, "forks"]:
        assert owner != state["login"]
        copy = place / "github" / state["login"] / f"{name}.git"
        if not copy.exists():
            git("clone", "-q", "--bare", str(place / "github" / owner / f"{name}.git"), str(copy))
        answer = repo(f"{state['login']}/{name}")
    case "GET", ["repos", _, _, "pulls"]:
        answer = [pull for pull in state["pulls"] if pull["head"] == fields["head"]]
    case "POST", ["repos", owner, name, "pulls"]:
        url = f"https://github.com/{owner}/{name}/pull/{len(state['pulls']) + 1}"
        answer = {**fields, "html_url": url}
        state["pulls"].append(answer)
        (place / "state.json").write_text(json.dumps(state))
    case _:
        raise SystemExit(f"What is {words}?")
print(json.dumps(answer))
"""

HF = """
import fnmatch, hashlib, json, os, shutil, sys
from pathlib import Path
place = Path(os.environ["ONLINE"])
match sys.argv[1:]:
    case ["auth", "whoami", "--format", "json"]:
        print(json.dumps({"user": "priya-hf", "orgs": None}))
    case ["upload", repository, folder, ".", *options]:
        there = place / "hub" / repository
        wanted = [value for name, value in zip(options, options[1:]) if name == "--include"]
        for file in Path(folder).rglob("*"):
            name = file.relative_to(folder)
            if file.is_file() and any(fnmatch.fnmatch(str(name), each) for each in wanted):
                (there / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(file, there / name)
        files = sorted(there.rglob("*.*"))
        digest = hashlib.sha1(b"".join(each.read_bytes() for each in files)).hexdigest()
        there.with_suffix(".commit").write_text(digest)
    case words:
        raise SystemExit(f"What is {words}?")
"""


class Online:
    def __init__(self, place: Path) -> None:
        self.place = place
        place.mkdir()
        self.change(login="Priya", id=4711, private=[], pulls=[], asked=[], broken="")
        for name, code in (("gh", GH), ("hf", HF)):
            program = place / "bin" / name
            program.parent.mkdir(exist_ok=True)
            program.write_text(f"#!{sys.executable}\n{code}")
            program.chmod(0o755)
        online = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                page = online.page(urlparse(self.path).path)
                self.send_response(200 if page is not None else 404)
                self.end_headers()
                self.wfile.write(page or b"")

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"

    @property
    def state(self) -> dict[str, Any]:
        state: dict[str, Any] = {}
        if (self.place / "state.json").exists():
            state = json.loads((self.place / "state.json").read_text())
        return state

    def change(self, **new: Any) -> None:
        (self.place / "state.json").write_text(json.dumps(self.state | new))

    @property
    def writes(self) -> list[str]:
        """What `gh` was asked to change."""
        return [words[5] for words in self.state["asked"] if words[4] != "GET"]

    def bare(self, name: str) -> Path:
        return self.place / "github" / f"{name}.git"

    def page(self, path: str) -> bytes | None:
        match path.strip("/").split("/"):
            case ["api", "models", owner, name, "revision", "main"]:
                commit = self.place / f"hub/{owner}/{name}.commit"
                return json.dumps({"sha": commit.read_text()}).encode() if commit.exists() else None
            case ["api", "models", owner, name, "tree", _]:
                folder = self.place / "hub" / owner / name
                return json.dumps(
                    [self._listed(folder, each) for each in folder.iterdir()]
                ).encode()
            case [owner, name, commit]:
                command = ["git", "archive", "--format=zip", f"--prefix={name}-{commit}/", commit]
                done = subprocess.run(
                    command, cwd=self.bare(f"{owner}/{name}"), capture_output=True
                )
                return done.stdout if done.returncode == 0 else None
        return None

    def _listed(self, folder: Path, file: Path) -> dict[str, Any]:
        small = git(folder, "hash-object", "--no-filters", str(file)).strip()
        listed: dict[str, Any] = {"path": file.name, "oid": small}
        if file.suffix == ".safetensors":
            from hashlib import sha256

            listed["lfs"] = {"oid": sha256(file.read_bytes()).hexdigest()}
        return listed

    def merge(self, branch: str, of: str = "Priya/ropaca") -> None:
        """What a maintainer does."""
        git(self.bare(UPSTREAM), "fetch", "-q", "-f", str(self.bare(of)), f"{branch}:main")

    def copy(self, to: Path, branch: str = "main", of: str = UPSTREAM) -> Path:
        git(self.place, "clone", "-q", "-b", branch, str(self.bare(of)), str(to))
        return to

    def show(self, branch: str, file: str, of: str = "Priya/ropaca") -> str:
        return git(self.bare(of), "show", f"{branch}:{file}")

    @property
    def first(self) -> str:
        """For a program of its own."""
        return (
            "from ropaca import installing, publishing\n"
            f"installing.ARCHIVE = {installing.ARCHIVE!r}\n"
            f"publishing.HUB, publishing.PAUSE = {self.address!r}, 0\n"
        )


def git(folder: Path, *words: str) -> str:
    who = ["-c", "user.name=Someone", "-c", "user.email=someone@example.com"]
    return subprocess.run(
        ["git", *who, *words], cwd=folder, check=True, capture_output=True, text=True
    ).stdout
