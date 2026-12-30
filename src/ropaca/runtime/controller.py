"""The control loop. In every tick it works out the next target, sends it and reads the arm."""

import math
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from types import TracebackType
from typing import Protocol, Self

import numpy as np

from ropaca.protocol import Refused
from ropaca.runtime.realtime import punctual
from ropaca.safety import SafetyLayer, SafetyStop
from ropaca.types import TICK, Array, JointTargets, RobotState, now

# A real arm is told to stop if a tick comes this late, because then something is badly wrong with
# the computer.
LATEST = 0.1

# Every call to an arm is over long before that many seconds, unless its driver hangs.
PATIENCE = 1.0

# The safety layer may round what it sends. A larger difference means that it held the arm back.
SAME = 1e-3

# When the arm counts as standing still in its place, and how long to wait for that. In radians and
# seconds. An arm that something holds back never gets there, and after that time the skill goes on.
STILL, THERE = np.radians(0.05), np.radians(0.25)
STILL_GRIPPER = 0.002
SETTLE = 1.0

# Seconds that it remembers where the arm was. No picture that anyone uses is older.
LATELY = 0.5


class Hangs(SafetyStop):
    """The arm's driver doesn't come back. Whoever calls it now has to wait as well."""

    def __init__(self) -> None:
        why = "The arm hasn't reacted for a second, not even to a stop. Switch off its power now."
        super().__init__("hardware_fault", why)


# How fast to go on, from 0 to 1, after what the arm says.
type Pace = Callable[[RobotState], float]


def as_asked(state: RobotState) -> float:
    return 1


@dataclass
class _Script:
    """What to send, as a function of the seconds since it began."""

    at: Callable[[float], JointTargets]
    seconds: float
    exact: bool = True  # whether the run is over if the arm can't do it
    pace: Pace = as_asked
    elapsed: float = 0.0


class Path(Protocol):
    """A movement that ends at rest."""

    duration: float  # seconds

    def at(self, time: float, /) -> Array: ...


class Flag(Protocol):
    """A `threading.Event`, or one that several processes share."""

    def is_set(self) -> bool: ...


class Controller:
    """Moves the arm for as long as a run lasts. Use it as a context manager.

    With a real arm (`live`) the ticks come from a thread, fifty times a second, so that the arm is
    still being held while a skill thinks. A simulation only ticks while a skill waits for the arm
    and stands still in between, which makes a run repeatable, and as fast as the computer allows.
    """

    def __init__(
        self,
        safety: SafetyLayer,
        *,
        live: bool,
        limit: float,
        stop: Flag,
        on_tick: Callable[[RobotState, JointTargets], None],
    ) -> None:
        """Setting `stop`, from any thread or a signal handler, stops the arm within a tick.

        `limit` is how long the run may take, in seconds of the arm's own time.
        """
        self._safety = safety
        self._stop = stop
        self._on_tick = on_tick
        self.state = safety.read()
        self._lately = deque([self.state], maxlen=round(LATELY / TICK))
        self.sent = JointTargets(self.state.joints, self.state.gripper)
        self._end = self.state.time + limit
        self._limit = limit
        self._script = _Script(lambda _: self.sent, 0)
        self._over: Exception | None = None
        self._ticked = threading.Condition()
        self._closed = threading.Event()
        self._thread = threading.Thread(target=self._keep_ticking, daemon=True) if live else None

    def __enter__(self) -> Self:
        if self._thread:
            self._thread.start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._closed.set()
        if self._thread:
            self._thread.join(PATIENCE)

    # --- For the skill's side ---

    @property
    def left(self) -> float:
        """Seconds until the time of the run is up."""
        return max(0.0, self._end - self.state.time)

    @property
    def passed(self) -> float:
        """Seconds since the run began."""
        return self.state.time - self._end + self._limit

    def at(self, time: float) -> RobotState:
        """Where the arm was then, for a picture that was taken a moment ago."""
        return min(tuple(self._lately), key=lambda state: abs(state.time - time))

    def follow(self, motion: Path, pace: Pace = as_asked) -> None:
        """Move, and come back once the arm has arrived and stands still. With a `pace`, that takes
        longer."""
        gripper = self.sent.gripper
        self._play(motion.duration, lambda t: JointTargets(motion.at(t), gripper), pace)
        self._settle()

    def grip(self, opening: float, seconds_to_close: float) -> None:
        """Move the fingers, and come back once they stop. Something may be in between."""
        joints, start = self.sent.joints, self.sent.gripper
        seconds = max(abs(opening - start) * seconds_to_close, TICK)
        self._play(seconds, lambda t: JointTargets(joints, start + (opening - start) * t / seconds))
        self._settle()

    def steer(
        self, step: Callable[[JointTargets], JointTargets], goes_on: Callable[[], bool]
    ) -> None:
        """Let a person decide. `step` gets what was sent last, and says what comes next.

        The safety layer may hold the arm back, which ends nothing here. It has to stand still when
        `goes_on` ends it.
        """
        self.check()
        self._script = _Script(lambda _: step(self.sent), math.inf, exact=False)
        while goes_on():
            self._next()

    def rest(self) -> None:
        """Hold still until the arm has come to rest. After a stop, it may still be braking."""
        self.steer(lambda sent: sent, lambda: False)  # from now on, being held back ends nothing
        self._settle()

    def wait(self, seconds: float) -> None:
        hold = self.sent
        self._play(seconds, lambda _: hold)

    def check(self) -> None:
        """Raises the reason why the run is over, if it is."""
        if self._stop.is_set():
            self._finish(Refused("stopped_by_user", "You stopped it."))
        if self._over:
            raise self._over

    # --- The loop itself ---

    def _play(
        self, seconds: float, at: Callable[[float], JointTargets], pace: Pace = as_asked
    ) -> None:
        self.check()
        script = self._script = _Script(at, seconds, pace=pace)
        # Half a tick, so that rounding can't add a whole one.
        while script.elapsed < seconds - TICK / 2:
            self._next()

    def _settle(self) -> None:
        for _ in range(round(SETTLE / TICK)):
            before = self.state
            self._next()
            moved = np.abs(self.state.joints - before.joints).max()
            missing = np.abs(self.state.joints - self.sent.joints).max()
            fingers = abs(self.state.gripper - before.gripper)
            if moved < STILL and missing < THERE and fingers < STILL_GRIPPER:
                return

    def _next(self) -> None:
        """Let one tick happen."""
        if self._thread is None:
            self._tick()
        else:
            with self._ticked:
                ticked = self._ticked.wait(PATIENCE)
            if not ticked and self._over is None:
                self._over = Hangs()
        self.check()

    def _tick(self) -> None:
        if self._stop.is_set():
            return
        script = self._script
        elapsed = min(script.elapsed + script.pace(self.state) * TICK, script.seconds)
        wanted = script.at(elapsed)
        sent = self._safety.send(wanted)
        self.state, self.sent = self._safety.read(), sent
        self._lately.append(self.state)
        self._on_tick(self.state, sent)
        script.elapsed = elapsed
        away = max(np.abs(sent.joints - wanted.joints).max(), abs(sent.gripper - wanted.gripper))
        if away > SAME and script.exact:
            why = self._safety.obstacle(wanted.joints, wanted.gripper)
            why = why or "it would have moved faster than this arm may"
            self._finish(Refused("collision_risk", f"The arm was held back, because {why}."))
        elif self.state.time > self._end:
            self._finish(Refused("timeout", f"It wasn't finished after {self._limit:g} seconds."))

    def _finish(self, why: Exception) -> None:
        """The run is over. Only the first reason counts."""
        if self._over is None:
            self._over = why
            self._safety.stop()

    def _keep_ticking(self) -> None:
        with punctual():
            self._tick_on_time()

    def _tick_on_time(self) -> None:
        due = now()
        while not self._closed.is_set() and self._over is None:
            try:
                self.check()
                self._tick()
                due += TICK
                late = now() - due
                if late > LATEST:
                    self._safety.fault("timeout", f"The computer was {late:.1f} seconds late.")
                if late > TICK:  # what was missed is gone. Caught up, it would come in a burst
                    due = now()
            except Exception as error:  # whatever it is, the skill's side has to hear about it
                self._over = self._over or error
            with self._ticked:
                self._ticked.notify_all()
            self._closed.wait(max(0.0, due - now()))
