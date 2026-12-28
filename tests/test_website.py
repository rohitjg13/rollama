"""What the website says about robot skills and arms, and what it does with texts from strangers.

Building it needs Node 22.17 and downloads packages, so this only happens if ROPACA_WEBSITE is
set."""

import json
import os
import runpy
import shutil
import subprocess
import sys
from collections.abc import Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from ropaca import library
from ropaca.cli import app
from ropaca.schemas.registry import Index

sys.path.append(str(Path(__file__).parents[1] / "scripts"))
from check_website import ROOT, problems

MADE = runpy.run_path(str(ROOT / "scripts/make_files.py"))
LISTING = json.loads((ROOT / "website/src/lib/listing.json").read_text())

HOSTILE = [
    "<script>alert(1)</script>",
    "<img src=x onerror=alert(1)>",
    '"><svg onload=alert(1)>',
    "</p></li></ul></main><style>*{display:none}</style>",
    "{@html '<b>x</b>'} ${alert(1)} {{7*7}}",
    "[x](javascript:alert(1)) &lt;b&gt; <!--",
    "W" * 200,
]


def published(name: str, version: str = "1.0.0", **more: Any) -> dict[str, Any]:
    author, _, skill = name.partition("/")
    return {
        "name": name,
        "version": version,
        "kind": "coded",
        "description": "Fold a towel",
        "license": "MIT",
        "source": f"https://github.com/{author}/{skill}",
        "commit": "0" * 40,
        "sha256": "0" * 64,
        "bytes": 1,
        "publisher_id": 1,
    } | more


def index(*skills: dict[str, Any], revoked: Sequence[dict[str, Any]] = ()) -> Index:
    return Index.model_validate({"schema_version": 1, "skills": [*skills], "revoked": [*revoked]})


def test_the_website_and_the_command_line_agree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path))
    assert [skill["name"] for skill in LISTING["skills"]] == library.built_in_skills()
    for skill in LISTING["skills"]:
        said = CliRunner().invoke(app, ["check", skill["name"], "--arm", "koch", "--json"])
        (fit,) = (fit for fit in skill["fits"] if fit["arm"] == "koch")
        known = json.loads(said.output)
        checks = [each for each in known["checks"] if each["name"] != "memory"]
        assert (fit["level"], fit["checks"]) == (known["level"], checks), skill["name"]


def test_what_counts_for_the_rank(sketch: Any) -> None:
    _, wave = library.skill("wave")

    def fit(worked: int, trials: int, **more: Any) -> dict[str, Any]:
        result = {
            "skill": "wave",
            "skill_version": wave.version,
            "params": {"times": 5},
            "arm_model": sketch.profile.model,
            "profile_version": sketch.profile.profile_version,
            "simulated": True,
            "true_positions": False,
            "worked": worked,
            "trials": trials,
            "date": "2026-12-28",
        } | more
        found: dict[str, Any] = MADE["fit"](wave, "sketch", sketch, [result])
        return found

    assert fit(45, 50)["rank"] > fit(2, 2)["rank"] > fit(0, 0)["rank"]
    assert fit(100, 100)["level"] == "untested"  # a simulation never makes an arm verified
    assert fit(14, 20, simulated=False)["level"] == "verified"
    assert fit(14, 20, simulated=False)["rank"] > fit(100, 100)["rank"]
    assert fit(13, 20, simulated=False)["rank"] < fit(0, 100)["rank"]
    assert fit(9, 9, true_positions=True)["results"] == []
    old = fit(9, 9, skill_version="0.0.1")
    assert old["simulation"] is None
    assert old["results"][0]["with"] == "times 5, version 0.0.1"


def test_what_it_says_about_versions_that_nobody_should_get() -> None:
    found = index(
        published("priya/fold", "1.0.0"),
        published("priya/fold", "1.10.0", withdrawn="It tears."),
        published("mallory/steal"),
        revoked=[{"name": "mallory/steal", "reason": "It sends your files away."}],
    )
    fold = MADE["shared_skill"](found, "priya/fold")
    assert (fold["version"], fold["gone"]) == ("1.0.0", None)
    assert [each["version"] for each in fold["versions"]] == ["1.10.0", "1.0.0"]
    assert fold["versions"][0]["gone"] == "Withdrawn by its author: It tears."
    steal = MADE["shared_skill"](found, "mallory/steal")
    assert steal["gone"] == "Revoked, because it does harm: It sends your files away."


def build(folder: Path, listing: dict[str, Any]) -> Path:
    """Builds the site as the server does, from a copy with this in it."""
    without = shutil.ignore_patterns("node_modules", ".svelte-kit", "website-build-*")
    for name in ("website", "docs", "registry"):
        shutil.copytree(ROOT / name, folder / name, ignore=without)
    for name in ("SAFETY.md", "ros/README.md", "lerobot_robot_ropaca/README.md"):
        (folder / name).parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / name, folder / name)
    (folder / "website/src/lib/listing.json").write_text(json.dumps(listing))
    subprocess.run(["bash", folder / "website/build.sh", folder / "site"], check=True)
    return folder / "site"


class Words(HTMLParser):
    def __init__(self, page: Path) -> None:
        super().__init__()
        self.text = ""
        self.tags: set[str] = set()
        self.feed(page.read_text())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)

    def handle_data(self, data: str) -> None:
        self.text += data


needs_node = pytest.mark.skipif(
    "ROPACA_WEBSITE" not in os.environ, reason="ROPACA_WEBSITE isn't set"
)


@needs_node
def test_texts_from_strangers_stay_text(tmp_path: Path) -> None:
    skills = [
        published(f"mallory/skill-{number}", description=text, license=text, withdrawn=gone)
        for number, text in enumerate(HOSTILE)
        for gone in (text if number % 2 else None,)
    ]
    # Names that are also a built-in skill, an arm, or as long as they can be
    others = ("wave/pick-cube", "arms/so101", f"{'a' * 39}/{'b' * 64}")
    found = index(*skills, *(published(name, tags=["cloth"]) for name in others))
    names = sorted(each.name for each in found.skills)
    shared = [MADE["shared_skill"](found, name) for name in names]
    ours = [skill | {"about": HOSTILE[0], "setup": HOSTILE[1]} for skill in LISTING["skills"]]
    site = build(tmp_path, LISTING | {"shared": shared, "skills": ours})
    assert problems(site) == []
    for number, text in enumerate(HOSTILE):
        page = Words(site / f"skills/mallory/skill-{number}/index.html")
        assert text in page.text
        assert not page.tags & {"b", "style", "svg"}
    for name in others:
        page = Words(site / f"skills/{name}/index.html")
        assert "This code runs with your permissions." in page.text
        assert (site / f"by/{name.split('/')[0]}/index.html").is_file()
    everything = Words(site / "skills/index.html")
    assert HOSTILE[0] in everything.text
    assert HOSTILE[1] not in everything.text  # withdrawn


@needs_node
def test_a_link_that_is_not_to_the_web_stops_the_build(tmp_path: Path) -> None:
    bad = MADE["shared_skill"](index(published("mallory/x")), "mallory/x")
    bad["repository"] = "javascript:alert(1)//https://github.com"
    with pytest.raises(subprocess.CalledProcessError):
        build(tmp_path, LISTING | {"shared": [bad]})
