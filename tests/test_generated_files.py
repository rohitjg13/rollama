"""Files made by a script are up to date with the code they are made from."""

import runpy
from pathlib import Path


def test_json_schemas_are_current() -> None:
    script = Path(__file__).parents[1] / "scripts" / "make_schemas.py"
    for path, text in runpy.run_path(str(script))["schemas"]().items():
        assert path.read_text() == text, f"Run: uv run {script.name}"
