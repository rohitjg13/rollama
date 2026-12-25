#!/usr/bin/env python3
"""Write the JSON Schemas in docs/schemas, which let editors check and complete the YAML files."""

import json
from pathlib import Path

from rollama.schemas.profile import PROFILE
from rollama.schemas.skill import SKILL

FOLDER = Path(__file__).parents[1] / "docs" / "schemas"


def schemas() -> dict[Path, str]:
    formats = {"profile": PROFILE.json_schema(), "skill": SKILL.json_schema()}
    return {
        FOLDER / f"{name}.schema.json": json.dumps(
            {"$schema": "https://json-schema.org/draft/2020-12/schema", **schema}, indent=2
        )
        + "\n"
        for name, schema in formats.items()
    }


if __name__ == "__main__":
    for path, text in schemas().items():
        path.write_text(text)
        print(f"Wrote {path}")
