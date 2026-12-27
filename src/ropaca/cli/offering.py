"""`ropaca ros`: lets programs in ROS 2 see an arm, and move it if its owner allows that.

Every movement from ROS goes through the safety layer, like all others. Before anything moves, all
of it is rehearsed with the same code that would hold the arm back on the way.
"""

import contextlib
import itertools
import math
import queue
import threading
import time
from collections.abc import Callable, Iterator, Sequence

import numpy as np
import typer

from ropaca import APP_NAME, bridge, folders, own, protocol, urdf
from ropaca.bridge import Accepted, Cancel, Done, Ended, Follow, Offer, Point, State
from ropaca.cli import keys, real
from ropaca.protocol import Message, ProtocolError
from ropaca.robot import PREFIX, Robot
from ropaca.ros2 import LOOKING, Link
from ropaca.runtime.controller import Controller, Flag
from ropaca.runtime.run import HOLDS_ITSELF, STANDS_BY_ITSELF, connected, switch_on
from ropaca.safety import Obstacles, SafetyLayer, SafetyStop
from ropaca.safety.steps import Steps
from ropaca.sim import Simulation
from ropaca.types import TICK, Array, Backend, JointTargets, RobotState, now

# Radians between the arm and the first point of a movement. Whoever planned it read the arm's
# position a moment ago, and an arm hangs a little below where it was told to be.
START = 0.1

ONLY_WATCH = f"ROS can only watch it. `{APP_NAME} ros --allow-moves` lets it move the arm as well."
MOVES = (
    f"Programs in ROS can move it now: /{APP_NAME}_arm/follow_joint_trajectory\n"
    "ROS has no login, so that is everything in the same ROS network. "
    f"{APP_NAME} checks each movement before it begins, and refuses those that aren't safe."
)
NOBODY_MEASURED = (
    "The arm was told to go there. Nobody knows whether it did, because its servos don't say where "
    "they are."
)


class Trajectory:
    """What ROS asks for: a smooth curve through all points, from where the arm is now.

    If its first point is a little off, the difference fades out on the way.
    """

    def __init__(self, points: Sequence[Point], here: Array) -> None:
        times, joints = [point.time for point in points], [point.joints for point in points]
        speeds = [point.speeds for point in points if point.speeds]
        if times[0] > 0:
            times, joints = [0.0, *times], [tuple(here), *joints]
            speeds = speeds and [(0.0,) * len(here), *speeds]
        self._times, self._joints = np.array(times), np.array(joints)
        if speeds:
            self._speeds = np.array(speeds)
        else:
            self._speeds = np.zeros_like(self._joints)
            if len(times) > 2:
                self._speeds[1:-1] = np.gradient(self._joints, self._times, axis=0)[1:-1]
        self.duration = float(self._times[-1])
        self.off: Array = here - self._joints[0]

    def at(self, time: float) -> Array:
        time = min(max(time, 0.0), self.duration)
        if not self.duration:
            last: Array = self._joints[-1] + self.off
            return last
        i = min(int(np.searchsorted(self._times, time, side="right")), len(self._times) - 1) - 1
        length = self._times[i + 1] - self._times[i]
        x = (time - self._times[i]) / length
        (a, b), (u, v) = self._joints[i : i + 2], length * self._speeds[i : i + 2]
        curve: Array = a + x * (u + x * (3 * (b - a) - 2 * u - v + x * (2 * (a - b) + u + v)))
        return curve + (1 - time / self.duration) * self.off


class _Ros:
    """The connection to the bridge while the arm is on offer. Threads of its own listen and send
    where the arm is, so that nothing in ROS can hold up the arm."""

    def __init__(self, link: Link, robot: Robot) -> None:
        self._link, self._robot = link, robot
        self._speaking = threading.Lock()
        self.orders: queue.SimpleQueue[Follow] = queue.SimpleQueue()
        self.gone = threading.Event()
        self.latest: RobotState | None = None
        self.number = 0  # of the order that the arm carries out
        self._cancelled: set[int] = set()

    @property
    def cancelled(self) -> bool:
        return self.number in self._cancelled

    @contextlib.contextmanager
    def connected(self) -> Iterator[None]:
        self._link.settimeout(None)
        threads = [
            threading.Thread(target=each, daemon=True) for each in (self._listen, self._report)
        ]
        for thread in threads:
            thread.start()
        try:
            yield
        finally:
            self.gone.set()
            self._link.close()
            for thread in threads:
                thread.join(1)

    def tell(self, message: Message) -> None:
        with self._speaking, contextlib.suppress(OSError):  # `_listen` notices that as well
            self._link.tell(message)

    def _listen(self) -> None:
        with contextlib.suppress(OSError, ProtocolError):
            while message := self._link.listen():
                if isinstance(message, Follow):
                    self.orders.put(message)
                elif isinstance(message, Cancel):
                    self._cancelled.add(message.number)
        self.gone.set()

    def _report(self) -> None:
        told = None
        while not self.gone.wait(TICK):
            if (state := self.latest) is not None and state is not told:
                joints = tuple(float(each) for each in state.joints)
                self.tell(State(joints=joints, gripper=self._robot.finger(state.gripper)))
                told = state


class _Until(Flag):
    """When the arm has to stop what it is doing."""

    def __init__(self, stop: Flag, ros: _Ros) -> None:
        self._stop, self._ros = stop, ros

    def is_set(self) -> bool:
        return self._stop.is_set() or self._ros.gone.is_set() or self._ros.cancelled


def offer(
    robot: Robot,
    config: own.Config | None,
    stop: threading.Event,
    show: Callable[[Simulation], contextlib.AbstractContextManager[object]],
    *,
    moves: bool,
    speed: float,
) -> None:
    """`config` is None for a simulated arm. Raises OSError or ValueError, with a sentence."""
    if real.is_in_ros(robot):
        raise ValueError("This arm runs in ROS already, so everything there can use it.")
    backend: Backend
    watching: contextlib.AbstractContextManager[object] = contextlib.nullcontext()
    if config:
        mine = real.mine(robot, config)
        robot, backend = mine.robot, mine.backend
        if robot.profile.controller.guesses and not moves:
            raise ValueError(
                "The servos of this arm don't say where they are, so there is nothing to watch. "
                f"`{APP_NAME} ros --allow-moves` lets ROS move it."
            )
    else:
        backend = simulation = Simulation(robot, ())
        watching = show(simulation)

    link = Link()
    try:
        description = urdf.write(robot, folders.data() / "ros" / robot.profile.model, speed)
        if config and moves:
            holds = real.still_holds(robot, config.port)
            typer.echo(f"\n{robot.profile.display_name} on {config.port}. This one is real.")
            typer.echo(f"Speed: at most {speed:.0%} of what the arm may do.")
            typer.echo(f"{MOVES}\n{real.stay(robot, holds=holds)}")
            real.ask_to_begin()
        with (
            keys.pressed(lambda key: stop.set() if key == " " else None),
            watching,
            connected(backend, robot, speed, typer.echo) as safety,
            real.reachable(f"{APP_NAME} ros", safety, stop)
            if config and moves
            else contextlib.nullcontext(),
        ):
            if moves:
                switch_on(safety, stop, typer.echo)
            if config and moves:
                held = STANDS_BY_ITSELF if safety.read().estimated else HOLDS_ITSELF
                typer.echo(held)
            link.ask(
                Done,
                lambda number: Offer(
                    number=number,
                    name=robot.profile.display_name,
                    urdf=description,
                    joints=tuple(joint.name for joint in robot.profile.joints),
                    gripper=robot.gripper.removeprefix(PREFIX),
                    estimated=robot.profile.controller.guesses and bool(config),
                    simulated=not config,
                    moves=moves,
                    skills=(),
                ),
                LOOKING,
            )
            ros = _Ros(link, robot)
            typer.echo(
                f"\n{robot.profile.display_name} is in ROS 2 {link.ros.capitalize()} now. "
                f"{MOVES if moves else ONLY_WATCH}\nCtrl+C ends this."
            )
            with ros.connected():
                if moves:
                    _obey(safety, robot, ros, speed, stop, live=bool(config))
                    safety.stop()
                else:
                    _watch(safety, ros, stop)
                lost = ros.gone.is_set() and not stop.is_set()
    finally:
        link.close()
    if lost:
        raise OSError("The bridge to ROS has ended, so the arm has stopped.")


def _watch(safety: SafetyLayer, ros: _Ros, stop: Flag) -> None:
    while not (stop.is_set() or ros.gone.wait(TICK)):
        ros.latest = safety.read()


def _obey(
    safety: SafetyLayer, robot: Robot, ros: _Ros, speed: float, stop: Flag, *, live: bool
) -> None:
    """Hold still, and carry out one order after the other."""
    steps, due = Steps(Obstacles(robot), speed), now()

    def tick(state: RobotState, sent: JointTargets) -> None:
        nonlocal due
        ros.latest = state
        if not live:  # a simulation is as fast as the computer allows, and ROS isn't
            due = max(due + TICK, now())
            time.sleep(max(0.0, due - now()))

    until = _Until(stop, ros)
    while not (stop.is_set() or ros.gone.is_set()):
        order: Follow | None = None
        # After a stop, a new one, because the old one is over for good.
        with Controller(safety, live=live, limit=math.inf, stop=until, on_tick=tick) as controller:
            try:
                while True:
                    controller.steer(lambda sent: sent, ros.orders.empty)
                    order = ros.orders.get()
                    ros.number = order.number
                    _follow(order, controller, steps, ros)
                    order = None
            except (protocol.Refused, SafetyStop) as error:
                why = "ROS has cancelled it." if ros.cancelled else str(error)
                if order:
                    ros.tell(Ended(number=order.number, success=False, code=error.code, why=why))
                if isinstance(error, SafetyStop):
                    raise
            ros.number = 0


def _follow(order: Follow, controller: Controller, steps: Steps, ros: _Ros) -> None:
    asked, count = len(order.points[0].joints), len(controller.sent.joints)
    if asked != count:
        why: str | None = f"It is for {asked} joints, and this arm has {count}."
    else:
        trajectory = Trajectory(order.points, controller.sent.joints)
        why = _why_not(trajectory, steps, controller.sent)
    if why:
        typer.echo(f"Refused a movement from ROS. {why}")
        ros.tell(bridge.Refused(number=order.number, code="collision_risk", why=why))
        return
    ros.tell(Accepted(number=order.number))
    controller.follow(trajectory)
    why = NOBODY_MEASURED if controller.state.estimated else ""
    ros.tell(Ended(number=order.number, success=True, code="", why=why))


def _why_not(trajectory: Trajectory, steps: Steps, sent: JointTargets) -> str | None:
    """Rehearse all of it, and that the arm can stand still in the end."""
    if (off := np.abs(trajectory.off).max()) > START:
        return f"It begins {math.degrees(off):.0f} degrees away from where the arm is."
    steps.start(sent.joints, sent.gripper)
    for tick in itertools.count(1):
        if why := steps.take(trajectory.at(tick * TICK), sent.gripper):
            return f"{min(tick * TICK, trajectory.duration):.1f} seconds after it begins: {why}"
        if tick * TICK > trajectory.duration + 2 * TICK:
            return None
    return None
