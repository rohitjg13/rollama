"""The examples in the guides are copied out of them and tried."""

import ast
import re
from pathlib import Path

import pytest
import yaml
from pydantic import TypeAdapter
from typer.testing import CliRunner

from ropaca.cli import app, approving
from ropaca.schemas.skill import Success

DOCS = Path(__file__).parents[1] / "docs"


def _write_down(name: str, folder: Path) -> str:
    """Make a robot skill out of the guide, and return the guide."""
    guide = (DOCS / "write-a-skill.md").read_text()
    files = re.findall(rf"^`({name}/[\w.]+)`.*?\n\n```\w+\n(.*?)^```", guide, re.S | re.M)
    assert len(files) == 3
    (folder / name).mkdir()
    for file, content in files:
        (folder / file).write_text(content)
    return guide


@pytest.mark.rendering
@pytest.mark.parametrize("arm", ["so101", "gen3lite"])
def test_the_longer_example_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: str
) -> None:
    _write_down("sort-two", tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path / "home"))
    done = CliRunner().invoke(app, ["run", "./sort-two", "--sim", "--arm", arm, "--seed", "2"])
    assert "It worked" in done.output, done.output


@pytest.mark.rendering
def test_the_skill_in_the_guide_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    guide = _write_down("point-at", tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ROPACA_ARM", str(Path(__file__).parent / "arms/sketch"))

    monkeypatch.setattr(approving, "FINAL", 2)

    blocks = "\n".join(re.findall(r"```bash\n(.*?)```", guide, re.S))
    commands = re.findall(r"^ropaca (.*?)(?: +#.*)?$", blocks, re.M)
    assert len(commands) == 7
    for command in commands:
        words = [word.strip('"') for word in re.findall(r'"[^"]*"|\S+', command)]
        # Two trials are enough for here, and there is no seventh run.
        words = [{"20": "2", "7": "1"}.get(word, word) for word in words]
        done = CliRunner().invoke(app, words)
        assert done.exit_code == 0, done.output
    assert (tmp_path / "point-at/clip.png").stat().st_size


@pytest.mark.rendering
@pytest.mark.parametrize("arm", ["so101", "panda"])
def test_the_first_ten_minutes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: str) -> None:
    """Everything that the guide says to do, in its order."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ROPACA_ARM", arm)
    folder = tmp_path / "draw-a-house"

    def ropaca(command: str) -> str:
        words = ["2" if word == "20" else word for word in command.split()]
        return CliRunner().invoke(app, words).output

    done = []
    for kind, block in re.findall(
        r"```(\w+)\n(.*?)```", (DOCS / "first-skill.md").read_text(), re.S
    ):
        if kind == "bash":
            done += [ropaca(line[7:]) for line in block.splitlines() if line.startswith("ropaca ")]
        elif kind == "python":
            name = "scene.py" if "@scene" in block else "skill.py"
            assert (
                f"def {'table' if name == 'scene.py' else 'draw_a_house'}("
                in (folder / name).read_text()
            )
            (folder / name).write_text(block)
        else:
            text = (folder / "skill.yaml").read_text()
            (folder / "skill.yaml").write_text(text[: text.index("success:")] + block)
    assert len(done) == 6
    assert "already runs" in done[0]
    assert all("It worked" in output for output in done[1:5]), done
    assert "2 of 2" in done[5]

    code = folder / "skill.py"
    code.write_text(code.read_text().replace("ROOF, D", "D"))
    assert "A part of the house is missing." in ropaca("run ./draw-a-house --sim")


def test_the_guide_to_learned_skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path / "home"))
    guide = (DOCS / "learned-skills.md").read_text()
    (manifest,) = re.findall(r"```yaml\n(.*?)```", guide, re.S)
    (tmp_path / "skill.yaml").write_text(manifest)
    (tmp_path / "scene.py").touch()
    done = CliRunner().invoke(app, ["check", str(tmp_path), "--arm", "so101"])
    assert done.exit_code == 0, done.output
    teaching = re.findall(r"^ropaca ((?:record|finetune) .*)$", guide, re.M)
    assert len(teaching) == 2
    for command in teaching:
        words = [word.strip('"') for word in re.findall(r'"[^"]*"|\S+', command)]
        assert CliRunner().invoke(app, [*words, "--help"]).exit_code == 0, command


def test_the_guide_explains_every_check() -> None:
    guide = (DOCS / "write-a-skill.md").read_text()
    checks: TypeAdapter[Success] = TypeAdapter(Success)
    names = checks.json_schema()["discriminator"]["mapping"]
    assert set(re.findall(r"^\| `(\w+)` \| ", guide, re.M)) == {"check", *names}
    (example,) = re.findall(r"```yaml\n(success:.*?)```", guide, re.S)
    checks.validate_python(yaml.safe_load(example)["success"])


def test_the_messages_that_the_guide_explains_exist() -> None:
    """What stands in quotes at the beginning of a line is what ropaca says, with ... for what
    differs."""
    said = []
    for file in (DOCS.parent / "src/ropaca").rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.JoinedStr):
                text = ast.unparse(node).replace("{APP_NAME}", "ropaca")
                said.append(str(ast.literal_eval(text.removeprefix("f"))))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                said.append(node.value)
    everything = "\n".join(said)
    explained = []
    for line in (DOCS / "troubleshooting.md").read_text().splitlines():
        beginning = re.match(r'\| ([^|]*"[^|]*) \||- (".*?")', line)
        explained += re.findall('"(.+?)"', beginning[0]) if beginning else []
    assert len(explained) > 25
    for message in explained:
        for part in filter(None, map(str.strip, message.split("..."))):
            assert part in everything, message


def test_the_commands_for_sharing_exist() -> None:
    """All but the first would go online, so nobody runs them here."""
    guide = (DOCS / "share-a-skill.md").read_text()
    blocks = "".join(re.findall(r"```bash\n(.*?)```", guide, re.S))
    commands = re.findall(r"^ropaca (.*)$", blocks, re.M)
    assert [command.split()[0] for command in commands] == [
        "skill", "publish", "withdraw", "test", "submit",
    ]  # fmt: skip
    for command in commands:
        words = [word.strip('"') for word in re.findall(r'"[^"]*"|\S+', command)]
        assert CliRunner().invoke(app, [*words, "--help"]).exit_code == 0, command
