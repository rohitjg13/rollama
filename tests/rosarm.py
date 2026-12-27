"""A stand-in for ROS: an arm behind ros2_control's trajectory controller, as its documentation
describes it. The rest is the bridge's own code, apart from the node.

https://control.ros.org/jazzy/doc/ros2_controllers/joint_trajectory_controller/doc/userdoc.html
"""

import itertools
import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from ropaca_ros import driving, messages
from ropaca_ros.driving import TRAJECTORIES, Driving, Heard
from ropaca_ros.server import Refused

from ropaca.robot import Robot
from ropaca.ros2 import RosArm
from ropaca.schemas import Profile
from ropaca.types import Array
from servos import Clock

CYCLE = 0.002  # seconds between two updates of the controller
LAG = 0.02  # seconds that the arm is behind it


@dataclass
class FakeRos:
    robot: Robot
    clock: Clock
    simulated: bool = False
    urdf: str = "<robot/>"
    silent: bool = False  # nobody says any more where the arm is
    strict: bool = True  # a command that comes too late is a mistake, and not just a busy computer
    others_there: list[str] = field(default_factory=list)
    active: bool = True
    gripper_type: str = TRAJECTORIES
    grips: list[tuple[float, float]] = field(default_factory=list)  # goals of a gripper's action

    def __post_init__(self) -> None:
        profile = self.robot.profile
        self.joints = [joint.name for joint in profile.joints]
        self.gripper = profile.gripper.joint
        self.position = np.append(self.robot.home, 0.0)
        self.target = self.position.copy()
        self.times, self.path = [self.clock()], self.robot.home[None]
        self.updated = self.heard_at = self.clock()
        self.told: list[Array] = []  # what the arm was told in every update

    def catch_up(self) -> None:
        while self.updated + CYCLE <= self.clock() + 1e-9:
            self.updated += CYCLE
            for i in range(len(self.joints)):  # it holds the last point after the end
                self.target[i] = np.interp(self.updated, self.times, self.path[:, i])
            self.position += (self.target - self.position) * (1 - math.exp(-CYCLE / LAG))
            self.told.append(self.target.copy())
            if not self.silent:
                self.heard_at = self.updated

    # --- What the bridge needs of ROS ---

    def look(self) -> dict[str, Any]:
        controllers = [
            {"name": name, "type": kind, "joints": joints, "active": self.active}
            for name, kind, joints in (
                ("arm", TRAJECTORIES, self.joints),
                ("hand", self.gripper_type, [self.gripper]),
            )
        ]
        names = [*self.joints, self.gripper]
        return {
            "urdf": self.urdf,
            "joints": names,
            "controllers": controllers,
            "simulated": self.simulated,
        }

    def read(self, file: str, start: int) -> dict[str, Any]:
        raise Refused("no_such_file", f"There is no {file}.")

    def heard(self, names: Sequence[str]) -> Any:
        self.catch_up()
        positions = dict(zip([*self.joints, self.gripper], self.position.tolist(), strict=True))
        return Heard(self.heard_at, self.clock() - self.heard_at, positions)

    def others(self, controllers: Sequence[str]) -> list[str]:
        return self.others_there

    def now(self) -> float:
        return self.clock()

    def sleep(self, seconds: float) -> None:
        self.clock.sleep(seconds)

    def prepare(self, controller: str, follows: bool) -> None:
        """There is nobody to wait for."""

    def follow(
        self, controller: str, joints: list[str], plan: list[tuple[float, list[float]]]
    ) -> None:
        self.catch_up()
        times, path = zip(*plan, strict=True)
        if controller == "hand":
            assert joints == [self.gripper]
            self.target[-1] = path[-1][0]
            return
        assert controller == "arm"
        assert all(a < b for a, b in itertools.pairwise(times))
        if times[-1] <= self.clock():
            assert not self.strict, "It came too late."
            return  # as ROS does, which only writes that down
        order = [joints.index(name) for name in self.joints]
        self.times, self.path = list(times), np.array(path)[:, order]

    def grip(self, controller: str, joint: str, position: float) -> None:
        self.catch_up()
        assert (controller, joint) == ("hand", self.gripper)
        self.grips.append((self.clock(), position))
        self.target[-1] = position


class Cable:
    """What the bridge's server does with a connection, without a server or a second thread."""

    def __init__(self, ros: FakeRos) -> None:
        self.talk, self.answers = Driving(ros), deque[bytes]()
        self.broken = False

    def sendall(self, data: bytes) -> None:
        if self.broken:
            raise BrokenPipeError
        message = messages.decode(data)
        if message["kind"] == "hello":
            hello = messages.encode("hello", protocol=messages.VERSION, version="jazzy", key="")
            self.answers.append(hello)
            return
        try:
            answer = self.talk.answer(message)
        except Refused as error:
            answer = "refused", {"code": error.code, "why": str(error)}
        if answer:
            kind, fields = answer
            self.answers.append(messages.encode(kind, number=message["number"], **fields))

    def readline(self, most: int) -> bytes:
        return b"" if self.broken else self.answers.popleft()

    def settimeout(self, seconds: float | None) -> None:
        """Every answer is there at once."""

    def close(self) -> None:
        self.talk.close()


@dataclass
class ArmInRos:
    robot: Robot
    ros: FakeRos
    cable: Cable
    backend: RosArm

    @classmethod
    def like(cls, robot: Robot, clock: Clock | None = None) -> "ArmInRos":
        data = robot.profile.model_dump()
        names = {"arm_controller": "arm", "gripper_controller": "hand"}
        data["controller"] = {"backend": "ros2", **names}
        for part in (*data["joints"], data["gripper"]):
            part["actuator"] = None
        fake = Robot(Profile.model_validate(data), robot.file)
        ros = FakeRos(fake, clock or Clock())
        cable = Cable(ros)
        backend = RosArm(fake, dial=lambda: (cable, "a key"), clock=ros.clock)
        return cls(fake, ros, cable, backend)


__all__ = ["ArmInRos", "Cable", "FakeRos", "driving"]
