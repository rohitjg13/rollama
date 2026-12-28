#!/usr/bin/env python3
"""Write the files that are made from others: the JSON Schemas in docs/schemas, which let editors
check and complete the YAML files, the copy of the guide that belongs to the agent skill, and the
index of shared skills, which the website publishes."""

import json
import re
from pathlib import Path

from ropaca import registry
from ropaca.schemas.profile import PROFILE
from ropaca.schemas.registry import ENTRY, INDEX, RESULTS, REVOKED
from ropaca.schemas.skill import SKILL

ROOT = Path(__file__).parents[1]
GUIDE = ROOT / "docs/write-a-skill.md"
ONLINE = "https://github.com/rohitjg13/ropaca/blob/main/"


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


def files() -> dict[Path, str]:
    return {**schemas(), **guide(), **index()}


if __name__ == "__main__":
    for path, text in files().items():
        path.write_text(text)
        print(f"Wrote {path}")
