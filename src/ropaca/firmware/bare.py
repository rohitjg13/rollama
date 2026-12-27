"""An arm that nobody has measured yet. Its servos can be moved, slowly, one at a time.

The rest of ropaca wants to know an arm's shape, and that isn't known here. So this one is a
stand-in: every servo is a joint that reads in its own degrees, with 0 in the middle of its travel,
and its parts are beads on a string. The safety layer still limits the speed and how far each servo
goes, and it still stops. But it can't know what the real arm would hit. Someone has to watch that.
"""

import math
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np

from ropaca.firmware import Pulses
from ropaca.robot import Robot
from ropaca.schemas.profile import Profile, PwmServo
from ropaca.types import Array, JointTargets

# From one end of the pulses to the other is about half a turn on most servos, and three quarters on
# some. Only the measuring later shows which.
TRAVEL_DEG = 180.0
SPEED_DPS, ACCEL_DPS2 = 60.0, 240.0

# All joints turn about the string, so the beads never get closer to each other or to the table.
_BEAD = '<geom size="0.001"/>'


def stand_in(
    names: Sequence[str],
    actuators: Sequence[Mapping[str, object]],
    ends: Sequence[tuple[float, float]] = (),
    start: Sequence[float] = (),
) -> tuple[Robot, Pulses]:
    """The last of each is the gripper's. Raises a ValueError if the profile can't be like this.

    `ends` and `start` are pulses: how far each servo may go, if that is known already, and where
    the arm is when it is switched on. Without them, that is all of its travel and the middle.
    """
    *joints, _ = names
    whole = [PwmServo.model_validate(actuator).pulse_us for actuator in actuators]
    middles = [(low + high) / 2 for low, high in whole]
    scales = [(high - low) / TRAVEL_DEG for low, high in whole]  # for each degree
    ends = [(min(pair), max(pair)) for pair in ends] or whole
    degrees = [
        [(pulse - middle) / scale for pulse in (*pair, min(max(at, pair[0]), pair[1]))]
        for pair, at, middle, scale in zip(ends, start or middles, middles, scales, strict=True)
    ]
    profile = Profile.model_validate(
        {
            "schema_version": 1,
            "model": "bare",
            "profile_version": "1.0.0",
            "display_name": "arm",
            "author": "ropaca",
            "license": "CC0-1.0",
            "controller": {"backend": "firmware", "board": "esp32"},
            "geometry": {"file": "bare.xml", "tool_link": "tip"},
            "joints": [
                {
                    "name": name,
                    "actuator": {**actuator, "travel_deg": TRAVEL_DEG},
                    "limits_deg": [low, high],
                    "home_deg": home,
                    "max_speed_dps": SPEED_DPS,
                    "max_accel_dps2": ACCEL_DPS2,
                }
                for name, actuator, (low, high, home) in zip(
                    joints, actuators, degrees, strict=False
                )
            ],
            "gripper": {
                "type": "parallel",
                "joint": "gripper",
                "actuator": {**actuators[-1], "travel_deg": TRAVEL_DEG},
                "closed_deg": 0,
                "open_deg": TRAVEL_DEG,
                "closed_mm": 0,
                "open_mm": 1,
                "max_opening_mm": 2,
                "seconds_to_close": TRAVEL_DEG / SPEED_DPS,
            },
            "limits": {
                "payload_g": 0,
                "payload_source": "estimated",
                "max_tool_speed_mps": 0.1,
                "workspace_mm": {"min": [-1, -1, 0], "max": [1, 1, 1000]},
            },
            "stop_mode": "hold",
        }
    )
    inside = f'<joint name="gripper" type="slide" axis="0 1 0" range="0 0.001"/>{_BEAD}'
    inside = f'<body name="tip" pos="0 0 0.03">{inside}</body>'
    for name in reversed(joints):
        joint = f'<joint name="{name}" axis="0 0 1"/>'
        inside = f'<body name="{name}" pos="0 0 0.03">{joint}{_BEAD}{inside}</body>'
    model = f"<mujoco><worldbody><body>{_BEAD}{inside}</body></worldbody></mujoco>"
    with tempfile.TemporaryDirectory() as folder:  # it is only read once
        (Path(folder) / "bare.xml").write_text(model, encoding="utf-8")
        robot = Robot(profile, Path(folder) / "profile.yaml")
    per_radian = [math.degrees(scale) for scale in scales[:-1]]
    return robot, Pulses(middles[:-1], per_radian, closed=ends[-1][0], open=ends[-1][1])


def pulses(robot: Robot, fits: Pulses, sent: JointTargets) -> Array:
    """What each servo is being told, in microseconds. The last one is the gripper's."""
    joints = np.array(fits.zeros) + np.array(fits.per_radian) * sent.joints
    return np.append(joints, fits.closed + (fits.open - fits.closed) * sent.gripper)
