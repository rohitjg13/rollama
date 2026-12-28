"""Looks at everything that a real arm needs, and says how to fix what is wrong. Nothing moves."""

import os
import platform
import shutil
import sys
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path

from ropaca import APP_NAME, __version__, cameras, folders, library, own
from ropaca.matcher import Check
from ropaca.robot import Robot
from ropaca.schemas import FileError
from ropaca.serial_bus import SerialBus
from ropaca.serial_bus.bus import ports

# Recordings take at most half a gigabyte, and a learned skill a few of them.
ENOUGH_SPACE = 2e9

SETUP = f"Run `{APP_NAME} setup`."
CARE = (
    "Switch the arm's power off, let it cool down, and look at the cable, the power supply and "
    "what may be blocking the joint."
)


# Looks whether a camera was moved. Returns what there is to know about that, or raises OSError.
type Settle = Callable[[str, cameras.Webcam], str]


def examine(settle: Settle) -> Iterator[Check]:
    yield Check("program", True, f"{APP_NAME} {__version__}, Python {platform.python_version()}")
    yield _storage(folders.data())
    if sys.platform != "darwin":  # the others may have no screen, and nothing to draw with
        yield _pictures()
    if sys.platform == "win32":
        yield Check("arm", True, "skills run in simulation. Real arms need Linux or a Mac")
        return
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
    yield from _hardware(robot, config, settle)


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


def _pictures() -> Check:
    import mujoco

    from ropaca.sim import renderer_for

    try:
        renderer_for(mujoco.MjSpec().compile(), 16, 16).close()
    except OSError as error:
        return Check("pictures", False, str(error))
    return Check("pictures", True, "OpenGL works, so the simulation can draw them")


def _hardware(robot: Robot, config: own.Config, settle: Settle) -> Iterator[Check]:
    try:
        calibration = own.calibration()
        backend = calibration.backend(robot, config.port)[1] if calibration else None
    except FileError as error:
        yield Check("calibration", False, str(error))
        return
    if calibration is None or backend is None:
        yield Check("calibration", False, f"there is none, so nothing may move the arm. {SETUP}")
        return
    yield Check("calibration", True, f"made on {_day(calibration.made)}")
    for role, place in calibration.cameras.items():
        yield _camera(role, place, config, settle)
    for role in {camera.role for camera in robot.profile.cameras} - set(calibration.cameras):
        text = f"none yet. Skills that have to see need it: `{APP_NAME} calibrate {role}`"
        yield Check(f"{role} camera", True, text)
    count = len(robot.joints) + 1
    try:
        info = backend.connect()
        if isinstance(backend, SerialBus):
            volts, degrees = backend.vitals()
            text = f"all {count} answer, with {volts:.1f} V and at most {degrees} °C"
        else:
            text = f"{info.description}. Whether its {count} servos work, nobody can tell"
        state = backend.read()
    except (OSError, ValueError) as error:
        yield Check("servos", False, str(error))
        return
    finally:
        backend.disconnect()
    yield Check("servos", True, text)
    for note in state.notes:
        yield Check("servos", True, note)
    for problem in state.problems:
        yield Check("servos", False, f"{problem}. {CARE}")


def _camera(role: str, place: own.CameraPlace, config: own.Config, settle: Settle) -> Check:
    try:
        number = cameras.number_of(place, config.cameras.get(role, -1))
        note = "Nobody notices if it is moved, because the printed sheet didn't stay on the table."
        if place.sheet:
            with closing(cameras.Webcam(number, place)) as webcam:
                note = settle(role, webcam)
    except (OSError, ImportError) as error:
        return Check(f"{role} camera", False, str(error))
    known = f"{place.name or 'there'}, calibrated on {_day(place.made)}"
    note = note or "It sees the printed sheet where that should be."
    return Check(f"{role} camera", True, f"{known}. It was {place.error_mm:.0f} mm off. {note}")


def _day(when: datetime) -> str:
    here = when.astimezone()
    return f"{here.day} {here:%B %Y}"
