"""Moves an arm by hand, with the keyboard. A joint only turns while its key is held."""

import contextlib
import math
import sys
import threading
import time
from collections.abc import Callable

import numpy as np
import typer

from ropaca import APP_NAME, own
from ropaca.cli import keys, real, words
from ropaca.kinematics import Kinematics, plan
from ropaca.protocol import Refused, Result
from ropaca.robot import Robot
from ropaca.runtime.controller import Controller, Path
from ropaca.runtime.run import HOLDS_ITSELF, STANDS_BY_ITSELF, connected, switch_on
from ropaca.safety import NO_REACTION, SafetyStop
from ropaca.sim import Simulation
from ropaca.types import TICK, Array, Backend, JointTargets, now

SPEED = 0.25

# Seconds that one press counts for. A key that is held down repeats itself faster than HOLD, but
# only after a pause. A single tap counts for less, because exact places need small nudges.
TAP, HOLD = 0.05, 0.15

UP, DOWN, RIGHT, LEFT = "\x1b[A", "\x1b[B", "\x1b[C", "\x1b[D"


class Steering:
    """Turns keys into small steps. The safety layer decides how much of each the arm takes."""

    def __init__(self, robot: Robot, clock: Callable[[], float] = now) -> None:
        self.joint = 0
        self.over = self.home = self.resting = False
        self._count, self._clock = len(robot.joints), clock
        self._fastest = robot.max_speed * SPEED * TICK * _ways(robot)
        self._brakes = robot.max_accel * TICK**2 / 2
        self._grip = SPEED * TICK / robot.profile.gripper.seconds_to_close
        self._pressed = ("", -math.inf)  # and until when it counts
        self._tapped = -math.inf
        self._before: JointTargets | None = None

    def begin(self) -> None:
        """Start from an arm that stands still, wherever something else has moved it."""
        self.home, self._before = False, None

    def press(self, key: str) -> None:
        """Called from the thread that reads the keyboard."""
        if key in (UP, DOWN, LEFT, RIGHT):
            before, self._tapped = self._tapped, self._clock()
            held = key == self._pressed[0] and self._tapped - before <= HOLD
            self._pressed = (key, self._tapped + (HOLD if held else TAP))
        elif key == "\t":
            self.joint = (self.joint + 1) % self._count
        elif key.isdecimal() and 1 <= int(key) <= self._count:
            self.joint = int(key) - 1
        elif key == "h":
            self.home = True
        elif key == "q":
            self.over = True

    def step(self, sent: JointTargets) -> JointTargets:
        """The next target, a little past the last one. Without a key, the arm slows down."""
        key, until = self._pressed
        if self._clock() > until or self.over or self.home:
            key = ""
        wish = np.zeros(self._count)
        wish[self.joint] = {RIGHT: 1, LEFT: -1}.get(key, 0) * self._fastest[self.joint]
        last = sent.joints - self._before.joints if self._before else wish * 0
        self._before = sent
        step = np.clip(wish, last - self._brakes, last + self._brakes)
        gripper = sent.gripper + {UP: self._grip, DOWN: -self._grip}.get(key, 0)
        self.resting = not (step.any() or key)
        return JointTargets(sent.joints + step, min(max(gripper, 0.0), 1.0))


def _ways(robot: Robot) -> Array:
    """1 for each joint, or -1 if the right arrow key would swing the hand to the left."""
    kinematics, home = Kinematics(robot), robot.home
    here = np.array(kinematics.tool(home).position)
    nudges = 0.01 * np.eye(len(home))
    moves = np.array([kinematics.tool(home + nudge).position - here for nudge in nudges])
    swings = np.argmax(np.abs(moves), axis=1) == 1
    return np.where(swings & (moves[:, 1] > 0), -1.0, 1.0)


def control(
    robot: Robot,
    config: own.Config | None,
    stop: threading.Event,
    show: Callable[[Simulation], contextlib.AbstractContextManager[object]],
) -> None:
    """`config` is None for a simulated arm, and `show` is for people who want to watch that."""
    names = [joint.name.replace("_", " ") for joint in robot.profile.joints]
    backend: Backend
    watching: contextlib.AbstractContextManager[object] = contextlib.nullcontext()
    if config:
        mine = real.mine(robot, config)
        robot, backend = mine.robot, mine.backend
    else:
        backend = simulation = Simulation(robot, ())
        watching = show(simulation)
    steering, line = Steering(robot), Line()
    holds = real.still_holds(robot, config.port) if config else False
    what = f"on {config.port}. {mine.what}" if config else "simulated"
    typer.echo(_help(names, robot, what, real.stay(robot, holds=holds) if config else ""))
    for note in mine.notes if config else ():
        typer.echo(note)
    if config:
        real.ask_to_begin()

    itself, due = threading.Event(), now()  # whether the arm holds itself by now

    def key(pressed: str) -> None:
        if pressed == " ":
            stop.set()
        elif itself.is_set():
            steering.press(pressed)

    def tick(controller: Controller) -> bool:
        """After every step. Whether to go on steering."""
        nonlocal due
        if not config:  # a simulation is as fast as the computer allows
            due = max(due + TICK, now())
            time.sleep(max(0.0, due - now()))
        state = controller.state
        degrees = math.degrees(state.joints[steering.joint])
        unsure = " (estimated)" if state.estimated else ""
        line.show(
            f"  {steering.joint + 1} {names[steering.joint]:<16}{degrees:6.0f}°{unsure}"
            f"    gripper {state.gripper:4.0%} open"
        )
        return not ((steering.over or steering.home) and steering.resting)

    try:
        with (
            keys.pressed(key),
            watching,
            connected(backend, robot, SPEED, line.say) as safety,
            # A simulated arm must not take the place of a real one that someone may have to stop.
            real.reachable(f"{APP_NAME} control", safety, stop)
            if config
            else contextlib.nullcontext(),
        ):
            switch_on(safety, stop, line.say)
            if config:
                held = STANDS_BY_ITSELF if safety.read().estimated else HOLDS_ITSELF
                line.say(f"{'' if real.is_in_ros(robot) else held + ' '}Now the keys work.")
            itself.set()
            with Controller(
                safety,
                live=bool(config),
                limit=math.inf,
                stop=stop,
                on_tick=lambda state, sent: None,
            ) as controller:
                while not steering.over:
                    controller.steer(steering.step, lambda: tick(controller))
                    if steering.home:
                        _go_home(controller, robot, safety.obstacle, line.say)
                        steering.begin()
            safety.stop()
    except (Refused, SafetyStop) as error:
        if str(error) != line.said:  # the safety layer has often said it already
            line.say(str(error))
        if config and NO_REACTION not in str(error):
            line.say(real.how_to_let_go(robot))
        ended = Result(success=False, code=error.code)
        raise typer.Exit(words.STOPPED if stop.is_set() else words.exit_code(ended)) from None


def _go_home(
    controller: Controller,
    robot: Robot,
    obstacle: Callable[[Array, float], str | None],
    say: Callable[[str], None],
) -> None:
    if motion := way_home(controller.sent, robot, obstacle, say):
        controller.follow(motion)
        say("It is home.")


def way_home(
    sent: JointTargets,
    robot: Robot,
    obstacle: Callable[[Array, float], str | None],
    say: Callable[[str], None],
) -> Path | None:
    motion = plan(Kinematics(robot), [sent.joints, robot.home], SPEED)
    for moment in np.arange(0, motion.duration + TICK, TICK):
        if why := obstacle(motion.at(moment), sent.gripper):
            say(f"It can't go straight home from here, because {why}. Turn the joints yourself.")
            return None
    return motion


class Line:
    """One line at the bottom that changes, and messages that stay above it."""

    def __init__(self) -> None:
        self._text = self.said = ""

    def show(self, text: str) -> None:
        if text != self._text:
            self._write(f"\r\x1b[2K{text}")
            self._text = text

    def say(self, text: str) -> None:
        self.said = text
        self._write(f"\r\x1b[2K  {text}\n{self._text}")

    def end(self) -> None:
        """Leave it there. The next one begins on a line of its own, even if it says the same."""
        self._write("\n")
        self._text = ""

    def _write(self, text: str) -> None:
        sys.stdout.write(text)
        sys.stdout.flush()


def _help(names: list[str], robot: Robot, where: str, stay: str) -> str:
    joints = "\n".join(f"  {i + 1}            the {name}" for i, name in enumerate(names))
    note = "The keys only work while this window is in front."
    if stay:
        note = f"{stay}\nIf it moves the wrong way, let go of the key."
    return f"""
Move the {robot.profile.display_name}, {where}. Choose a joint, and hold an arrow key to turn it.

{joints}
  Tab          the next joint
  Left, Right  turn it
  Up, Down     open and close the gripper
  h            go home
  Space        stop at once, and end
  q            end

{note}
"""
