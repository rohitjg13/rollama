"""Everything the README shows is real: its commands and their output."""

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from rollama.cli import app

ROOT = Path(__file__).parents[1]


def test_its_commands_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("ROLLAMA_HOME", str(tmp_path))
    readme = Path("README.md").read_text()
    run, check = re.findall(r"^uv run --no-dev rollama (.*)$", readme, re.M)
    assert CliRunner().invoke(app, run.split()).exit_code == 0
    assert f"```\n{CliRunner().invoke(app, check.split()).output}```" in readme
