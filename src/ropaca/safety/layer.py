"""The only way to an arm's motors. Every command to every arm goes through here."""

import contextlib
import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from enum import StrEnum, auto
from functools import partial, wraps
from typing import Concatenate

import numpy as np
from numpy.typing import NDArray

from ropaca import APP_NAME
from ropaca.robot import Robot
from ropaca.safety.obstacles import Obstacles
from ropaca.safety.steps import NOTICEABLE, Steps
from ropaca.schemas.skill import FailureCode
from ropaca.types import (
    TICK,
    Array,
    Backend,
    Before,
    JointTargets,
    RobotInfo,
    RobotState,
    StopMode,
    ignore,
)

# Seconds at a joint's full speed. A program that sends in every tick moves a tenth of this at most,
# so it may even miss a few ticks. A command further away than this can't belong to a movement, and
# whoever sent it is broken.
JUMP = 0.2

# A servo hangs a few degrees under a load, and follows about a tenth of a second behind when it
# moves. If a joint is further away from its command for half a second, something is in its way.
HANGS, FOLLOWS = math.radians(9), 0.15
HALF_A_SECOND = round(0.5 / TICK)

# An arm hangs a little below what its motors are told, so they are told to go that much further, at
# most by `HANGS`. It learns how far while the arm stands still, in about this many seconds. Faster
# would start to swing on an arm that `FOLLOWS`. While the arm moves, nothing is learned, because it
# is also late then, and nobody could tell the two apart.
CORRECTS = 0.4

# The limits count one tick for each command, so a loop that hurries, say to catch up after a pause,
# would make a real arm faster than its limits. The arm's own clock shows that, and also when its
# readings are old. Clocks differ a little, and a loop may make up for a few late ticks. So commands
# may come this much faster, and this many seconds early.
HURRY, EARLY = 1.1, 0.1

# Radians. An arm that is this close to where it was hasn't moved.
STAYED = 0.05

# An opening is often read a little past its ends. Further than that, the fingers would snap back
# once their motor is switched on.
LOOSE = 0.1

MISTAKE = "That is a mistake in the program. Correct it before you start again."
CHECK = "Check the arm, its power and its cable before you start again."
BY_HAND = (
    f"Move it by hand, close to its home pose, and try again. `{APP_NAME} control --sim` shows "
    "that pose. If the arm is stiff, switch off its power first."
)
NO_REACTION = "The arm doesn't react to a stop. Switch off its power now."


class State(StrEnum):
    disconnected = auto()
    connected = auto()
    ready = auto()  # it answers, and what it says makes sense
    enabled = auto()
    running = auto()
    holding = auto()
    fault = auto()


MOTORS_ON = (State.enabled, State.running, State.holding)


class SafetyStop(Exception):
    """The arm was stopped, or not allowed to start. The message says why, and what to do next."""

    def __init__(self, code: FailureCode, message: str) -> None:
        self.code: FailureCode = code
        super().__init__(message)


class WrongState(RuntimeError):
    """This call isn't possible right now. The message says what has to come first."""


def _in_turn[**P, T](
    method: Callable[Concatenate["SafetyLayer", P], T],
) -> Callable[Concatenate["SafetyLayer", P], T]:
    """For methods that use the backend. Only one can at a time, and stops go before all of them.

    This isn't a context manager, because Ctrl+C can hit one after it took the lock and before its
    `with` block begins. It would keep the lock while the program deals with the Ctrl+C, and no stop
    would get through until then.
    """

    @wraps(method)
    def call(self: "SafetyLayer", /, *args: P.args, **kwargs: P.kwargs) -> T:
        if self._busy == threading.get_ident():
            # From a signal handler or the backend itself, halfway through another call on the same
            # thread. That call couldn't know that the arm has moved on.
            raise RuntimeError("Only stop() and fault() can interrupt another call.")
        if self._waiting:
            time.sleep(0.001)  # or a busy loop could keep taking the next turn before a stop does
        try:
            with self._lock:
                try:
                    self._busy = threading.get_ident()
                    return method(self, *args, **kwargs)
                except (SafetyStop, WrongState):
                    raise
                except KeyboardInterrupt:  # nobody knows how far the call got
                    self._fail("stopped_by_user", "Someone pressed Ctrl+C.")
                    raise
                except BaseException as error:
                    self._fail("hardware_fault", f"Something unexpected happened. {_told(error)}")
                    raise
                finally:
                    self._busy = None
                    self._carry_out_orders()
        finally:
            self._be_free()
            self._tell()

    return call


class SafetyLayer:
    """Holds an arm, and only lets it do what is safe.

    Whatever it is asked to do, all commands that it writes keep the arm inside its limits and its
    workspace, at a speed it can stop from, and clear of the table and itself. If the arm hangs
    below a command, the motors are told a little more, so that it gets there. There is no way
    around the layer. All methods may be called from any thread, and `stop` and `fault` also from a
    signal handler.
    """

    def __init__(
        self,
        backend: Backend,
        robot: Robot,
        *,
        speed: float = 1.0,
        on_event: Callable[[str], None] = lambda sentence: None,
    ) -> None:
        """`speed`, up to 1, caps all speeds. `on_event` gets a sentence when something is limited,
        stopped or refused."""
        if not 0 < speed <= 1:
            raise ValueError(f"The speed has to be above 0 and at most 1, but it is {speed}.")
        self.__backend = backend
        self._robot = robot
        self._on_event = on_event
        # Those who call `obstacle` get one of their own, so that they can't hold up a command.
        self._obstacles, self._obstacles_for_others = Obstacles(robot), Obstacles(robot)
        self._asking = threading.Lock()
        self._steps = Steps(self._obstacles, speed)  # what the arm should do
        self._motors = Steps(self._obstacles, speed)  # what its motors are told, in the same limits

        self._state = State.disconnected
        self._linked = False
        self._powered = False  # whether the motors may be on
        self._unstopped = False  # whether it was told to do something, and no stop got through yet
        self._cause: tuple[FailureCode, str] = ("hardware_fault", "")
        self._latest: RobotState | None = None  # the arm's state since the last command, if known
        self._sent: JointTargets | None = None
        self._asked = robot.home

        self._lock = threading.RLock()
        self._busy: int | None = None  # the thread that is using the backend right now
        self._orders: deque[Callable[[], object]] = deque()  # stops and faults still to carry out
        self._waiting: set[object] = set()  # calls of `stop` and `fault` that haven't returned
        self._stops = 0

        self._news: deque[str] = deque()
        self._said: dict[str, int] = {}
        self._ticks = 0

    @property
    def state(self) -> State:
        return self._state

    @property
    def stopped(self) -> bool:
        """Whether the arm confirmed the last stop, or was never told to do anything."""
        return not self._unstopped

    # --- What the runtime calls ---------------------------------------------------------------

    @_in_turn
    def connect(self) -> RobotInfo:
        self._need("Only call connect() once.", State.disconnected)
        info = self._ask(self.__backend.connect)
        self._linked, self._state = True, State.connected
        self._look()
        self._state = State.ready
        return info

    @_in_turn
    def enable(self, before: Before = ignore) -> None:
        """Switch the motors on. They hold the arm where it is, if it may be there.

        `before` hears of each part that could jump, as in Backend. It can raise SafetyStop.
        """
        self._need("Call connect() first, and enable() only once.", State.ready)
        state = self._look()
        if why := self._obstacles(state.joints, state.gripper):
            message = f"The arm can't start here, because {why}. {BY_HAND}"
            self._news.append(message)
            raise SafetyStop("collision_risk", message)
        self._powered = self._unstopped = True  # also if this fails halfway
        self._ask(self.__backend.enable, before)
        self._state, self._sent, self._latest = State.enabled, None, None

    @_in_turn
    def read(self) -> RobotState:
        self._need("Call connect() first.", *(set(State) - {State.disconnected}))
        self._latest = self._look()
        return self._latest

    def send(self, targets: JointTargets) -> JointTargets:
        """Take one step towards a posture. Call it once in every tick.

        Returns what was really sent, which is less if the rest wasn't safe. Raises SafetyStop if
        the arm was stopped, before or meanwhile.
        """
        # If a stop hasn't returned yet, this command comes too late already. The order matters: no
        # stop may begin and end unseen between these two.
        stops, late = self._stops, bool(self._waiting)
        command = self._send(targets, lambda: late or self._stops != stops or bool(self._orders))
        if self._state is State.fault:
            raise SafetyStop(*self._cause)
        if command is None or self._stops != stops:
            raise SafetyStop("stopped_by_user", "The arm was stopped while it was moving.")
        return command

    @_in_turn
    def _send(self, targets: JointTargets, stopped: Callable[[], bool]) -> JointTargets | None:
        self._need("Call connect() and then enable() first.", *MOTORS_ON)
        joints, gripper = self._understand(targets)
        if self._state is State.running:
            self._check_progress(self._latest or self._look())
        else:
            self._begin()
        self._check_jump(joints)
        held_back = self._steps.take(joints, gripper)
        command = JointTargets(_frozen(self._steps.joints.copy()), self._steps.gripper)
        told = self._correct(command)
        if stopped():
            return None
        self._latest, self._unstopped = None, True
        self._ask(self.__backend.write, told)
        self._sent, self._state = command, State.running
        self._ticks += 1
        if held_back:
            self._say(held_back)
        return command

    def fault(self, code: FailureCode, why: str) -> None:
        """Stop the arm until someone calls `reset`. `why` is a sentence for the user."""
        self._order(partial(self._fail, code, why))

    def stop(self, mode: StopMode | None = None) -> None:
        """Stop the arm. When this returns, nothing more is written until someone sends again.

        A loop on another thread that goes on sending would move the arm again, so tell it first. To
        end a run for good, use `fault`.
        """
        self._order(partial(self._stop, mode or self._robot.profile.stop_mode))

    @_in_turn
    def reset(self) -> None:
        """Leave a fault. After that the arm has to be enabled again."""
        if self._state is not State.fault:
            raise WrongState(f"The arm is {self._state}. There is no fault to reset.")
        if not self._linked:
            self._state = State.disconnected
            return
        self._state = State.connected
        self._look()
        self._state = State.ready

    @_in_turn
    def disconnect(self) -> None:
        """Works in every state, and stops the arm first. Only `reset` ends a fault, though."""
        if not self._linked:
            return
        if self._unstopped and self._state is not State.fault:
            self._stop(self._robot.profile.stop_mode)
        elif self._unstopped:  # the stop that belongs to the fault failed, or Ctrl+C hit it
            failed = self._halt(self._robot.profile.stop_mode)
            if failed and NO_REACTION not in self._cause[1]:
                self._news.append(NO_REACTION)
        self._linked = False
        self._ask(self.__backend.disconnect)
        if self._state is not State.fault:
            self._state = State.disconnected

    def obstacle(self, joints: Array, gripper: float) -> str | None:
        """Why the arm may not be in this posture, to go after "because". None if it may."""
        with self._asking:
            return self._obstacles_for_others(joints, gripper)

    # --- Checks before a command --------------------------------------------------------------

    def _understand(self, targets: JointTargets) -> tuple[Array, float]:
        """The numbers in a command, copied so that nobody can change them any more."""
        with contextlib.suppress(Exception):
            joints, gripper = np.array(targets.joints, dtype=float), float(targets.gripper)
            if joints.shape == self._robot.home.shape and np.isfinite([*joints, gripper]).all():
                return joints, gripper
        count = len(self._robot.joints)
        raise self._fail(
            "collision_risk",
            f"It got a command that isn't {count} joint angles and an opening. {MISTAKE}",
        )

    def _check_jump(self, joints: Array) -> None:
        # From the last request, or from what was made of it, which the program knows as well.
        jumps = np.minimum(abs(joints - self._asked), abs(joints - self._steps.joints))
        if (jumps > JUMP * self._robot.max_speed).any():
            worst = int(np.argmax(jumps / self._robot.max_speed))
            raise self._fail(
                "collision_risk",
                f"It was told to turn the {self._joint(worst)} by {math.degrees(jumps[worst]):.0f} "
                f"degrees at once. {MISTAKE}",
            )
        self._asked = joints

    def _begin(self) -> None:
        """The first command after enabling or a stop starts from where the arm really is."""
        state = self._look()
        # The program goes on from its last command, or from what it read after enabling. If the arm
        # is still as close to that as a servo gets, so does this. Otherwise the noise in a reading
        # would look like a movement, and the arm would sink a little with every stop.
        known = self._sent or self._latest
        near = known and np.max(abs(state.joints - known.joints)) < STAYED
        start = known if known and near else state
        if not (self._sent and near):
            self._sag = np.zeros(len(self._robot.joints))  # it was learned somewhere else
        if why := self._obstacles(start.joints, start.gripper):
            raise self._fail(
                "collision_risk", f"It can't move from where it is, because {why}. {BY_HAND}"
            )
        self._steps.start(start.joints, start.gripper)
        # The motors hold the arm where it is, so they go on from there and not with a jump.
        there = start if self._obstacles(state.joints, start.gripper) else state
        self._motors.start(there.joints, start.gripper)
        self._asked = self._steps.joints
        self._behind: NDArray[np.int_] = np.zeros(len(self._robot.joints), dtype=int)
        self._time, self._early = state.time, 0.0

    def _correct(self, command: JointTargets) -> JointTargets:
        """What the motors are told, so that the arm does this. It keeps all limits as well, or an
        arm that doesn't hang down after all would go past them."""
        goal = command.joints
        for share in (1, 0.75, 0.5, 0.25):  # at the edge of its space there is less room for it
            further = np.clip(command.joints + share * self._sag, *self._robot.limits.T)
            if not self._obstacles(further, command.gripper):
                goal = further
                break
        self._motors.take(goal, command.gripper, command.joints)
        self._corrected = bool(abs(self._motors.joints - goal).max() < NOTICEABLE)
        return JointTargets(
            _frozen(self._motors.joints.copy()),
            self._motors.gripper,
            _frozen(np.clip(self._motors.stopping, *self._robot.limits.T)),
        )

    def _learn(self, more: Array) -> None:
        """The arm stands still, and hangs this much further down than its motors were told for."""
        here = self._steps.joints
        there = here + np.clip(self._motors.joints - here + more, -HANGS, HANGS)
        there = np.clip(there, *self._robot.limits.T)
        if not self._obstacles(there, self._steps.gripper):  # or it would only pile up unused
            self._sag = there - here

    def _check_progress(self, state: RobotState) -> None:
        """Whether the arm follows, and whether the commands come at the right pace."""
        if not state.estimated:
            allowed = HANGS + FOLLOWS * abs(self._steps.step) / TICK
            missing = self._steps.joints - state.joints
            if self._corrected and not self._steps.step.any():  # or else it is only late
                brakes = self._robot.max_accel * TICK**2
                self._learn(np.clip(missing * TICK / CORRECTS, -brakes, brakes))
            away = abs(missing)
            self._behind = np.where(away > allowed, self._behind + 1, 0)
            worst = int(np.argmax(self._behind))
            if self._behind[worst] >= HALF_A_SECOND:
                raise self._fail(
                    "hardware_fault",
                    f"The {self._joint(worst)} is {math.degrees(away[worst]):.0f} degrees away "
                    "from where it should be. Something may be in its way, or its motor is too "
                    "weak or has no power. Clear that up before you start again.",
                )
        self._early = max(0.0, self._early + TICK / HURRY - (state.time - self._time))
        self._time = state.time
        if self._early > EARLY:
            raise self._fail(
                "hardware_fault",
                "Its clock runs behind the commands. Either what it says is old, or the program "
                f"sends more than {1 / TICK:.0f} commands a second. {CHECK}",
            )

    def _look(self) -> RobotState:
        """Read the arm's state. If anything is wrong with it, the arm stops."""
        state = self._ask(self.__backend.read)
        if state.problems:
            raise self._fail(
                "hardware_fault", f"It says that {' and '.join(state.problems)}. {CHECK}"
            )
        for note in state.notes:
            self._say(note)
        joints = np.array(state.joints, dtype=float)
        load = None if state.load is None else np.array(state.load, dtype=float)
        numbers = [state.time, state.gripper, *joints, *(() if load is None else load)]
        shapes = joints.shape == self._robot.home.shape and (load is None or load.ndim == 1)
        if not shapes or not np.isfinite(numbers).all():
            raise self._fail("hardware_fault", f"It says it is where no arm can be. {CHECK}")
        opening = min(max(float(state.gripper), 0.0), 1.0)
        return replace(
            state,
            joints=_frozen(joints),
            gripper=state.gripper if abs(opening - state.gripper) > LOOSE else opening,
            load=None if load is None else _frozen(load),
        )

    def _joint(self, index: int) -> str:
        return self._robot.profile.joints[index].name.replace("_", " ")

    # --- Stopping -----------------------------------------------------------------------------

    def _stop(self, mode: StopMode) -> None:
        self._stops += 1
        if not self._linked or (mode == "hold" and not self._powered):
            return  # `hold` would switch the motors on, and `enable` hasn't allowed that
        failure = self._halt(mode)
        if self._state is State.fault:
            if failure:
                self._news.append(NO_REACTION)
        elif failure:
            self._fail("hardware_fault", f"{failure} {CHECK}")
        elif self._state in MOTORS_ON:
            released = mode == "release"
            before, self._state = self._state, State.ready if released else State.holding
            if self._state is not before:
                self._news.append(
                    "The arm's motors are off." if released else "The arm holds its position."
                )

    def _fail(self, code: FailureCode, why: str) -> SafetyStop:
        """Stop the arm until it is reset. Returns the first cause, which all others follow from.

        Later faults don't stop the arm again. By then, someone may have let its motors go to free
        something, and `hold` would grip it once more.
        """
        if self._state is not State.fault:
            self._state, self._cause = State.fault, (code, why)
            if not self._linked:
                what = "The arm isn't connected."
            elif not self._powered:
                what = "The arm can't start."
            else:
                failed = self._halt(self._robot.profile.stop_mode)
                what = NO_REACTION if failed else "The arm was stopped."
            self._cause = (code, f"{what} {why}")
            self._news.append(self._cause[1])
        return SafetyStop(*self._cause)

    def _halt(self, mode: StopMode) -> str | None:
        """Tell the motors to stop. Returns what went wrong."""
        try:
            self.__backend.stop(mode)
        except Exception as error:
            return _told(error)
        self._powered, self._unstopped = mode == "hold", False
        return None

    # --- Taking turns -------------------------------------------------------------------------

    def _order(self, order: Callable[[], object]) -> None:
        """Do this before anything else, on whichever thread gets there first."""
        self._orders.append(order)  # from here on, a command that is on its way won't be written
        if self._busy == threading.get_ident():
            return  # A signal handler interrupted one of our own calls, which now does it instead.
        try:
            self._waiting.add(order)
            with self._lock:
                self._carry_out_orders()
            self._tell()
        finally:
            self._be_free()
            self._waiting.discard(order)

    def _be_free(self) -> None:
        """Once more, in case Ctrl+C hit the line that does it. Or every later stop would wait for a
        call that is long over."""
        if self._busy == threading.get_ident():
            self._busy = None

    def _carry_out_orders(self) -> None:
        while self._orders:
            try:
                self._busy = threading.get_ident()
                self._orders[0]()
                self._orders.popleft()
            finally:
                self._busy = None

    def _tell(self) -> None:
        """Pass on the news. Never inside a turn, because nobody knows how long this takes."""
        while True:
            try:
                sentence = self._news.popleft()
            except IndexError:  # not asked before, because another thread may be telling it too
                return
            try:
                self._on_event(sentence)
            except Exception:  # whoever listens must not get in the way of a stop
                logging.getLogger(__name__).exception("A listener to safety events failed.")

    def _need(self, hint: str, *states: State) -> None:
        if self._state is State.fault and State.fault not in states:
            raise SafetyStop(*self._cause)
        if self._state not in states:
            raise WrongState(f"The arm is {self._state}. {hint}")

    def _ask[**P, T](self, call: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        """Talk to the arm. If that fails, stop it."""
        try:
            return call(*args, **kwargs)
        except SafetyStop as stop:  # someone didn't want this
            raise self._fail(stop.code, str(stop)) from None
        except Exception as error:
            raise self._fail("hardware_fault", f"{_told(error)} {CHECK}") from error

    def _say(self, sentence: str) -> None:
        """Say it once, and only again after it hasn't been true for a second."""
        before = self._said.get(sentence, -math.inf)
        self._said[sentence] = self._ticks
        if self._ticks - before > 1 / TICK:
            self._news.append(sentence)


def _frozen(values: Array) -> Array:
    values.setflags(write=False)
    return values


def _told(error: BaseException) -> str:
    """An error as a sentence."""
    text = " ".join(str(error).split()) or type(error).__name__
    return text if text.endswith((".", "!", "?")) else f"{text}."
