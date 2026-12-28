"""Files made by a script are up to date with the code they are made from."""

import json
import re
import runpy
from pathlib import Path
from typing import Any


def alike(one: Any, other: Any, *, reach: bool = False) -> bool:
    """The same, except that a reach may be one step longer or shorter. Right at the end of it, the
    last digit of a sum decides, and that isn't the same on every processor."""
    if isinstance(one, dict) and isinstance(other, dict):
        reach = reach or one.get("name") == "reach"
        return one.keys() == other.keys() and all(
            alike(each, other[key], reach=reach or key == "reach_cm") for key, each in one.items()
        )
    if isinstance(one, list) and isinstance(other, list):
        pairs = zip(one, other, strict=False)
        return len(one) == len(other) and all(alike(*pair, reach=reach) for pair in pairs)
    if not reach or type(one) is not type(other):
        return bool(one == other)
    numbers = [list(map(int, re.findall(r"\d+", str(each)))) for each in (one, other)]
    words = {re.sub(r"\d+", "", str(each)) for each in (one, other)}
    return len(words) == 1 and all(abs(a - b) <= 1 for a, b in zip(*numbers, strict=True))


def test_only_a_step_of_the_reach_may_differ() -> None:
    check = {"name": "reach", "ok": False, "text": "can't reach beyond 23 cm (needs 30 cm)"}
    assert alike({"reach_cm": [7, 23]}, {"reach_cm": [6, 23]})
    assert alike(check, check | {"text": "can't reach beyond 22 cm (needs 30 cm)"})
    assert not alike(check, check | {"text": "can't reach beyond 21 cm (needs 30 cm)"})
    assert not alike(check, check | {"text": "can reach from 23 to 30 cm"})
    assert not alike(check, check | {"ok": True})
    assert not alike({"opens_mm": 71}, {"opens_mm": 70})


def test_generated_files_are_current() -> None:
    script = Path(__file__).parents[1] / "scripts" / "make_files.py"
    for path, text in runpy.run_path(str(script))["files"]().items():
        now = path.read_text()
        if path.name == "listing.json":
            # Whoever shares a skill doesn't make this one again, and the website copes with that.
            # But what is there has to be right.
            known, made = json.loads(now)["shared"], json.loads(text)
            assert all(alike(made["shared"][k], known[k]) for k in known.keys() & made["shared"])
            made["shared"] = known
            made["reported"] = json.loads(now)["reported"]  # nor does whoever sends results
            assert alike(json.loads(now), made), f"Run: uv run {script.name}"
        else:
            assert now == text, f"Run: uv run {script.name}"
