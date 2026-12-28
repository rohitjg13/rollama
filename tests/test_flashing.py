"""Putting the firmware on a board, without a board."""

import importlib.util
import runpy
import subprocess
from pathlib import Path
from typing import Any

import pytest
import typer

from ropaca import firmware
from ropaca.cli import flashing, keys
from ropaca.firmware import messages

ROOT = Path(__file__).parents[1]


class Desk:
    """A board, the flash tool, and a person."""

    def __init__(self) -> None:
        self.before: str | None = None  # the version of our firmware on the board
        self.after: str | None = "0.4.0"
        self.code = 0  # of the flash tool
        self.answer = "y"
        self.commands: list[list[str]] = []


@pytest.fixture
def desk(monkeypatch: pytest.MonkeyPatch) -> Desk:
    desk = Desk()

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        desk.commands.append(command)
        return subprocess.CompletedProcess(command, desk.code)

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(
        flashing, "version", lambda port: desk.after if desk.commands else desk.before
    )
    monkeypatch.setattr(keys, "ask", lambda question: desk.answer)
    return desk


def test_it_starts_the_flash_tool_with_our_file(
    desk: Desk, capsys: pytest.CaptureFixture[str]
) -> None:
    flashing.flash("/dev/board", yes=False)
    [command] = desk.commands
    assert command[1:3] == ["-m", "esptool"]
    assert command[command.index("--port") + 1] == "/dev/board"
    assert command[-3:] == ["write-flash", "0x0", str(flashing.IMAGE)]
    said = capsys.readouterr().out
    assert "untested on hardware" in said
    assert "The board answers, with version 0.4.0" in said


def test_nothing_changes_without_a_yes(desk: Desk, capsys: pytest.CaptureFixture[str]) -> None:
    desk.before, desk.answer = "0.3.9", ""
    with pytest.raises(typer.Exit) as ended:
        flashing.flash("/dev/board", yes=False)
    assert ended.value.exit_code == 130
    assert not desk.commands
    said = capsys.readouterr()
    assert "version 0.3.9. You would get 0.4.0." in said.out
    assert "Nothing has changed" in said.err


@pytest.mark.parametrize(
    ("code", "after", "why"), [(2, None, "BOOT"), (0, None, "doesn't answer"), (0, "0.3.9", "it")]
)
def test_what_can_go_wrong(
    desk: Desk, code: int, after: str | None, why: str, capsys: pytest.CaptureFixture[str]
) -> None:
    desk.code, desk.after = code, after
    with pytest.raises(typer.Exit) as ended:
        flashing.flash("/dev/board", yes=True)
    assert ended.value.exit_code == 4
    assert why in capsys.readouterr().err


def test_without_the_flash_tool(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    with pytest.raises(typer.Exit):
        flashing.flash("/dev/board", yes=True)
    assert "ropaca[flash]" in capsys.readouterr().err
    # uv would take the other extra away if nobody told it again.
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: name == "cv2" or None)
    with pytest.raises(typer.Exit):
        flashing.flash("/dev/board", yes=True)
    assert "ropaca[camera,flash]" in capsys.readouterr().err
    assert not desk.commands


# --- The file itself ---------------------------------------------------------------------------


def test_the_file_was_built_from_this_source() -> None:
    """CI also builds it again and compares the bytes. This only says it sooner."""
    script = runpy.run_path(str(ROOT / "scripts/build_firmware.py"))
    assert script["BUILT_FROM"].read_text() == script["fingerprint"]() + "\n", (
        "Run: uv run scripts/build_firmware.py"
    )


def test_the_file_has_the_version_that_ropaca_expects() -> None:
    header = (ROOT / "firmware/lib/board/board.h").read_text()
    major, minor, patch = firmware.SHIPPED
    assert f"kFirmware[3] = {{{major}, {minor}, {patch}}}" in header
    assert f"kFormat = {messages.VERSION};" in header
    assert (
        f'PROJECT_VER "{major}.{minor}.{patch}"' in (ROOT / "firmware/CMakeLists.txt").read_text()
    )
    assert f"{major}.{minor}.{patch}".encode() in flashing.IMAGE.read_bytes()
    assert firmware.OLDEST <= firmware.SHIPPED


def test_the_file_has_no_traces_of_whoever_built_it() -> None:
    image = flashing.IMAGE.read_bytes()
    for place in (b"/Users/", b"/home/", b"C:\\"):
        assert place not in image
