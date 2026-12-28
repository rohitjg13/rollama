#!/usr/bin/env python3
"""Write the files that are made from others: the JSON Schemas in docs/schemas, which let editors
check and complete the YAML files, the copy of the guide that belongs to the agent skill, the index
of shared skills, which the website publishes, and what the website says about skills and arms."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ropaca import library, matcher, registry
from ropaca.cli.real import ONLY_SIMULATED
from ropaca.matcher import Level, Trials
from ropaca.robot import Robot
from ropaca.runtime.planner import Planner
from ropaca.runtime.run import planners_for
from ropaca.schemas import Skill
from ropaca.schemas.base import major
from ropaca.schemas.profile import PROFILE
from ropaca.schemas.registry import ENTRY, INDEX, RESULTS, REVOKED, Index, Results
from ropaca.schemas.skill import SKILL, LearnedSkill, Param

ROOT = Path(__file__).parents[1]
GUIDE = ROOT / "docs/write-a-skill.md"
ONLINE = "https://github.com/rohitjg13/ropaca/blob/main/"

# From last to first in a list that is made for one arm. A shared skill that isn't compared yet
# stands between the first two. The website's script gives it a 1.
RANKS = (Level.NOT_COMPATIBLE, Level.UNRELIABLE, Level.UNTESTED, Level.VERIFIED)

type Arms = dict[str, tuple[Robot, Callable[[Skill | None], Planner]]]

LONG = 200  # letters of a text by a stranger that the website shows

FINGERS = {
    "two_finger": "A gripper with two fingers",
    "parallel": "A gripper with two fingers that both move",
    "pivot": "A gripper with one finger that swings towards the other",
}
FEEDBACK = {"position": "their position", "position_and_load": "their position and load"}


def schemas() -> dict[Path, str]:
    formats = {
        "profile": PROFILE.json_schema(),
        "skill": SKILL.json_schema(),
        "entry": ENTRY.json_schema(),
        "results": RESULTS.json_schema(),
        "revoked": REVOKED.json_schema(),
        "index": INDEX.json_schema(),
    }
    return {
        ROOT / f"docs/schemas/{name}.schema.json": json.dumps(
            {"$schema": "https://json-schema.org/draft/2020-12/schema", **schema}, indent=2
        )
        + "\n"
        for name, schema in formats.items()
    }


def guide() -> dict[Path, str]:
    """People install the agent skill without the rest, so its links have to work alone."""

    def online(link: re.Match[str]) -> str:
        path, _, heading = link[1].partition("#")
        target = (GUIDE.parent / path).resolve().relative_to(ROOT)
        return f"]({ONLINE}{target}{'#' + heading if heading else ''})"

    text = re.sub(r"\]\((?!https?:|#)([^)]+)\)", online, GUIDE.read_text())
    return {ROOT / "agent-skills/ropaca-skill-maker/references" / GUIDE.name: text}


def index() -> dict[Path, str]:
    made = registry.combine(ROOT / "registry")
    return {ROOT / "registry/index.json": registry.compiled(made)}


def website(shared: Index) -> dict[Path, str]:
    """The website's server has no Python, so the site only shows what is decided here."""
    results = json.loads((ROOT / "docs/results.json").read_text())
    robots: Arms = {}
    for file in sorted(ROOT.glob("profiles/*/profile.yaml")):
        robot = Robot.load(file)
        robots[file.parent.name] = robot, planners_for(robot)
    found = {
        "skills": [
            built_in(file, robots, results) for file in sorted(ROOT.glob("skills/*/skill.yaml"))
        ],
        "shared": strangers(shared, robots),
        "reported": reported(registry.results(ROOT / "registry")),
        "arms": [arm(name, robot, planner(None)) for name, (robot, planner) in robots.items()],
    }
    text = json.dumps(found, indent=1, ensure_ascii=False) + "\n"
    return {ROOT / "website/src/lib/listing.json": text}


def built_in(file: Path, robots: Arms, results: list[dict[str, Any]]) -> dict[str, Any]:
    folder, skill = library.read(file)
    readme = (folder / "README.md").read_text()
    command = re.search(rf"^ +(ropaca run {skill.name}\b.*)$", readme, re.M)
    fields = ("name", "version", "kind", "description", "tags", "license")
    return {
        **{field: getattr(skill, field) for field in fields},
        "about": _first_words(readme),
        "source": f"https://github.com/rohitjg13/ropaca/tree/main/skills/{skill.name}",
        "command": command[1] if command else f"ropaca run {skill.name} --help",
        "clip": (ROOT / f"website/static/{skill.name}-still.webp").is_file(),
        **compared(skill, robots, results),
    }


def strangers(shared: Index, robots: Arms) -> dict[str, Any]:
    """The same about shared skills, for the versions that people get now. The website takes all
    else from the index itself, so that a new one has its page even before this is made again."""
    found = {}
    for name in sorted({each.name for each in shared.skills}):
        newest = shared.newest(name)
        if newest and (skill := newest.skill):
            # We have no results of theirs, and say so.
            found[f"{name} {newest.version}"] = _short(compared(skill, robots, []))
    return found


def reported(sent: list[Results]) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """What others have sent, for each version and arm. It never counts with our own results."""
    alike: dict[tuple[str, str, bool], list[Results]] = {}
    for each in sent:
        alike.setdefault((f"{each.skill} {each.version}", each.arm, each.simulated), []).append(
            each
        )
    found: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for (skill, arm, simulated), those in sorted(alike.items()):
        tests = [test for each in those for test in each.tests]
        count = Trials(sum(test.successes for test in tests), sum(test.trials for test in tests))
        about = {"simulated": simulated, "people": len(those), "text": str(count)}
        found.setdefault(skill, {}).setdefault(arm, []).append(about)
    return found


def compared(skill: Skill, robots: Arms, results: list[dict[str, Any]]) -> dict[str, Any]:
    """What its manifest says, next to what the arms have."""
    dreams = isinstance(skill, LearnedSkill) and skill.trained_on.simulated
    return {
        "setup": skill.setup.text if skill.setup else None,
        "warning": ONLY_SIMULATED if dreams else None,
        "simulated": skill.simulation.supported,
        "needs": needs(skill),
        "options": [_option(name, param) for name, param in skill.params.items()],
        "fits": [
            fit(skill, name, robot, planner(skill), results)
            for name, (robot, planner) in robots.items()
        ],
    }


def fit(
    skill: Skill, arm: str, robot: Robot, planner: Planner, results: list[dict[str, Any]]
) -> dict[str, Any]:
    """Whether the skill suits the arm, and how often it has worked there."""
    checks = matcher.compare(skill, planner)
    # What this computer has says nothing about the one of a visitor.
    checks = [check for check in checks if check.name != "memory"]
    # As in the README: with the true positions, nobody had to find anything in a picture.
    mine = [
        each
        for each in results
        if (each["skill"], each["arm_model"]) == (skill.name, robot.profile.model)
        and not each["true_positions"]
    ]
    totals = {}
    for simulated in (True, False):
        # Results belong to this version of a skill, and to a major version of a profile.
        counted = [
            each
            for each in mine
            if each["simulated"] is simulated
            and each["skill_version"] == skill.version
            and major(each["profile_version"]) == robot.profile.major_version
        ]
        totals[simulated] = Trials(
            sum(each["worked"] for each in counted), sum(each["trials"] for each in counted)
        )
    simulation, real = totals[True], totals[False]
    level = matcher.level(checks, real)
    known = real if real.total >= matcher.ENOUGH else simulation
    return {
        "arm": arm,
        "level": level,
        "rank": round(RANKS.index(level) + (known.likely[0] if known.total else 0), 4),
        "checks": [{"name": check.name, "ok": check.ok, "text": check.text} for check in checks],
        "simulation": str(simulation) if simulation.total else None,
        "real": str(real) if real.total else None,
        "results": [_result(each, skill) for each in mine],
    }


def needs(skill: Skill) -> list[str]:
    """What the matcher compares with an arm, in words."""
    wants = skill.requires
    found = [f"At least {wants.min_joints} joints"]
    if isinstance(skill, LearnedSkill):
        found.append(f"The kind of arm that it learned on: {', '.join(skill.trained_on.arms)}")
    if wants.gripper:
        fingers = FINGERS[wants.gripper.type]
        found.append(f"{fingers}, which opens at least {wants.gripper.min_opening_mm:g} mm")
    if wants.payload_g:
        found.append(f"Strength to carry {wants.payload_g:g} g")
    if region := wants.region:
        (near, far), (right, left) = region.radius_mm, region.angle_deg
        way = " with the hand pointing straight down" if region.approach == "down" else ""
        found.append(
            f"Reach: from {near / 10:g} to {far / 10:g} cm away{way}, "
            f"from {_side(right)} to {_side(left)}"
        )
    for camera in wants.cameras:
        found.append(f"A {camera.role} camera with {camera.min_width}x{camera.min_height} pixels")
    if wants.feedback != "none":
        found.append(f"Motors that report {FEEDBACK[wants.feedback]}")
    if wants.compute.gpu != "none":
        found.append("A GPU" + (", if you have one" if wants.compute.gpu == "helpful" else ""))
    if "ram_gb" in wants.compute.model_fields_set:
        found.append(f"A computer with {wants.compute.ram_gb:g} GB of memory")
    return found


def arm(name: str, robot: Robot, planner: Planner) -> dict[str, Any]:
    profile = robot.profile
    reach = matcher.picks_up(planner)
    return {
        "name": name,
        "title": profile.display_name,
        "joints": len(profile.joints),
        "gripper": FINGERS[profile.gripper.type],
        "opens_mm": round(profile.gripper.max_opening_mm),
        "lifts_g": round(profile.limits.payload_g),
        "lifts_source": profile.limits.payload_source,
        "reach_cm": [round(each * 100) for each in reach] if reach else None,
        "real": profile.controller.backend != "sim",
        "picture": (ROOT / f"website/static/arms/{name}.webp").is_file(),
        "origin": origin(name),
    }


def origin(name: str) -> dict[str, str] | None:
    """Whose design it is, from the list of what we have from others."""
    text = (ROOT / "THIRD_PARTY.md").read_text()
    section = next((each for each in text.split("\n## ") if f"](profiles/{name})" in each), "")
    for kind in ("Original design", "Source"):
        if found := re.search(rf"^- \*\*{kind}:\*\* (.*?)(?=^- |\Z)", section, re.S | re.M):
            words = " ".join(found[1].split())
            if link := re.search(r"\[`?(.*?)`?\]\((https://[^)\s]+)\)", words):
                by = words[: link.start()].strip().removesuffix(",").removesuffix(", folder")
                return {"kind": kind, "by": by, "name": link[1], "link": link[2]}
    return None


def _short(value: Any) -> Any:
    """All texts in it on one line, and not longer than the website shows them."""
    if isinstance(value, dict):
        return {name: _short(each) for name, each in value.items()}
    if isinstance(value, list):
        return [_short(each) for each in value]
    if isinstance(value, str):
        text = " ".join(value.split())
        return text if len(text) <= LONG else f"{text[: LONG - 1]}\N{HORIZONTAL ELLIPSIS}"
    return value


def _first_words(readme: str) -> str | None:
    """The paragraph below the title, as plain text."""
    paragraph = readme.split("\n\n")[1] if "\n\n" in readme else ""
    if not paragraph[:1].isalpha():
        return None
    return " ".join(re.sub(r"\[(.*?)\]\(.*?\)|[`*]", r"\1", paragraph).split())


def _option(name: str, param: Param) -> dict[str, Any]:
    bounds = [
        f"{words} {limit:g}"
        for words, limit in (("at least", param.min), ("at most", param.max))
        if limit is not None
    ]
    return {
        "name": f"--{name.replace('_', '-')}",
        "help": param.help,
        "default": None if param.required else str(param.default),
        "allowed": ", ".join(bounds or param.choices or []) or None,
    }


def _result(result: dict[str, Any], skill: Skill) -> dict[str, Any]:
    usual = {name: param.default for name, param in skill.params.items()}
    changed = [f"{k} {v}" for k, v in result["params"].items() if usual.get(k) != v]
    if result["skill_version"] != skill.version:
        changed.append(f"version {result['skill_version']}")
    return {
        "simulated": result["simulated"],
        "with": ", ".join(changed),
        "text": str(Trials(result["worked"], result["trials"])),
        "date": result["date"],
    }


def _side(angle: float) -> str:
    if not angle:
        return "straight ahead"
    return f"{abs(angle):g} degrees to its {'right' if angle < 0 else 'left'}"


def files() -> dict[Path, str]:
    return {**schemas(), **guide(), **index(), **website(registry.combine(ROOT / "registry"))}


if __name__ == "__main__":
    for path, text in files().items():
        path.write_text(text)
        print(f"Wrote {path}")
