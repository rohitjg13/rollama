"""Trials on a real arm. The computer chooses where things go, as people can't do that randomly."""

import contextlib
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from ropaca import APP_NAME, cameras, own, recorder
from ropaca.cli import keys, real, words
from ropaca.cli.page import Page
from ropaca.matcher import Level
from ropaca.protocol import Refused, SceneObject
from ropaca.recorder import Run
from ropaca.robot import Robot
from ropaca.runtime import run as runtime
from ropaca.runtime.run import Options, Params
from ropaca.runtime.worker import WorkerFailed
from ropaca.safety import SafetyStop
from ropaca.schemas import Skill
from ropaca.types import Array, View

# RGB, for the outlines in the picture.
PAINT = {
    "red": (255, 60, 60),
    "orange": (255, 150, 0),
    "yellow": (255, 230, 0),
    "green": (0, 230, 90),
    "blue": (60, 140, 255),
    "purple": (190, 90, 255),
}

CATCH = "The gripper opens now. Catch what it holds, and press Enter."
DROPS = "The gripper opens now, and drops what it holds. Keep your hands away, and press Enter."
STAYS_ON = (
    "The arm stays switched on in between, because each start is one more jump. So reach in from "
    "the side, only\nfor a moment, and never between the arm and the table. Keep your face away."
)


def test(
    arm: str,
    mine: real.Mine,
    folder: Path,
    skill: Skill,
    params: Params,
    config: own.Config,
    level: Level,
    number: int,
    first: int,
    say: Callable[[str], None],
    stop: threading.Event,
    device: str | None = None,
) -> list[Run]:
    """`number` trials, with scenes from the seed `first` on. Stops early if `stop` is set."""
    began, robot = datetime.now(UTC), mine.robot
    guesses, holds = robot.profile.controller.guesses, real.still_holds(robot, config.port)
    ended: list[Run] = []
    with real.looking(skill, config, mine) as eyes:
        speed = real.speed_for(skill, folder, mine)  # the same for all, whatever happens
        say(real.about_to(skill, mine, config, speed, level, holds=holds))
        if speed < 1:
            say(
                f"That goes for all {number} trials. To test it at full speed, run it once first: "
                f"`{APP_NAME} run {skill.name}`."
            )
        say(
            f"There are {number} trials. Before each one, put things on the table exactly where it "
            "says.\nThen take your hands away before you press Enter."
        )
        if guesses:
            say(STAYS_ON)
        real.ask_to_begin()
        with contextlib.suppress(KeyboardInterrupt):  # at a question. Then `stop` is set too
            for seed in range(first, first + number):
                if stop.is_set():
                    break
                say(f"\nTrial {len(ended) + 1} of {number}")
                try:
                    objects = runtime.lay_out(robot, folder, skill, params, [seed], stop)[0]
                    # A pen stays in the hand.
                    if ended and any(thing.shape != "pen" for thing in objects):
                        keys.ask(DROPS if guesses else CATCH)
                        _open(mine, robot, say, stop)
                except (Refused, WorkerFailed, SafetyStop) as error:
                    say(str(error))
                    break
                _prepare(eyes, objects, say)
                options = Options(
                    seed,
                    speed,
                    test=began,
                    calibration=mine.calibration,
                    simulated=mine.simulated,
                    device=device,
                )
                run = real.perform(
                    arm,
                    mine,
                    folder,
                    skill,
                    params,
                    options,
                    eyes,
                    say,
                    stop,
                    objects,
                    limp=not (ended or holds or real.is_in_ros(robot)),
                )
                ended.append(run)
                say(f"  Run {run.id}. {words.ending(run, told=True)}")
                if not run.invalid and not stop.is_set():
                    ended[-1] = _ask_whether_it_counts(run)
    return ended


def _open(mine: real.Mine, robot: Robot, say: Callable[[str], None], stop: threading.Event) -> None:
    """The gripper. All that stops a run stops this too."""
    with keys.pressed(lambda key: stop.set() if key == " " else None):
        runtime.let_go(
            mine.backend,
            robot,
            say=say,
            stop=stop,
            reachable=lambda safety: real.reachable("the gripper", safety, stop),
        )


def where(thing: SceneObject) -> str:
    """As someone can measure it with a ruler."""
    if thing.shape == "pen":
        return f"in the gripper, and sticks out {thing.size[2] * 100:.0f} cm beyond the fingertips"
    x, y, _ = thing.position
    side = "left" if y > 0 else "right"
    square = thing.size[0] == thing.size[1]
    long = 90 if thing.size[1] > thing.size[0] else 0  # how far its longer side is turned already
    turn = round(np.degrees(thing.turn) + long) % (90 if square else 180)
    first = "" if square else " its longer side pointing away from the arm, and then"
    turned = f",{first} turned by {turn}° anticlockwise" if turn or first else ""
    return (
        f"{100 * x:.0f} cm in front of the middle of the arm's base, and {100 * abs(y):.0f} cm to "
        f"the {side}{'' if thing.shape in ('ball', 'button') else turned}"
    )


def _ask_whether_it_counts(run: Run) -> Run:
    why = keys.ask(
        "Press Enter if that counts. If the trial itself went wrong, because a thing was in\nthe "
        "wrong place for example, write what happened:"
    ).strip()
    if why:
        recorder.leave_out(run.id, why)
    return recorder.load(run.id)


def _prepare(
    eyes: Mapping[str, cameras.Webcam], objects: tuple[SceneObject, ...], say: Callable[[str], None]
) -> None:
    """Say and show where everything has to be, and wait until it is there."""
    for thing in objects:
        say(f"  Put the {thing.name} {where(thing)}.")
    if objects:
        say("  Take everything else away.")
    question = "Press Enter when everything is in its place and your hands are away."
    if not (eyes and objects):
        keys.ask(question)
        return
    webcam, over = next(iter(eyes.values())), threading.Event()
    with Page(lambda at: say(f"  The outlines at {at} show where.")) as page:

        def film() -> None:
            while not over.is_set():
                try:
                    page.show(outlined(webcam.take(), objects))
                except OSError:  # the run says so
                    return

        thread = threading.Thread(target=film, daemon=True)
        thread.start()
        try:
            keys.ask(question)
        finally:
            over.set()
            thread.join()


def outlined(view: View, objects: tuple[SceneObject, ...]) -> NDArray[np.uint8]:
    """The picture, with the edges of these things drawn where they should be."""
    cv2, image = cameras.opencv(), view.image.copy()
    for thing in objects:
        corners = pixels(view, _corners(thing)).round().astype(np.int32)
        bottom, top = corners[:4], corners[4:]
        sides = [np.array(pair) for pair in zip(bottom, top, strict=True)]
        cv2.polylines(image, [bottom, top], True, PAINT[thing.colour], 2)
        cv2.polylines(image, sides, False, PAINT[thing.colour], 1)
    return image


def pixels(view: View, points: Array) -> Array:
    """Where points in the base frame are in the picture."""
    cv2, lens = cameras.opencv(), view.lens
    matrix = np.array([[lens.fx, 0, lens.cx], [0, lens.fy, lens.cy], [0, 0, 1]])
    turn, _ = cv2.Rodrigues(view.rotation.T)
    move = -view.rotation.T @ view.position
    distortion = np.array(lens.distortion or (0.0,) * 5)
    found: Array = cv2.projectPoints(points, turn, move, matrix, distortion)[0].reshape(-1, 2)
    return found


def _corners(thing: SceneObject) -> Array:
    """Of the box around it: four below, and then the four above them."""
    length, width, height = thing.size
    c, s = np.cos(thing.turn), np.sin(thing.turn)
    flat = np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)]) / 2 * (length, width)
    flat = flat @ np.array([[c, s], [-s, c]]) + thing.position[:2]
    return np.vstack([np.column_stack([flat, np.full(4, z)]) for z in (0, height)])
