"""Everything the README shows is real: its commands, its code, its output and its numbers."""

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ropaca.cli import app
from ropaca.matcher import Trials

ROOT = Path(__file__).parents[1]
README = (ROOT / "README.md").read_text()


def blocks(language: str) -> list[str]:
    found = re.findall(r"^```(\w*)\n(.*?)^```$", README, re.S | re.M)
    return [text for name, text in found if name == language]


@pytest.mark.rendering
def test_its_commands_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path))
    commands = re.findall(r"(?:^| )ropaca (\w.*)$", "\n".join(blocks("bash")), re.M)
    assert len(commands) >= 3
    for command in commands:
        words = [word.strip('"') for word in re.findall(r'"[^"]*"|\S+', command)]
        words = ["2" if word == "20" else word for word in words]  # enough trials for here
        done = CliRunner().invoke(app, words)
        assert done.exit_code == 0, done.output


def test_its_code_is_the_skill() -> None:
    (code,) = blocks("python")
    assert code in (ROOT / "skills/pick-cube/skill.py").read_text()


def test_its_example_of_a_check_is_real() -> None:
    (example,) = (block for block in blocks("") if "NOT COMPATIBLE" in block)
    done = CliRunner().invoke(app, ["check", "pick-cube", "--arm", str(ROOT / "tests/arms/sketch")])
    assert done.output == example


def test_its_numbers_are_the_recorded_ones() -> None:
    results = json.loads((ROOT / "docs/results.json").read_text())
    shown = re.findall(r"^\| .* \| \d+ of .*$", README, re.M)
    expected = [
        f"| {each['skill']}, {each['params']['object']} | {each['arm_name']} | "
        f"{Trials(each['worked'], each['trials'])} | not tried yet |"
        for each in results
        if not each["true_positions"]
    ]
    assert expected
    assert sorted(shown) == sorted(expected)
