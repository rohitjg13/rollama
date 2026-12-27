"""Finds out how a camera sees and where it stands, with a printed sheet that the arm touches.

The arm's motors are off.
"""

import contextlib
import math
import threading
from pathlib import Path

import numpy as np
import typer
from numpy.typing import NDArray

from ropaca import APP_NAME, cameras, own
from ropaca.calibration import NotGoodEnough, camera, sheet, touch
from ropaca.calibration.sheet import CHECK, POINTS, Paper, Seen
from ropaca.cli import keys, words
from ropaca.cli.page import Page
from ropaca.cli.wizard import choose, save, shifted, watch
from ropaca.kinematics import Kinematics
from ropaca.robot import Robot
from ropaca.serial_bus import Encoders
from ropaca.serial_bus.fitting import Fitting
from ropaca.types import Array, Lens

# Millimetres. With more, the arm would miss things.
TOO_FAR = 10.0
WRONG_SIZE = 0.6
# How uncertain the focal length may be, as a part of it. Then more pictures are taken, up to these.
VAGUE, MANY = 0.005, 24

type Image = NDArray[np.uint8]


def print_sheet(paper: Paper) -> None:
    file = Path(f"{APP_NAME}-sheet-{paper}.pdf")
    file.write_bytes(sheet.pdf(paper))
    typer.echo(
        f'Saved {file}. Print it at 100 % or "actual size", and measure the line at the bottom: it '
        "has\nto be exactly 100 mm long."
    )


def calibrate(
    role: str, robot: Robot, config: own.Config, before: own.Calibration, *, open_browser: bool
) -> None:
    """Raises OSError and ImportError with a sentence for the user."""
    typer.echo(f"""
This shows {APP_NAME} what the {role} camera sees and where it stands. It takes about ten minutes,
and you move the arm by hand, with its motors off.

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
            place, new = _where(webcam, lens, robot, config, before, page)
        finally:
            webcam.close()
    # Any other camera was placed with the zero points of before.
    others = before.cameras if new.zeros == before.zeros else {}
    place = place.model_copy(update={"name": cameras.found().get(number, "")})
    own.save(new.model_copy(update={"cameras": {**others, role: place}}))
    own.save(config.model_copy(update={"cameras": {**config.cameras, role: number}}))
    typer.echo(
        f"\nThe {role} camera is calibrated: in the check, it was {place.error_mm:.0f} mm off. If "
        "you move it or\nthe arm, calibrate it again."
    )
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


def _where(
    webcam: cameras.Webcam,
    lens: Lens,
    robot: Robot,
    config: own.Config,
    before: own.Calibration,
    page: Page,
) -> tuple[own.CameraPlace, own.Calibration]:
    """The camera's place, and the arm's calibration with better zero points."""
    typer.echo(
        "\nNow the place. Tape the sheet flat to the table, where the arm works and can reach all "
        "of it, and\nwhere the camera sees all of it."
    )
    robot, encoders = before.fit(robot)
    if not isinstance(encoders, Encoders):
        raise ValueError(f"{APP_NAME} can't place the camera of an arm with hobby servos yet.")
    kinematics, fitting = Kinematics(robot), Fitting(robot, config.port)
    try:
        typer.echo("Then hold the arm by its upper arm. If it is stiff, it goes limp now.")
        keys.ask("Press Enter once you hold it.")
        fitting.begin()
        typer.echo("\nTake the arm out of the camera's way.")
        while True:
            seen = _ask_for_a_place(webcam, lens, page, "Then press Enter.")
            found = _touch_points(fitting, kinematics, encoders, [p for p in POINTS if p != CHECK])
            typer.echo("\nTake the arm out of the camera's way again.")
            again = _ask_for_a_place(webcam, lens, page, "Then press Enter.")
            if np.linalg.norm(seen.position - again.position) < 0.003:
                break
            typer.echo("The sheet or the camera has moved meanwhile. Once more, please.")
        better = shifted(encoders, fitting, found.shift)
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
        typer.echo(f"\nNow touch point {CHECK} with the closed fingertips, and hold still.")
        watch(fitting, lambda: ["Then press Enter."])
        off = 1000 * math.dist(seen_at, kinematics.tool(fitting.angles(better)).position[:2])
        if off > TOO_FAR:
            raise words.stop(
                f"The camera sees point {CHECK} {off:.0f} mm away from where the arm touched it. "
                "That is too much: the arm would miss things. Nothing was saved. Measure the line "
                "on the sheet, and begin again.",
                words.HARDWARE,
            )
        after = before.model_copy(
            update={
                "zeros": dict(zip(before.zeros, better.zeros, strict=True)),
                # The arm stops at the same places as before, but these have other names now.
                "ends_deg": {
                    name: (round(low + more, 1), round(high + more, 1))
                    for (name, (low, high)), more in zip(
                        before.ends_deg.items(), np.degrees(found.shift).tolist(), strict=True
                    )
                },
            }
        )
        limits = [joint.limits_deg for joint in after.fit(robot)[0].profile.joints]
        save(fitting, better, dict(zip(after.ends_deg, limits, strict=True)))
    finally:
        fitting.close()
    return place.model_copy(update={"error_mm": max(0.1, round(off, 1))}), after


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


def _touch_points(
    fitting: Fitting, kinematics: Kinematics, encoders: Encoders, letters: list[str]
) -> touch.Touched:
    typer.echo(
        "\nKeep the gripper closed, and put its fingertips exactly on each point of the sheet."
    )
    touches, again = dict[str, Array](), letters
    while True:
        for letter in again:
            typer.echo(f"\nTouch point {letter}, and hold still.")
            watch(fitting, lambda: ["Then press Enter."])
            touches[letter] = fitting.angles(encoders)
        try:
            return touch.fit(kinematics, touches)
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
