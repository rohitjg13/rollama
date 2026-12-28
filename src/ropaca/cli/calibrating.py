"""Finds out how a camera sees and where it stands, with a printed sheet that the arm touches.

Someone moves the arm by hand, with its motors off. An arm with hobby servos couldn't say then where
it is, so it is on while it touches something, and only then.
"""

import contextlib
import math
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

import numpy as np
import typer
from numpy.typing import NDArray

from ropaca import APP_NAME, cameras, own
from ropaca.calibration import NotGoodEnough, camera, sheet, touch
from ropaca.calibration.sheet import CHECK, POINTS, Paper, Seen
from ropaca.cli import keys, real, words
from ropaca.cli.homemade import ALL_JOINTS, WithKeys
from ropaca.cli.page import Page
from ropaca.cli.steering import Line, Steering
from ropaca.cli.wizard import choose, save, shifted, watch
from ropaca.kinematics import Kinematics
from ropaca.robot import Robot
from ropaca.runtime.controller import Controller
from ropaca.runtime.run import connected, switch_on
from ropaca.serial_bus import Encoders
from ropaca.serial_bus.fitting import Fitting
from ropaca.types import Array, Lens

# Millimetres. With more, the arm would miss things.
TOO_FAR = 10.0
WRONG_SIZE = 0.6
# How uncertain the focal length may be, as a part of it. Then more pictures are taken, up to these.
VAGUE, MANY = 0.005, 24
# Of the arm's full speed, and the seconds until it stands still.
SPEED, SETTLED = 0.25, 0.5

MAY_IT_STAY = f"""
Can the sheet stay on the table? Then {APP_NAME} notices when the camera is moved, and can find its
new place without the arm. Tape the sheet down where the camera sees all of it, but beside the place
where the arm works, because things that lie on it are often not found. If it can't stay, take it
away. Don't move the camera, and take the arm out of its way."""
IT_STAYS = f"""If you move it, leave the sheet where it is: before the next run, {APP_NAME} asks you
about it. If you move the arm, calibrate the camera again, because nobody notices that."""

type Image = NDArray[np.uint8]


def print_sheet(paper: Paper) -> None:
    file = Path(f"{APP_NAME}-sheet-{paper}.pdf")
    file.write_bytes(sheet.pdf(paper))
    typer.echo(
        f'Saved {file}. Print it at 100 % or "actual size", and measure the line at the bottom: it '
        "has\nto be exactly 100 mm long."
    )


def calibrate(
    role: str,
    robot: Robot,
    config: own.Config,
    before: own.Calibration,
    stop: threading.Event,
    *,
    open_browser: bool,
) -> None:
    """Raises OSError, ValueError and ImportError with a sentence for the user. If the arm has hobby
    servos, also Refused and SafetyStop."""
    how = "move the arm by hand, with its motors off"
    if robot.profile.controller.guesses:
        how = "move the arm with the arrow keys. Its servos are only on while it touches the sheet"
    if real.is_in_ros(robot):
        how = "move the arm with the arrow keys. Its motors are on all the time"
    typer.echo(f"""
This shows {APP_NAME} what the {role} camera sees and where it stands. It takes about ten minutes,
and you {how}.

You need the printed sheet: `{APP_NAME} calibrate --print a4` makes it. The camera has to stand
still, straight ahead of the arm, and look back down at the table where the arm works. From now on,
neither the camera's stand nor the arm's base may be moved.
""")
    keys.ask("Press Enter once all of that is done.")
    _measure_the_line()
    with Page(
        lambda at: typer.echo(f"\nThe picture is at {at}"), open_browser=open_browser
    ) as page:
        number, webcam = _pick(role, config.cameras.get(role), page)
        try:
            old = before.cameras.get(role)
            lens = _lens_again(webcam, old) if old else None
            lens = lens or _look_at_the_sheet(webcam, page)
            place, new = _where(webcam, lens, robot, config, before, page, stop)
            place = _leave_the_sheet(webcam, page, place)
        finally:
            webcam.close()
    # Any other camera was placed with the zero points of before.
    others = before.cameras if new.zeros == before.zeros else {}
    place = place.model_copy(update={"name": cameras.found().get(number, "")})
    own.save(new.model_copy(update={"cameras": {**others, role: place}}))
    own.save(config.model_copy(update={"cameras": {**config.cameras, role: number}}))
    typer.echo(
        f"\nThe {role} camera is calibrated: in the check, it was {place.error_mm:.0f} mm off."
    )
    typer.echo(IT_STAYS if place.sheet else "If you move it or the arm, calibrate it again.")
    if gone := ", ".join(set(before.cameras) - {role} - set(others)):
        typer.echo(
            f"The arm's zero points are better now, so calibrate this one again too: {gone}."
        )


def _say_where(address: str) -> None:
    typer.echo(f"\nThe picture is at {address}")


def _measure_the_line() -> None:
    """The check at the end can't notice a sheet of the wrong size, but the arm would miss."""
    while True:
        said = keys.ask("How long is the line at the bottom of the sheet, in mm?").strip()
        with contextlib.suppress(ValueError):
            length = float(said.removesuffix("mm").replace(",", "."))
            break
    if abs(length - 100) > WRONG_SIZE:
        raise words.stop(
            'It has to be 100 mm. Print the sheet again, at 100 % or "actual size".',
            words.WRONG_USAGE,
        )


# --- The steps --------------------------------------------------------------------------------


def _pick(role: str, last: int | None, page: Page) -> tuple[int, cameras.Webcam]:
    """Ask about each camera, and begin with the one from last time."""
    found = cameras.found()
    if not found:
        raise OSError("This computer has no camera. Plug one in.")
    for number in sorted(found, key=lambda number: (number != last, number)):
        try:
            webcam = cameras.Webcam(number)
        except OSError as error:
            typer.echo(f"\n{error}")
            continue
        typer.echo(f"\nThe picture now comes from {found[number]}.")
        with _film(webcam, page):
            if choose(f"Is this the {role} camera?", ["yes", "no"]) == "yes":
                return number, webcam
        webcam.close()
    raise OSError(f"Then none of them is the {role} camera. Plug it in, and begin again.")


class _film:
    """Shows the picture while something else goes on, such as a question."""

    def __init__(self, webcam: cameras.Webcam, page: Page) -> None:
        self._webcam, self._page, self._over = webcam, page, threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        taken = -math.inf
        while not self._over.is_set():
            try:
                image, taken = self._webcam.picture(after=taken)
            except OSError:  # whoever needs the camera next says so
                return
            self._page.show(_mark(image, sheet.see(image)))

    def __enter__(self) -> None:
        self._thread.start()

    def __exit__(self, *_: object) -> None:
        self._over.set()
        self._thread.join()


def _lens_again(webcam: cameras.Webcam, old: own.CameraPlace) -> Lens | None:
    """The lens doesn't change if only the camera was moved."""
    image, taken = webcam.picture()
    lens = cameras.view(image, taken, old).lens
    if image.shape[:2] != (lens.height, lens.width):
        return None
    made = old.made.astimezone()
    question = f"\nIts lens was measured on {made.day} {made:%B %Y}. Is it still the same camera?"
    return lens if choose(question, ["yes", "no"]) == "yes" else None


def _look_at_the_sheet(webcam: cameras.Webcam, page: Page) -> Lens:
    typer.echo(
        "\nFirst the lens. Hold the sheet flat against a book, and show it to the camera: close, "
        "and tilted\nto all sides. The pictures are taken by themselves."
    )
    kept: list[Seen] = []
    while True:
        wanted = max(camera.ENOUGH, len(kept) + 3 if len(kept) >= camera.ENOUGH else 0)
        _collect(webcam, page, kept, wanted)
        try:
            found = camera.lens(kept)
        except NotGoodEnough as error:
            typer.echo(f"\n{error}")
            if "all of them again" in str(error):
                kept.clear()
            continue
        if found.focal_error > VAGUE and len(kept) < MANY:
            typer.echo("That isn't exact enough yet. A few more, and tilt it further.")
            continue
        typer.echo(f"The lens is measured. It fits to {found.error_px:.1f} pixels.")
        return found.lens


def _collect(webcam: cameras.Webcam, page: Page, kept: list[Seen], wanted: int) -> None:
    before, taken, told = None, -math.inf, ""
    while len(kept) < wanted:
        image, taken = webcam.picture(after=taken)
        seen = sheet.see(image)
        advice = camera.advice(seen, before, kept)
        if advice is None and seen:
            kept.append(seen)
            advice = "Got it. Now tilt it another way."
        before = seen
        page.show(_mark(image, seen))
        if (text := f"  {len(kept):>2} of {wanted}  {advice}") != told:
            typer.echo(f"\r\x1b[2K{text}", nl=False)
            told = text
    typer.echo("")


class _Arm(Protocol):
    """What touches the sheet."""

    robot: Robot  # with its own limits
    zeros_are_right: bool  # or else the touches may show better ones

    def touching(self) -> contextlib.AbstractContextManager[None]:
        """Outside of this, someone can put the arm aside by hand."""

    def touch(self) -> Array:
        """Someone moves the arm and presses Enter. Returns the angles that its joints read."""

    def correct(self, before: own.Calibration, shift: Array) -> own.Calibration:
        """With better zero points, now that its joints turned out to read this much less, in
        radians. If its servos have to know about that, they do now."""


class _ByHand:
    """An arm with smart servos."""

    zeros_are_right = False

    def __init__(self, robot: Robot, fitting: Fitting, encoders: Encoders) -> None:
        self.robot, self._fitting, self._encoders = robot, fitting, encoders
        typer.echo("Then hold the arm by its upper arm. If it is stiff, it goes limp now.")
        keys.ask("Press Enter once you hold it.")
        fitting.begin()

    def touching(self) -> contextlib.AbstractContextManager[None]:
        return contextlib.nullcontext()

    def touch(self) -> Array:
        watch(self._fitting, lambda: ["Then press Enter."])
        return self._fitting.angles(self._encoders)

    def correct(self, before: own.Calibration, shift: Array) -> own.Calibration:
        after = before.shifted(shifted(self._encoders, self._fitting, shift).zeros, shift)
        robot, encoders = after.fit(self.robot)
        assert isinstance(encoders, Encoders)  # noqa: S101 - as before
        limits = [joint.limits_deg for joint in robot.profile.joints]
        save(self._fitting, encoders, dict(zip(after.ends_deg, limits, strict=True)))
        return after


class _InRos:
    """An arm whose motors belong to ROS. They are always on, so someone moves it with the keys."""

    zeros_are_right = True  # ROS knows them, and nobody can change them from here

    def __init__(self, robot: Robot, port: str, before: own.Calibration, stop: threading.Event):
        self.robot, self._arm = before.backend(robot, port)
        self._stop, self._line = stop, Line()

    @contextlib.contextmanager
    def touching(self) -> Iterator[None]:
        robot = self.robot
        typer.echo(f"\n{real.IT_IS_ON}")
        real.ask_to_begin()
        with (
            connected(self._arm, robot, SPEED, self._line.say) as safety,
            real.reachable(f"{APP_NAME} calibrate", safety, self._stop),
        ):
            switch_on(safety, self._stop, self._line.say)
            with Controller(
                safety,
                live=True,
                limit=math.inf,
                stop=self._stop,
                on_tick=lambda state, sent: None,
            ) as self._controller:
                typer.echo("\nThe gripper closes by itself now.")
                self._controller.grip(0, robot.profile.gripper.seconds_to_close / SPEED)
                typer.echo(ALL_JOINTS)
                for number, joint in enumerate(robot.profile.joints, 1):
                    typer.echo(f"  {number}  the {joint.name.replace('_', ' ')}")
                typer.echo(
                    f"\nThe arm stops a few millimetres above the paper, because {APP_NAME} never "
                    "lets it touch the\ntable. That is close enough: bring the fingertips straight "
                    "above each point."
                )
                yield
                typer.echo("\nBring the arm to one side of the sheet, and press Enter.")
                self._steer()
            safety.stop()
        typer.echo(
            f"\nThe arm holds its position. {APP_NAME} doesn't move it while you reach for the "
            "sheet, but\nother programs in ROS still can."
        )

    def touch(self) -> Array:
        self._steer()
        return self._controller.state.joints

    def correct(self, before: own.Calibration, shift: Array) -> own.Calibration:
        return before

    def _steer(self) -> None:
        """Until someone presses Enter."""
        keys.forget()  # an Enter from before would end this at once
        steering, enter = Steering(self.robot), threading.Event()
        names = [joint.name.replace("_", " ") for joint in self.robot.profile.joints]

        def key(pressed: str) -> None:
            if pressed == " ":
                self._stop.set()
            elif pressed in ("\r", "\n"):
                enter.set()
            elif pressed not in ("h", "q"):
                steering.press(pressed)

        def goes_on() -> bool:
            degrees = math.degrees(self._controller.state.joints[steering.joint])
            self._line.show(f"  {steering.joint + 1} {names[steering.joint]:<16}{degrees:6.1f}°")
            return not (enter.is_set() and steering.resting)

        with keys.pressed(key):
            self._controller.steer(steering.step, goes_on)
        self._controller.wait(SETTLED)
        self._line.end()


@contextlib.contextmanager
def _arm(robot: Robot, port: str, before: own.Calibration, stop: threading.Event) -> Iterator[_Arm]:
    if real.is_in_ros(robot):
        yield _InRos(robot, port, before, stop)
        return
    robot, encoders = before.fit(robot)
    if not isinstance(encoders, Encoders):
        yield WithKeys(robot, port, before, stop)
        return
    fitting = Fitting(robot, port)
    try:
        yield _ByHand(robot, fitting, encoders)
    finally:
        fitting.close()


def _where(
    webcam: cameras.Webcam,
    lens: Lens,
    robot: Robot,
    config: own.Config,
    before: own.Calibration,
    page: Page,
    stop: threading.Event,
) -> tuple[own.CameraPlace, own.Calibration]:
    """The camera's place, and the arm's calibration with better zero points."""
    typer.echo(
        "\nNow the place. Tape the sheet flat to the table, where the arm works and can reach all "
        "of it, and\nwhere the camera sees all of it."
    )
    with _arm(robot, config.port, before, stop) as arm:
        kinematics = Kinematics(arm.robot)
        typer.echo("\nTake the arm out of the camera's way.")
        while True:
            seen = _ask_for_a_place(webcam, lens, page, "Then press Enter.")
            with arm.touching():
                found = _touch_points(arm, kinematics, [p for p in POINTS if p != CHECK])
            typer.echo("\nTake the arm out of the camera's way again.")
            again = _ask_for_a_place(webcam, lens, page, "Then press Enter.")
            if np.linalg.norm(seen.position - again.position) < 0.003:
                break
            typer.echo("The sheet or the camera has moved meanwhile. Once more, please.")
        place = camera.in_base(lens, again, found)

        typer.echo(
            f"\nLast, the check. Move the sheet a little and turn it, so that point {CHECK} lies "
            "somewhere else.\nTake the arm out of the camera's way."
        )
        while True:
            _wait_and_show(webcam, page, "Then press Enter.")
            image, taken = webcam.picture()
            try:
                seen_at = camera.locate(cameras.view(image, taken, place), CHECK)
                break
            except NotGoodEnough as error:
                typer.echo(str(error))
        with arm.touching():
            typer.echo(f"\nNow touch point {CHECK} with the closed fingertips, and hold still.")
            touched = kinematics.tool(arm.touch() + found.shift).position
        off = 1000 * math.dist(seen_at, touched[:2])
        if off > TOO_FAR:
            raise words.stop(
                f"The camera sees point {CHECK} {off:.0f} mm away from where the arm touched it. "
                "That is too much: the arm would miss things. Nothing was saved. Measure the line "
                "on the sheet, and begin again.",
                words.HARDWARE,
            )
        after = arm.correct(before, found.shift)
    return place.model_copy(update={"error_mm": max(0.1, round(off, 1))}), after


def _leave_the_sheet(webcam: cameras.Webcam, page: Page, place: own.CameraPlace) -> own.CameraPlace:
    """With where the sheet lies, if it stays."""
    typer.echo(MAY_IT_STAY)
    while True:
        _wait_and_show(webcam, page, "Then press Enter.")
        kept, taken = list[Seen | None](), -math.inf
        while len(kept) < camera.SOME:
            image, taken = webcam.picture(after=taken)
            kept.append(sheet.see(image))
        if not any(kept):
            typer.echo("The camera doesn't see the sheet, so nobody will notice if it is moved.")
            return place
        try:
            return camera.remember(kept, place)
        except NotGoodEnough as error:
            typer.echo(str(error))


def _ask_for_a_place(webcam: cameras.Webcam, lens: Lens, page: Page, question: str) -> camera.Place:
    while True:
        _wait_and_show(webcam, page, question)
        image, _ = webcam.picture()
        try:
            return camera.place(sheet.see(image), lens)
        except NotGoodEnough as error:
            typer.echo(str(error))


def _wait_and_show(webcam: cameras.Webcam, page: Page, question: str) -> None:
    with _film(webcam, page):
        keys.ask(question)


def _touch_points(arm: _Arm, kinematics: Kinematics, letters: list[str]) -> touch.Touched:
    typer.echo(
        "\nKeep the gripper closed, and put its fingertips exactly on each point of the sheet."
    )
    touches, again = dict[str, Array](), letters
    while True:
        for letter in again:
            typer.echo(f"\nTouch point {letter}, and hold still.")
            touches[letter] = arm.touch()
        try:
            return touch.fit(kinematics, touches, zeros_are_right=arm.zeros_are_right)
        except NotGoodEnough as error:
            typer.echo(f"\n{error}")
            wrong = error.letter if isinstance(error, touch.Mistaken) else None
            again = [wrong] if wrong else letters


def _mark(image: Image, seen: Seen | None) -> Image:
    """The corners that were found."""
    if seen is None:
        return image
    cv2, marked = cameras.opencv(), image.copy()
    for x, y in seen.pixels.round().astype(int).tolist():
        cv2.circle(marked, (x, y), 4, (0, 200, 80), 2)
    return marked
