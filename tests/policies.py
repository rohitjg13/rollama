"""Learned skills for tests, and a policy for them that needs no PyTorch."""

import shutil
import sys
from pathlib import Path

import pytest

from ropaca import learned
from ropaca.robot import Robot

MANIFEST = """\
schema_version: 1
name: pick-red-cube
version: 0.1.0
description: "Pick up a red cube"
license: Apache-2.0
kind: learned
sdk: ">=0.1,<0.2"
requires:
  min_joints: 5
  cameras: [{{role: front}}]
simulation: {{supported: true, scene: scene.py}}
success: {{check: object_lifted, object: red cube, timeout_s: 30}}
action: {{space: joint, mode: absolute, rate_hz: 10, seconds: 3}}
model:
  runtime: lerobot
  policy: act
  weights: ./weights
  joint_units: degrees
  inputs:
    images: {{front: observation.images.front}}
    state: [{names}]
  outputs:
    action: [{names}]
trained_on: {{arms: [{arm}], episodes: 1, simulated: true}}
"""


def learned_skill(folder: Path, robot: Robot) -> Path:
    """The path of a skill for this arm. Its folder for the weights is empty."""
    folder.mkdir()
    names = ", ".join([*(joint.name for joint in robot.profile.joints), "gripper"])
    (folder / "skill.yaml").write_text(MANIFEST.format(names=names, arm=robot.profile.model))
    shutil.copy(Path(__file__).parent / "red_cube.py", folder / "scene.py")
    (folder / "weights").mkdir()
    return folder


# What differs if the policy knows no joints, but only the hand. Four kinds of arm made its
# examples, and someone has tried it on a fifth.
HAND = "x, y, z, turn_cos, turn_sin, gripper"
BY_HAND = (
    ("space: joint,", "space: ee, frame: base, rotation: quarter_turn,"),
    ("  joint_units: degrees\n", ""),
    ("simulated: true}", "simulated: true, area: {x_mm: [60, 440], y_mm: [-320, 320]}}"),
    ("arms: [so101], episodes: 1", "arms: [so101, rx200, wx250s, panda], episodes: 600"),
)
TESTED = "tested_on: {gen3lite: {trials: 100, successes: 62}}\n"


def hand_skill(folder: Path, robot: Robot) -> Path:
    """The same skill, but one whose policy only knows the hand."""
    file = learned_skill(folder, robot) / "skill.yaml"
    text = file.read_text() + TESTED
    names = ", ".join([*(joint.name for joint in robot.profile.joints), "gripper"])
    for old, new in ((names, HAND), *BY_HAND):
        assert old in text
        text = text.replace(old, new)
    file.write_text(text)
    return folder


# What `policy.load` is in a worker with a fake policy. The body says what it does with `state`, a
# list of numbers, and `images`.
FAKE = """\
#!{python}
import math, sys, time
import numpy as np
from ropaca import protocol
from ropaca.worker import __main__ as worker, policy

calls = [0]

def fake(state, images):
    calls[0] += 1
    state = list(state)
    {body}

def load(job):
    {loading}
    return fake, protocol.PolicyReady(device="cpu", seconds=({thinks},), actions=10)

policy.load = load
sys.argv = sys.argv[2:]
worker.main()
"""


def pretend(
    monkeypatch: pytest.MonkeyPatch,
    folder: Path,
    body: str,
    loading: str = "pass",
    thinks: float = 0.01,
) -> None:
    """From now on, learned skills run this policy. It says that it `thinks` for so many seconds."""
    if sys.platform == "win32":
        pytest.skip("on Windows, a script can't play a Python")
    program = folder / "fake-python"
    lines = "\n    ".join(body.splitlines())
    program.write_text(
        FAKE.format(python=sys.executable, body=lines, loading=loading, thinks=thinks)
    )
    program.chmod(0o755)
    monkeypatch.setattr(learned, "python", lambda: str(program))
