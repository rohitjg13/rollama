"""The examples in the guides are copied out of them and tried."""

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from rollama.cli import app

DOCS = Path(__file__).parents[1] / "docs"


@pytest.mark.rendering
def test_the_skill_in_the_guide_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    guide = (DOCS / "write-a-skill.md").read_text()
    files = re.findall(r"^`(point-at/[\w.]+)`.*?\n\n```\w+\n(.*?)^```", guide, re.S | re.M)
    assert len(files) == 3
    (tmp_path / "point-at").mkdir()
    for name, content in files:
        (tmp_path / name).write_text(content)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ROLLAMA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ROLLAMA_ARM", str(Path(__file__).parent / "arms/sketch"))

    (block,) = re.findall(r"```bash\n(.*?)```", guide, re.S)
    commands = re.findall(r"^rollama (.*)$", block, re.M)
    assert len(commands) == 3
    for command in commands:
        words = [word.strip('"') for word in re.findall(r'"[^"]*"|\S+', command)]
        words = ["2" if word == "20" else word for word in words]  # enough trials for here
        done = CliRunner().invoke(app, words)
        assert done.exit_code == 0, done.output
