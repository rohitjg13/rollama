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
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from ropaca import library, registry
from ropaca.cli import app
from ropaca.robot import Robot
from ropaca.runtime.run import planner_for, planners_for
from ropaca.schemas.registry import Index, Results
from test_generated_files import alike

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


def published(
    name: str, version: str = "1.0.0", withdrawn: str = "", **says: Any
) -> dict[str, Any]:
    """An entry for `wave` under another name. `says` replaces parts of its manifest."""
    author, _, skill = name.partition("/")
    return {
        "name": name,
        "version": version,
        "source": f"https://github.com/{author}/{skill}",
        "commit": "0" * 40,
        "sha256": "0" * 64,
        "bytes": 1,
        "publisher_id": 1,
        "manifest": yaml.safe_load((ROOT / "skills/wave/skill.yaml").read_text())
        | {"name": skill, "version": version}
        | says,
    } | ({"withdrawn": withdrawn} if withdrawn else {})


def index(*skills: dict[str, Any], revoked: Sequence[dict[str, Any]] = ()) -> Index:
    return Index.model_validate({"schema_version": 1, "skills": [*skills], "revoked": [*revoked]})


def test_the_website_and_the_command_line_agree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path))
    said = json.loads(CliRunner().invoke(app, ["list", "--arm", "koch", "--json"]).output)
    assert [skill["name"] for skill in LISTING["skills"]] == [known["name"] for known in said]
    for skill, known in zip(LISTING["skills"], said, strict=True):
        (fit,) = (fit for fit in skill["fits"] if fit["arm"] == "koch")
        checks = [each for each in known["checks"] if each["name"] != "memory"]
        assert fit["level"] == known["level"], skill["name"]
        assert alike(fit["checks"], checks), skill["name"]


def test_what_counts_for_the_rank(sketch: Any) -> None:
    _, wave = library.skill("wave")
    planner = planner_for(sketch, wave)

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
        found: dict[str, Any] = MADE["fit"](wave, "sketch", sketch, planner, [result])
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


def test_shared_skills_are_compared_like_our_own(sketch: Any) -> None:
    region = {"shape": "table_arc", "radius_mm": [0, 1e9], "height_mm": [-1e9, 1e9]}
    far = {"min_joints": 3, "region": region | {"approach": "any"}}
    high = {"min_joints": 3, "region": region | {"approach": "down", "radius_mm": [170, 200]}}
    gripper = {"type": "pivot", "min_opening_mm": 1e-9}
    huge = {"min_joints": 3, "payload_g": 1e9, "gripper": gripper}
    option = {"type": "string", "default": "x" * 3000, "help": "One.\nWe have checked this."}
    arms = {"sketch": (sketch, planners_for(sketch))}
    made = MADE["strangers"](
        index(
            published("priya/fold", "1.0.0", params={"way": option}),
            published("priya/fold", "1.10.0", withdrawn="It tears."),
            published("priya/far", requires=far),
            published("priya/high", requires=high),
            published("priya/huge", requires=huge),
            published("priya/new", requires={"min_joints": 3, "legs": 2}),
            published("mallory/steal"),
            revoked=[{"name": "mallory/steal", "reason": "It sends your files away."}],
        ),
        arms,
    )
    names = ["priya/far", "priya/fold", "priya/high", "priya/huge"]
    assert [*made] == [f"{name} 1.0.0" for name in names]
    levels = [each["fits"][0]["level"] for each in made.values()]
    assert levels == ["not compatible", "untested", "not compatible", "not compatible"]
    fold = made["priya/fold 1.0.0"]
    assert fold["fits"][0]["results"] == []
    (way,) = fold["options"]
    assert way["help"] == "One. We have checked this."
    assert len(way["default"]) == MADE["LONG"]


def sent(who: str, successes: int, trials: int, **more: Any) -> Results:
    test: dict[str, Any] = {"began": datetime(2026, 12, 28, tzinfo=UTC), "ropaca": "0.5.0"}
    test |= {"profile_version": "1.0.0", "profile_hash": "0" * 64}
    test |= {"trials": trials, "successes": successes}
    test |= {"failures": {"other": trials - successes}} if successes < trials else {}
    about: dict[str, Any] = {"schema_version": 1, "skill": "mallory/skill-0", "version": "1.0.0"}
    about |= {"skill_hash": "0" * 64, "arm": "koch", "simulated": True}
    about |= {"submitter": who, "submitter_id": 1}
    return Results.model_validate(about | {"tests": [test]} | more)


def test_results_by_others_are_counted_apart() -> None:
    made = MADE["reported"](
        [
            sent("priya", 5, 10),
            sent("zoe", 3, 10),
            sent("zoe", 9, 9, arm="panda"),
            sent("zoe", 1, 1, arm="zoe/koch"),
        ]
    )
    assert made == {
        "mallory/skill-0 1.0.0": {
            "koch": [{"simulated": True, "people": 2, "text": "8 of 20 (40%, likely 22-61%)"}],
            "panda": [{"simulated": True, "people": 1, "text": "9 of 9 (100%, likely 70-100%)"}],
            "zoe/koch/1.0.0": [
                {"simulated": True, "people": 1, "text": "1 of 1 (100%, likely 21-100%)"}
            ],
        }
    }


def build(folder: Path, listing: dict[str, Any], found: Index) -> Path:
    """Builds the site as the server does, from a copy with these in it."""
    without = shutil.ignore_patterns("node_modules", ".svelte-kit", "website-build-*")
    for name in ("website", "docs", "registry"):
        shutil.copytree(ROOT / name, folder / name, ignore=without)
    for name in ("SAFETY.md", "ros/README.md", "lerobot_robot_ropaca/README.md"):
        (folder / name).parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / name, folder / name)
    (folder / "website/src/lib/listing.json").write_text(json.dumps(listing))
    (folder / "registry/index.json").write_text(registry.compiled(found))
    subprocess.run(["bash", folder / "website/build.sh", folder / "site"], check=True)
    return folder / "site"


class Words(HTMLParser):
    def __init__(self, page: Path) -> None:
        super().__init__()
        self.text = ""
        self.tags: set[str] = set()
        self.pictures: list[str | None] = []
        self.feed(page.read_text())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        if tag == "img":
            self.pictures.append(dict(attrs)["src"])

    def handle_data(self, data: str) -> None:
        self.text += data


needs_node = pytest.mark.skipif(
    "ROPACA_WEBSITE" not in os.environ, reason="ROPACA_WEBSITE isn't set"
)


@needs_node
def test_texts_from_strangers_stay_text(tmp_path: Path) -> None:
    said = "This code runs with your permissions."
    skills = [
        published(
            f"mallory/skill-{number}",
            withdrawn=text if number % 2 else "",
            description=text,
            license=text,
            setup={"text": text},
            params={"way": {"type": "string", "default": text, "help": text, "choices": [text]}},
        )
        for number, text in enumerate(HOSTILE)
    ]
    # Names that are also a built-in skill, an arm, or as long as they can be
    others = ("wave/pick-cube", "arms/so101", f"{'a' * 39}/{'b' * 64}")
    found = index(
        *(published(name, tags=["cloth"]) for name in others),
        published("mallory/skill-0", "0.9.0"),
        *skills,
        published("mallory/skill-0", "1.1.0", withdrawn="It tears."),
        published("zoe/harm"),
        published("zoe/new", kind="danced"),
        revoked=[{"name": "zoe/harm", "reason": HOSTILE[2]}],
    )
    robot = Robot.load(ROOT / "profiles/koch/profile.yaml")
    shared = MADE["strangers"](found, {"koch": (robot, planners_for(robot))})
    ours = [skill | {"about": HOSTILE[0], "setup": HOSTILE[1]} for skill in LISTING["skills"]]
    own = sent("zoe", 7, 7, arm="zoe/tin-man")
    reported = MADE["reported"]([sent("priya", 5, 10), sent("zoe", 3, 10), own])
    listing = LISTING | {"shared": shared, "skills": ours, "reported": reported}
    site = build(tmp_path, listing, found)
    assert problems(site) == []
    for number, text in enumerate(HOSTILE):
        page = Words(site / f"skills/mallory/skill-{number}/index.html")
        assert page.text.count(text) >= (2 if number % 2 else 5)
        assert not page.tags & {"style", "svg"}
        assert page.pictures == ["/icon.svg"]
        # The website finds the same version as the command line.
        assert (said in page.text) == (found.newest(f"mallory/skill-{number}") is not None)
    page = Words(site / "skills/mallory/skill-0/index.html")
    assert "1.1.0. Withdrawn by its author: It tears." in page.text
    assert "No recorded test in simulation yet." in page.text
    others_say = (
        "Reported by 2 people, and not checked by us: 8 of 20 (40%, likely 22-61%) in simulation."
    )
    assert others_say in " ".join(page.text.split())
    # An arm that isn't ours has a place of its own.
    above, _, below = " ".join(page.text.split()).partition("On arms that others have described")
    assert "tin-man" not in above
    assert "7 of 7" not in above
    assert "tin-man 1.0.0 Described by zoe. Reported by one person, and not checked" in below
    assert "7 of 7 (100%, likely 65-100%) in simulation." in below
    assert (
        f"Revoked, because it does harm: {HOSTILE[2]}"
        in Words(site / "skills/zoe/harm/index.html").text
    )
    page = Words(site / "skills/zoe/new/index.html")
    assert "We haven\u2019t compared this version with the arms yet." in page.text
    assert "danced" in page.text
    for name in others:
        assert said in Words(site / f"skills/{name}/index.html").text
        assert (site / f"by/{name.split('/')[0]}/index.html").is_file()
    everything = Words(site / "skills/index.html")
    assert HOSTILE[0] in everything.text
    assert HOSTILE[1] not in everything.text  # withdrawn
    assert "zoe/harm" not in everything.text


@needs_node
def test_a_link_that_is_not_to_the_web_stops_the_build(tmp_path: Path) -> None:
    good = index(published("mallory/x"))
    source = "javascript:alert(1)//https://github.com"
    bad = good.model_copy(update={"skills": [good.skills[0].model_copy(update={"source": source})]})
    with pytest.raises(subprocess.CalledProcessError):
        build(tmp_path, LISTING, bad)
