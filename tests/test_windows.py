"""What ropaca does differently on Windows. Other systems only pretend to be one here."""

import io
import subprocess
import sys
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from conftest import changed_skill, set_up
from ropaca import cli, doctor, library
from ropaca.cli import app, commands, fetching
from ropaca.matcher import Check
from servos import RealClock, ServoArm


@pytest.fixture
def windows(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")


@pytest.mark.usefixtures("windows")
@pytest.mark.parametrize(
    "words", ["run wave", "test wave", "control", "ros", "setup", "calibrate", "flash --yes"]
)
def test_real_arms_are_refused(monkeypatch: pytest.MonkeyPatch, words: str) -> None:
    """Also if someone has copied the files that `setup` makes elsewhere."""
    arm = ServoArm.of(library.arm("so101"), RealClock())
    set_up("COM3", arm)
    monkeypatch.setattr(commands, "_needs_a_keyboard", lambda: None)
    done = CliRunner().invoke(app, words.split())
    assert done.exit_code == 3, done.output
    assert "Real arms need Linux or a Mac." in done.output
    assert "Type" not in done.output


@pytest.mark.usefixtures("windows")
def test_a_simulated_arm_waves() -> None:
    set_up("COM3", ServoArm.of(library.arm("so101"), RealClock()))
    done = CliRunner().invoke(app, ["run", "wave", "--times", "1", "--sim"])
    assert done.exit_code == 0, done.output


@pytest.mark.usefixtures("windows")
def test_the_doctor_knows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "_pictures", lambda: Check("pictures", True, "OpenGL works"))
    done = CliRunner().invoke(app, ["doctor"])
    assert done.exit_code == 0, done.output
    assert "OpenGL works" in done.output
    assert "skills run in simulation. Real arms need Linux or a Mac" in done.output


@pytest.mark.usefixtures("windows")
def test_nothing_is_downloaded_for_a_neural_network(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(typer.Exit):
        fetching.for_training(yes=True)
    assert "can't run or train neural networks on Windows" in capsys.readouterr().err


@pytest.mark.usefixtures("windows")
def test_every_letter_fits_into_a_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Python uses the letters of the computer's own language there."""
    text = "\u5f20 \u2192 \N{REPLACEMENT CHARACTER}"
    file = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", write_through=True)
    monkeypatch.setenv("PYTHONSAFEPATH", "1")
    monkeypatch.setattr(sys, "stdout", file)
    monkeypatch.setattr(cli, "app", lambda: print(text))
    cli.main()
    assert file.buffer.getvalue().decode().strip() == text


def test_a_folder_on_another_drive(monkeypatch: pytest.MonkeyPatch) -> None:
    folder, asked = r"D:\robots\my-skill", []

    def look(name: str) -> None:
        asked.append(name)
        raise library.NotFound("This computer has no such drive.")

    monkeypatch.setattr(library, "skill", look)
    assert CliRunner().invoke(app, ["skill", "validate", folder]).exit_code == 2
    assert asked == [folder]


# Windows sends Ctrl+C to every program in a window. So the command gets a window of its own,
# together with this, which presses the keys and writes down what it sees.
WINDOW = """
import ctypes, os, signal, subprocess, sys, time
from pathlib import Path
out, wanted, *command = sys.argv[1:]
ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)  # or nobody in there may hear it
signal.signal(signal.SIGINT, signal.SIG_IGN)
program = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
said = ""
for line in program.stdout:
    said += line
    if wanted in line:
        break
time.sleep(2)
os.kill(0, signal.CTRL_C_EVENT)
try:
    said += program.communicate(timeout=30)[0]
finally:
    program.kill()
    Path(out).write_text(said, encoding="utf-8")
sys.exit(program.returncode)
"""


@pytest.mark.parametrize("action", ["run", "test"])
def test_ctrl_c_in_a_window(home: Path, tmp_path: Path, action: str) -> None:
    if sys.platform != "win32":
        pytest.skip("only Windows has such windows")
    slow = changed_skill(
        tmp_path,
        "wave",
        (
            "    # Every arm has its own size",
            "    time.sleep(60)\n    # Every arm has its own size",
        ),
        ("from ropaca.sdk", "import time\nfrom ropaca.sdk"),
        file="skill.py",
    )
    wanted, words = {
        "run": ("Its seed is", ["run", slow]),
        "test": ("  2  run", ["test", "wave", "--trials", "500"]),
    }[action]
    out, command = tmp_path / "said.txt", Path(sys.executable).with_name("ropaca.exe")
    done = subprocess.run(
        [sys.executable, "-c", WINDOW, out, wanted, command, *words],
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        timeout=100,
    )
    said = out.read_text(encoding="utf-8")
    assert done.returncode == 130, said
    assert "Traceback" not in said
    if action == "run":
        assert "You stopped it." in said
