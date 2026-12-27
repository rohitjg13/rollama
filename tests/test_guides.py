"""The examples in the guides are copied out of them and tried."""

import re
from pathlib import Path

import pytest
import yaml
from pydantic import TypeAdapter
from typer.testing import CliRunner

from ropaca.cli import app, approving
from ropaca.schemas.skill import Success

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
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ROPACA_ARM", str(Path(__file__).parent / "arms/sketch"))

    monkeypatch.setattr(approving, "FINAL", 2)

    blocks = "\n".join(re.findall(r"```bash\n(.*?)```", guide, re.S))
    commands = re.findall(r"^ropaca (.*?)(?: +#.*)?$", blocks, re.M)
    assert len(commands) == 6
    for command in commands:
        words = [word.strip('"') for word in re.findall(r'"[^"]*"|\S+', command)]
        words = ["2" if word == "20" else word for word in words]  # enough trials for here
        done = CliRunner().invoke(app, words)
        assert done.exit_code == 0, done.output


def test_the_guide_explains_every_check() -> None:
    guide = (DOCS / "write-a-skill.md").read_text()
    checks: TypeAdapter[Success] = TypeAdapter(Success)
    names = checks.json_schema()["discriminator"]["mapping"]
    assert set(re.findall(r"^\| `(\w+)` \| ", guide, re.M)) == {"check", *names}
    (example,) = re.findall(r"```yaml\n(success:.*?)```", guide, re.S)
    checks.validate_python(yaml.safe_load(example)["success"])
