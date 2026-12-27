"""Draws a homemade arm like those that people measure with `ropaca setup`, and writes its URDF and
its home pose for ROS. This runs in ropaca's own Python: `python draw.py FOLDER`."""

import json
import sys
from pathlib import Path

from ropaca import urdf
from ropaca.template import Measured, Sizes, draw

ENDS = {
    "base": (-85, 88),
    "shoulder": (-60, 82),
    "elbow": (-40, 100),
    "wrist": (-30, 110),
    "hand": (-88, 87),
}
SERVOS = [{"type": "pwm_servo", "channel": channel} for channel in range(6)]
SIZES = Sizes(shoulder=95, upper=140, lower=130, hand=130, thick=44, opening=50)

folder = Path(sys.argv[1])
robot = draw(folder, Measured(folder.name, "A homemade arm", SIZES, SERVOS, ENDS, (0, 90)))
urdf.write(robot, folder)
(folder / "home.json").write_text(json.dumps(dict(zip(ENDS, robot.home.tolist(), strict=True))))
