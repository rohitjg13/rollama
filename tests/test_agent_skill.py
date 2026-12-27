"""What the agent skill tells a coding agent to do is possible."""

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ropaca.cli import app

FOLDER = Path(__file__).parents[1] / "agent-skills/ropaca-skill-maker"
TEXT = (FOLDER / "SKILL.md").read_text()
COMMANDS = sorted(set(re.findall(r"`ropaca ((?:skill )?[a-z]+(?: [^`]*)?)`", TEXT)))


def test_it_is_short_enough() -> None:
    assert len(TEXT.splitlines()) < 500  # the format asks for that


def test_its_links_lead_somewhere() -> None:
    links = re.findall(r"\]\((?!https?:)([^)#]+)", TEXT)
    assert len(links) >= 3
    for link in links:
        assert (FOLDER / link).is_file(), link


@pytest.mark.parametrize("command", COMMANDS)
def test_its_commands_exist(command: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    words = command.replace("./NAME", "wave").split()
    name = words[:2] if words[0] == "skill" else words[:1]
    if words[0] in ("run", "test") or words[:2] == ["skill", "scene"]:
        name = [*name, "wave"]  # its own options are part of the help
    shown = CliRunner().invoke(app, [*name, "--help"])
    assert shown.exit_code == 0, shown.output
    for option in re.findall(r"--[a-z-]+", command):
        assert option in shown.output, option


def test_it_names_all_the_important_commands() -> None:
    assert len(COMMANDS) >= 8
    for each in ("skill new", "skill scene", "test", "logs", "replay"):
        assert any(command.startswith(each) for command in COMMANDS), each
