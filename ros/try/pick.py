"""An arm that ropaca only knows from ROS picks up a cube.

    python pick.py ARM

ARM is a folder from `draw.py`, and `start.sh ARM` has to be running, with the same ROPACA_HOME.
This runs in ropaca's own Python, and plays two parts. `World` is the arm, the cube and the webcam.
All of them are simulated, and ROS's controllers move the motors. The rest is ropaca as someone
would use it with a real arm: it makes a profile from the URDF in ROS, and runs `pick-cube`, as it
is, with what the webcam sees.
"""

import contextlib
import dataclasses
import json
import socket
import sys
import threading
import time
from pathlib import Path

import mujoco
import numpy as np

from ropaca import bridge, library
from ropaca.draft import Draft, Known
from ropaca.protocol import SceneObject
from ropaca.robot import PREFIX, Robot
from ropaca.ros2 import Link, RosArm
from ropaca.runtime.run import Options, perform
from ropaca.sim import Simulation
from ropaca.types import TICK, JointTargets, View, now

SIZE = 0.025
THINGS = [
    SceneObject(
        name=f"{colour} cube",
        shape="cube",
        colour=colour,
        size=(SIZE, SIZE, SIZE),
        position=(x, y, SIZE / 2),
        turn=turn,
    )
    for colour, x, y, turn in (("red", 0.24, 0.05, 0.4), ("blue", 0.21, -0.07, 0))
]
LIFTED = 0.05
ROS, SIMULATION = ("127.0.0.1", 47801), ("127.0.0.1", 47802)  # as in motors.py


class World:
    def __init__(self, robot: Robot) -> None:
        self.robot = robot
        self.over = threading.Event()
        self._moving, self._seen = (Simulation(robot, THINGS, seed=1) for _ in range(2))
        self._lock = threading.Lock()

    def go_on(self) -> None:
        """At the pace of a real arm, on a thread of its own."""
        line = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        line.bind(SIMULATION)
        line.setblocking(False)
        gripper = self.robot.gripper.removeprefix(PREFIX)
        names = [joint.name for joint in self.robot.profile.joints]
        self._moving.connect()
        self._moving.enable()
        wanted, due = JointTargets(self.robot.home, 0), now()
        while not self.over.is_set():
            with contextlib.suppress(BlockingIOError):
                while True:
                    told = json.loads(line.recv(65536))
                    joints = np.array([told[name] for name in names])
                    wanted = JointTargets(joints, self.robot.opening(told[gripper]))
            with self._lock:
                self._moving.write(wanted)
                state = self._moving.read()
            there = dict(zip(names, state.joints.tolist(), strict=True))
            there[gripper] = float(self.robot.finger(state.gripper))
            line.sendto(json.dumps(there).encode(), ROS)
            due += TICK
            time.sleep(max(0.0, due - now()))
        line.close()

    def take(self) -> View:
        """The webcam. It has a copy of the world, so that the arm doesn't wait for a picture."""
        with self._lock:
            self._seen.data.qpos[:], taken = self._moving.data.qpos, now()
        mujoco.mj_forward(self._seen.model, self._seen.data)
        return dataclasses.replace(self._seen.cameras["front"].take(), time=taken)

    def height(self) -> float:
        """Of the red cube above where it was."""
        with self._lock:
            return self._moving.truth()["red cube"].position[2] - SIZE / 2


def set_up() -> Robot:
    """What `ropaca setup` does, if its owner agrees to everything."""
    with contextlib.closing(Link()) as link:
        there = link.ask(bridge.Robot, lambda number: bridge.Look(number=number), 30)
        arm, hand = (
            next(each for each in there.controllers if each.name == name)
            for name in ("arm", "hand")
        )
        joints, gripper = arm.joints, hand.joints[0]
        link.ask(
            bridge.Done,
            lambda number: bridge.Use(
                number=number,
                joints=joints,
                controller=arm.name,
                gripper=gripper,
                gripper_controller=hand.name,
            ),
            30,
        )
        here = link.ask(bridge.Here, lambda number: bridge.Where(number=number), 30)
    home = dict(zip(joints, here.joints, strict=True))
    draft = Draft(there.urdf, joints, gripper, home, lambda file: Path(file).read_bytes())
    fingers = draft.suggest_fingers()
    tip = draft.suggest_tip(draft.hand, fingers)
    known = Known("stranger", "A stranger", arm.name, hand.name, tip, fingers, 0, 50, 60, 240)
    return draft.write(library.own_arms() / "stranger", known)


def main() -> None:
    world = World(Robot.load(Path(sys.argv[1]) / "profile.yaml"))
    thread = threading.Thread(target=world.go_on)
    thread.start()
    try:
        robot = set_up()
        folder, skill = library.skill("pick-cube")
        params = {key: each.default for key, each in skill.params.items() if each.default}
        run = perform(
            "stranger",
            robot,
            folder,
            skill,
            params | {"object": "red cube"},
            Options(simulated=True),
            RosArm(robot),
            {"front": world},
            say=print,
            stop=threading.Event(),
        )
        print(run.result)
        assert world.height() > LIFTED, f"It is only {1000 * world.height():.0f} mm up."
        print(f"The cube is {1000 * world.height():.0f} mm above the table.")
    finally:
        world.over.set()
        thread.join()


main()
