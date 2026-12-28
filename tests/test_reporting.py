"""`ropaca show` and `ropaca report`."""

import getpass
import json
import platform
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ropaca import library
from ropaca.cli import app
from ropaca.cli.reporting import anonymous


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(getpass, "getuser", lambda: "priya")
    monkeypatch.setattr(platform, "node", lambda: "priyas-laptop.local")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('  File "/Users/priya/my robots/skill.py", line 3', '  File "…/skill.py", line 3'),
        (r'File "C:\Users\Priya\robots\skill.py", line 3', 'File "…/skill.py", line 3'),
        ("There is no folder /home/priya/arms/sam.", "There is no folder …/sam."),
        ("See ~/arms/sam/profile.yaml, line 2", "See …/profile.yaml, line 2"),
        ("Priya's arm on priyas-laptop", "(user)'s arm on (computer)"),
        ("on /dev/tty.usbmodem5A460812341", "on …/tty.usbmodem…"),
        ("on /dev/serial/by-id/usb-1a86_USB_Serial_5970073143-if00", "on …/usb-…"),
        ("Write to priya.s@example.com", "Write to (address)"),
        ('token = "abcdefgh12345678"', "(secret)"),
        ("https://github.com/rohitjg13/ropaca/issues", None),
        ("Moved 3/4 of the way, at 0.5 m/s. It's 10:30, and the cube isn't there.", None),
    ],
)
def test_what_says_who_someone_is_goes(text: str, expected: str | None) -> None:
    assert anonymous(text) == (expected or text)


def test_a_report_is_a_file_and_nothing_else(home: Path) -> None:
    folder = home / "priyas-secret-plan"
    folder.mkdir()
    wave = library.skill("wave")[0]
    for name in ("skill.yaml", "scene.py"):
        (folder / name).write_text((wave / name).read_text())
    (folder / "skill.py").write_text(
        "from ropaca.sdk import skill\n\n\n@skill\ndef run(ctx, **options):\n    1 / 0\n"
    )
    runner = CliRunner()
    done = runner.invoke(app, ["run", str(folder), "--sim", "--headless", "--seed", "3"])
    assert "ZeroDivisionError" in done.output
    done = runner.invoke(app, ["report", "1"])
    assert done.exit_code == 0, done.output
    text = (home / "ropaca-report-1.md").read_text()
    assert text in done.output  # people see all of it
    assert "nothing has been sent" in done.output
    assert "ZeroDivisionError" in text
    assert '"…/skill.py", line 6' in text
    assert "- seed: 3" in text
    for private in ("priya", "secret-plan", str(home)):
        assert private not in text.lower()
    done = runner.invoke(app, ["report", "1"])
    assert done.exit_code == 2
    assert "It is there already" in done.output
    assert runner.invoke(app, ["report", "2"]).exit_code == 2


def test_show_says_what_a_skill_does_and_needs() -> None:
    done = CliRunner().invoke(app, ["show", "pick-cube"])
    assert done.exit_code == 0, done.output
    for part in (
        "Pick up a coloured cube",
        "At least 5 joints",
        "--object: ",
        "Needed.",
        "ropaca.",
    ):
        assert part in done.output
    found = json.loads(CliRunner().invoke(app, ["show", "pick-cube", "--json"]).output)
    assert found["options"] == ["object", "speed"]
    assert CliRunner().invoke(app, ["show", "pick-cub"]).exit_code == 2
