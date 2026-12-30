"""Measures how often a skill works, for the numbers that we publish in docs/results.json.

    uv run scripts/measure.py pick-cube --object "red cube" --trials 100   # measure and write down
    uv run scripts/measure.py                                              # repeat all, and compare

The options are those of `ropaca test`. Without a seed the scenes are new, so nobody can choose
lucky ones. Repeating uses the recorded seed, and fails if a success rate has dropped by more than
5 points and below its likely range, because a few trials can differ between computers. After
writing down a new result, run make_files.py, because the website shows it too.

Neural networks are only repeated where LeRobot is installed, which `ropaca run` does. Every night,
GitHub's computers repeat all others.
"""

import json
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ropaca import learned, library
from ropaca.matcher import Trials
from ropaca.schemas import LearnedSkill

RESULTS = Path(__file__).parents[1] / "docs/results.json"
DROP = 0.05


def measure(options: list[str]) -> dict[str, Any]:
    command = [sys.executable, "-m", "ropaca", "test", *options, "--json"]
    done = subprocess.run(command, check=True, stdout=subprocess.PIPE)  # noqa: S603 - our own
    runs = json.loads(done.stdout)
    counted = [run for run in runs if not run["invalid"]]
    first = runs[0]
    if "--seed" not in options:
        options = [*options, "--seed", str(first["seed"])]
    return {
        "command": shlex.join(["ropaca", "test", *options]),
        "skill": first["skill"],
        "skill_version": first["skill_version"],
        "params": first["params"],
        "arm": first["arm"],
        "arm_model": first["arm_model"],
        "arm_name": first["arm_name"],
        "profile_version": first["profile_version"],
        "ropaca": first["ropaca"],
        "simulated": first["simulated"],
        "true_positions": first["true_positions"],
        "worked": sum((run["result"] or {}).get("success") is True for run in counted),
        "trials": len(counted),
        "left_out": len(runs) - len(counted),
        "date": datetime.now(UTC).date().isoformat(),
    }


def record(options: list[str]) -> None:
    new = measure(options)
    same = ("skill", "params", "arm_model", "simulated", "true_positions")
    others = [old for old in read() if any(old[key] != new[key] for key in same)]
    RESULTS.write_text(json.dumps([*others, new], indent=2) + "\n")
    print(f"{new['worked']} of {new['trials']}: {new['command']}")


def repeat() -> bool:
    """Whether everything still works as often as it did."""
    fine = True
    for old in read():
        if isinstance(library.skill(old["skill"])[1], LearnedSkill) and not learned.installed():
            print(f"left out, because LeRobot isn't installed: {old['command']}")
            continue
        new = measure(shlex.split(old["command"])[2:])
        before, now = (each["worked"] / each["trials"] for each in (old, new))
        least, _ = Trials(old["worked"], old["trials"]).likely
        worse = now < min(before - DROP, least) - 1e-9
        fine = fine and not worse
        mark = "WORSE" if worse else "ok"
        print(f"{mark}: {new['worked']} of {new['trials']}, was {old['worked']}. {old['command']}")
    return fine


def read() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = json.loads(RESULTS.read_text()) if RESULTS.exists() else []
    return found


if __name__ == "__main__":
    if sys.argv[1:]:
        record(sys.argv[1:])
    elif not repeat():
        sys.exit("A skill works less often than it did.")
