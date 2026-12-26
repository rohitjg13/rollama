"""Looks at everything that a real arm needs, and says how to fix what is wrong. Nothing moves."""

import os
import platform
import shutil
from collections.abc import Iterator
from pathlib import Path

from ropaca import APP_NAME, __version__, folders, library, own
from ropaca.matcher import Check
from ropaca.robot import Robot
from ropaca.schemas import FileError
from ropaca.serial_bus import SerialBus
from ropaca.serial_bus.bus import ports

# Recordings take at most half a gigabyte, and a learned skill a few of them.
ENOUGH_SPACE = 2e9

SETUP = f"Run `{APP_NAME} setup`."


def examine() -> Iterator[Check]:
    yield Check("program", True, f"{APP_NAME} {__version__}, Python {platform.python_version()}")
    yield _storage(folders.data())
    try:
        config = own.config()
    except FileError as error:
        yield Check("arm", False, str(error))
        return
    if config is None:
        plugged_in = ", ".join(ports())
        seen = f" Something is plugged in at {plugged_in}." if plugged_in else ""
        yield Check("arm", True, f"none is set up, so skills run in simulation.{seen} {SETUP}")
        return
    try:
        robot = library.arm(config.arm)
    except (FileError, library.NotFound) as error:
        yield Check("arm", False, f"{error} {SETUP}")
        return
    yield Check("arm", True, f"{robot.profile.display_name}, on {config.port}")
    yield from _hardware(robot, config)


def _storage(folder: Path) -> Check:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(folder).free
    except OSError as error:
        return Check("storage", False, f"{folder} can't be used: {error.strerror}.")
    if not os.access(folder, os.W_OK):
        return Check(
            "storage", False, f"You aren't allowed to write to {folder}. Change its owner."
        )
    text = f"{free / 1e9:.0f} GB free"
    if free < ENOUGH_SPACE:
        return Check("storage", False, f"only {text}. Delete something that you don't need.")
    return Check("storage", True, text)


def _hardware(robot: Robot, config: own.Config) -> Iterator[Check]:
    try:
        calibration = own.calibration()
        encoders = calibration.encoders(robot.profile) if calibration else None
    except FileError as error:
        yield Check("calibration", False, str(error))
        return
    if calibration is None or encoders is None:
        yield Check("calibration", False, f"there is none, so nothing may move the arm. {SETUP}")
        return
    made = calibration.made.astimezone()
    yield Check("calibration", True, f"made on {made.day} {made:%B %Y}")
    backend = SerialBus(robot, config.port, encoders)
    try:
        backend.connect()
        volts, degrees = backend.vitals()
        problems = backend.read().problems
    except (OSError, ValueError) as error:
        yield Check("servos", False, str(error))
        return
    finally:
        backend.disconnect()
    count = len(robot.joints) + 1
    yield Check("servos", True, f"all {count} answer, with {volts:.1f} V and at most {degrees} °C")
    for problem in problems:
        yield Check("servos", False, f"{problem}.")
