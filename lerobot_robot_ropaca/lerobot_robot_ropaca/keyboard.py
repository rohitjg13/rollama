"""The keyboard instead of a leader arm, as `--teleop.type=ropaca_keys`. The keys are those of
`ropaca control`, and they only work while the terminal is in front.
"""

import contextlib
import os
import signal
from dataclasses import dataclass
from typing import Any

import numpy as np
from lerobot.teleoperators import Teleoperator, TeleoperatorConfig
from lerobot.utils import keyboard_input
from lerobot.utils.decorators import check_if_already_connected, check_if_not_connected

from lerobot_robot_ropaca import Ropaca
from ropaca.cli import keys
from ropaca.cli.steering import DOWN, LEFT, RIGHT, SPEED, UP, Steering, way_home
from ropaca.runtime.controller import Path
from ropaca.types import TICK, JointTargets

HELP = """
{joints}
  Tab          the next joint
  Left, Right  turn it
  Up, Down     open and close the gripper
  h            go home. Every example should begin there, because every run does
  Enter        this example is done. Then put everything back, and press Enter again for the next
  Backspace    throw away this example, or the last one if the next hasn't begun, and do it again
  q            end, and keep this example
  Space        stop at once, and lose this example
"""

# What LeRobot calls its own keys for the same.
TELLS = {"\n": "right", "\r": "right", "\x7f": "left", "\b": "left", "q": "esc", "\x1b": "esc"}

# Seconds that a joint may be told to go on while the safety layer holds it back. Without an end,
# someone would have to press the other key for as long before it turns back.
PUSHING = 0.2


@TeleoperatorConfig.register_subclass("ropaca_keys")
@dataclass(kw_only=True)
class RopacaKeysConfig(TeleoperatorConfig):  # type: ignore[misc]
    pass


class RopacaKeys(Teleoperator):  # type: ignore[misc]
    config_class = RopacaKeysConfig
    name = "ropaca_keys"
    is_calibrated = True
    feedback_features: dict[str, Any] = {}  # noqa: RUF012 - LeRobot has it like this

    def __init__(self, config: RopacaKeysConfig) -> None:
        super().__init__(config)
        if Ropaca.last is None:
            raise ValueError("These keys only move an arm of ropaca's: --robot.type=ropaca")
        self._arm = Ropaca.last
        self._joints = [each.name.replace("_", " ") for each in self._arm.arm.profile.joints]
        self._ticks, self._due, self._home = 0, 0.0, 0
        self._way: Path | None = None
        # In ticks and not in seconds, because LeRobot asks for several at once.
        self._steering = Steering(self._arm.arm, clock=lambda: self._ticks * TICK)
        self._tell: Any = lambda name: None
        self._open: contextlib.ExitStack | None = None
        self._listens = False

    @property
    def is_connected(self) -> bool:
        return self._open is not None

    @property
    def action_features(self) -> dict[str, Any]:
        return self._arm.action_features

    @check_if_already_connected  # type: ignore[untyped-decorator]
    def connect(self, calibrate: bool = True) -> None:
        # LeRobot would listen to the same keyboard, and take the arrow keys for its own.
        theirs = keyboard_input.create_key_listener
        keyboard_input.create_key_listener = self._listen_instead
        self._open = contextlib.ExitStack()
        self._open.callback(setattr, keyboard_input, "create_key_listener", theirs)

    def _listen_instead(self, tell: Any, *, controls_help: str = "") -> None:
        self._tell = tell

    @check_if_not_connected  # type: ignore[untyped-decorator]
    def disconnect(self) -> None:
        stack, self._open = self._open, None
        assert stack  # noqa: S101
        stack.close()

    @check_if_not_connected  # type: ignore[untyped-decorator]
    def get_action(self) -> dict[str, float]:
        if not self._listens:  # not before, because someone had to type "go"
            assert self._open  # noqa: S101
            joints = (f"  {i}            the {name}" for i, name in enumerate(self._joints, 1))
            print(HELP.format(joints="\n".join(joints)))
            self._open.enter_context(keys.pressed(self._press))
            self._listens = True
        aim, sent = self._arm.targets()
        self._due += self._arm.ticks
        ticks = max(1, round(self._due))
        self._due -= ticks
        goal = aim
        for _ in range(ticks):
            goal = self._next(goal)
        most = self._arm.arm.max_speed * SPEED * (PUSHING + self._arm.ticks * TICK)
        before, after = abs(aim.joints - sent.joints), abs(goal.joints - sent.joints)
        pushes = (after > most) & (after > before)
        goal = JointTargets(np.where(pushes, aim.joints, goal.joints), goal.gripper)
        return dict(self._arm.as_action(goal))

    def _next(self, last: JointTargets) -> JointTargets:
        """One tick further."""
        self._ticks += 1
        steering = self._steering
        if steering.home and steering.resting:
            self._way, self._home = way_home(last, self._arm.arm, self._arm.obstacle, print), 0
            steering.begin()
        way = self._way
        if way is None:
            return steering.step(last)
        self._home += 1
        if self._home * TICK >= way.duration:
            self._way = None
        return JointTargets(way.at(min(self._home * TICK, way.duration)), last.gripper)

    def _press(self, key: str) -> None:
        if key == " ":
            os.kill(os.getpid(), signal.SIGINT)  # what Ctrl+C does
        elif told := TELLS.get(key):
            self._tell(told)
        else:
            if key in (UP, DOWN, LEFT, RIGHT):
                self._way = None
            before = self._steering.joint
            self._steering.press(key)
            if self._steering.joint != before:
                print(f"Now the {self._joints[self._steering.joint]}.")

    def calibrate(self) -> None:
        """A keyboard needs none."""

    def configure(self) -> None:
        """Nothing to do."""

    def send_feedback(self, feedback: dict[str, Any]) -> None:
        """A keyboard has none."""
