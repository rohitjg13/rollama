#!/usr/bin/env python3
"""Write the files that are made from others: the JSON Schemas in docs/schemas, which let editors
check and complete the YAML files, the pages that explain every field in them, the copy of the guide
that belongs to the agent skill, the index of shared skills, which the website publishes, and what
the website says about skills and arms."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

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

type Node = dict[str, Any]  # a part of a JSON Schema
type Arms = dict[str, tuple[Robot, Callable[[Skill | None], Planner]]]

LONG = 200  # letters of a text by a stranger that the website shows

FINGERS = {
    "two_finger": "A gripper with two fingers",
    "parallel": "A gripper with two fingers that both move",
    "pivot": "A gripper with one finger that swings towards the other",
}
# How the pages about fields begin. The example is a whole file that works.
PAGES = {
    "skill": (
        "The fields of skill.yaml",
        "`skill.yaml` says what a robot skill needs. [Write a robot skill](write-a-skill.md) is "
        "the place to begin, and this page is for looking things up. `ropaca check ./my-skill` "
        "says what is wrong in a file of yours, and how to correct it.",
        "This one, for example, belongs to `pick-cube`",
        "skills/pick-cube/skill.yaml",
    ),
    "profile": (
        "The fields of profile.yaml",
        "`profile.yaml` describes one type of arm. `ropaca setup` writes it for a homemade arm and "
        "for one in ROS, so [you may not need this page](add-your-arm.md). `ropaca profile "
        "validate ./my-arm` says what is wrong in a file of yours, and how to correct it. "
        "[Conventions](conventions.md) explains the frames, x, y and z.",
        "This one, for example, belongs to an arm that only exists in our tests",
        "tests/arms/sketch/profile.yaml",
    ),
}
LEGEND = (
    "Fields in **bold** have to be there, and you can leave out the others. The end of a name is "
    "its unit: `_mm` is millimetres, `_deg` degrees, `_g` grams, and `_s` seconds."
)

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


def pages() -> dict[Path, str]:
    """Every field of `skill.yaml` and `profile.yaml`, for people."""
    found = {}
    for name, schema in (("skill", SKILL.json_schema()), ("profile", PROFILE.json_schema())):
        title, about, whose, example = PAGES[name]
        text = (ROOT / example).read_text()
        found[ROOT / f"docs/{name}-yaml.md"] = (
            f"# {title}\n\n{about}\n\n{LEGEND}\n\n{whose}:\n\n```yaml\n{text}```\n\n"
            f"{fields(schema)}\n\n[The same for programs](schemas/{name}.schema.json) is a JSON "
            "Schema. Many editors can check and complete a file with it.\n"
        )
    return found


def fields(schema: Node) -> str:
    """A section with a table for each group of fields in a JSON Schema."""

    def follow(node: Node) -> Node:
        choices = [each for each in node.get("anyOf", []) if each.get("type") != "null"]
        node = choices[0] if len(choices) == 1 else node
        return schema["$defs"][node["$ref"].split("/")[-1]] if "$ref" in node else node

    def group(node: Node) -> Node | None:
        """The fields inside a field, also if it is a list of such groups."""
        node = follow(node)
        for many in ("items", "additionalProperties"):
            node = follow(node[many]) if isinstance(node.get(many), dict) else node
        return node if "properties" in node or "oneOf" in node else None

    def split(node: Node) -> tuple[Node, dict[str, Node]]:
        """What all kinds of a group have in common, and what else each has. A skill, for example,
        is coded or learned."""
        if "oneOf" not in node:
            return node, {}
        which = node["discriminator"]["propertyName"]
        kinds = {each["properties"][which]["const"]: each for each in map(follow, node["oneOf"])}
        first = next(iter(kinds.values()))
        about = first["properties"][which]["description"]
        common = {which: {"enum": list(kinds), "description": about}} | {
            name: field
            for name, field in first["properties"].items()
            if all(each["properties"].get(name) == field for each in kinds.values())
        }
        rest = {
            f"{which}: {value}": {
                **each,
                "properties": {k: v for k, v in each["properties"].items() if k not in common},
            }
            for value, each in kinds.items()
        }
        return {"properties": common, "required": first["required"]}, rest

    # Each group once, with the names of the fields that have it, where these are, and how deep.
    groups: list[tuple[Node, list[str], list[str], int]] = []

    def look(node: Node, field: str, above: str, depth: int) -> None:
        for known, names, places, _ in groups:
            if known == node:
                names += [field] if field not in names else []
                places += [above] if above not in places else []
                return
        groups.append((node, [field], [above], depth))
        top, kinds = split(node)
        for place, part in ((field, top), *kinds.items()):
            for name, each in part["properties"].items():
                if inside := group(each):
                    look(inside, name, place, depth + 1)

    look(schema, "", "", 0)

    def quoted(names: list[str]) -> str:
        return " and ".join(f"`{name}`" for name in names if name)

    def table(node: Node) -> str:
        rows = ["| Field | What it says | Allowed | Example |", "|---|---|---|---|"]
        for name, each in node["properties"].items():
            shown = f"**`{name}`**" if name in node.get("required", ()) else f"`{name}`"
            says, example = each["description"], ""
            if inside := group(each):
                anchor = "-and-".join(next(names for known, names, *_ in groups if known == inside))
                has = {"array": "A list. Each has", "object": "By name. Each has"}
                one = "properties" in follow(each) or "oneOf" in follow(each)
                how = "It has" if one else has[follow(each)["type"]]
                allowed = f"{how} [these fields](#{anchor})"
            else:
                allowed, example = _allowed(each, follow), _example(each, follow)
                if (usual := each.get("default")) not in (None, [], {}):
                    says += f" `{_inline(usual)}` if left out."
            rows.append(f"| {shown} | {says} | {allowed} | {example} |")
        return "\n".join(rows)

    parts = []
    for node, names, places, depth in groups:
        top, kinds = split(node)
        parts.append(f"{'#' * min(depth + 1, 3)} {quoted(names)}" if depth else "## At the top")
        if depth:
            where = quoted(places)
            parts.append(f"{where and f'In {where}. '}{node.get('description', '')}".strip())
        parts.append(table(top))
        for value, each in kinds.items():
            parts += [f"### `{value}`", each["description"]]
            parts.append(table(each) if each["properties"] else "")
    text = "\n\n".join(filter(None, parts))
    return text.replace("docs/conventions.md", "[the conventions](conventions.md)")


def _allowed(node: Node, follow: Callable[[Node], Node]) -> str:
    """What a value may be, in words."""
    if len([each for each in node.get("anyOf", []) if each.get("type") != "null"]) > 1:
        return "a value of that type"
    node = follow(node)
    if values := node.get("enum") or ([node["const"]] if "const" in node else []):
        return ", ".join(f"`{value}`" for value in values)
    match node["type"]:
        case "boolean":
            return "`true` or `false`"
        case "array" if "prefixItems" in node:
            return f"{('two', 'three')[len(node['prefixItems']) - 2]} numbers"
        case "array" if node["items"].get("type") == "string":
            least = node.get("minItems", 0)
            return f"a list of at least {least} texts" if least > 1 else "a list of texts"
        case "array" | "object":
            return "as in the example"
        case "string":
            return "text"
    words = "a whole number" if node["type"] == "integer" else "a number"
    low, high = node.get("minimum"), node.get("maximum")
    if low is not None and high is not None:
        return f"{words} from {low:g} to {high:g}"
    if low is not None:
        return f"{words}, {low:g} or more"
    if (above := node.get("exclusiveMinimum")) is not None:
        words += f" above {above:g}"
    return words if high is None else f"{words}, up to {high:g}"


def _example(node: Node, follow: Callable[[Node], Node]) -> str:
    found = follow(node)
    for each in (node, found):
        if "examples" in each:
            return f"`{_inline(each['examples'][0])}`"
    if node.get("default") is not None:
        return f"`{_inline(node['default'])}`"
    first = (found.get("enum") or [found.get("const", True)])[0]
    return f"`{_inline(first)}`"


def _inline(value: Any) -> str:
    """As in a YAML file, on one line."""
    text: str = yaml.safe_dump(value, default_flow_style=True, width=1000, allow_unicode=True)
    return text.removesuffix("\n").removesuffix("\n...")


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
    shared = registry.combine(ROOT / "registry")
    return {**schemas(), **pages(), **guide(), **index(), **website(shared)}


if __name__ == "__main__":
    for path, text in files().items():
        path.write_text(text)
        print(f"Wrote {path}")
