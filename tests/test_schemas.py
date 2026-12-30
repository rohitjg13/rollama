"""The two file formats, and above all what they say when something is wrong."""

import math
import sys
from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from ropaca.schemas import (
    CodedSkill,
    FileError,
    LearnedSkill,
    Problem,
    load_profile,
    load_skill,
)

PROFILE = """\
schema_version: 1
model: my-arm
profile_version: 1.0.0
display_name: "My printed arm"
author: priya
license: CC0-1.0
controller:
  backend: firmware
  board: esp32
geometry:
  file: my_arm.urdf
  tool_link: gripper_tip
  tool_offset: {xyz_mm: [0, 0, 10], rpy_deg: [0, 90, 0]}
joints:
  - name: base
    actuator: {type: pwm_servo, pin: 13, pulse_us: [500, 2500], travel_deg: 180}
    limits_deg: [-90, 90]
    home_deg: 0
    max_speed_dps: 60
  - name: shoulder
    actuator: {type: pwm_servo, pin: 14}
    limits_deg: [-45, 90]
    max_speed_dps: 60
gripper:
  type: parallel
  joint: finger
  actuator: {type: pwm_servo, pin: 27}
  open_deg: 60
  closed_deg: 5
  max_opening_mm: 55
cameras:
  - {role: front, mount: fixed, min_width: 640, min_height: 480}
limits:
  payload_g: 100
  payload_source: estimated
  max_tool_speed_mps: 0.25
  workspace_mm: {min: [50, -250, 0], max: [280, 250, 300]}
stop_mode: hold
power: "5 V, 4 A or more, separate from the board's USB supply"
"""

SKILL_FILE = """\
schema_version: 1
name: pick-cube
version: 0.1.0
description: "Pick up a coloured cube"
license: Apache-2.0
kind: coded
sdk: ">=0.1,<0.2"
tags: [pick, beginner]
requires:
  min_joints: 5
  gripper: {type: two_finger, min_opening_mm: 35}
  payload_g: 30
  region:
    shape: table_arc
    radius_mm: [170, 300]
    height_mm: [0, 80]
    approach: down
    tilt_tolerance_deg: 15
  cameras:
    - {role: front, min_width: 640, min_height: 480}
  feedback: none
  compute: {ram_gb: 2, gpu: none}
params:
  object: {type: string, required: true, help: "What to pick up"}
  speed: {type: number, default: 0.5, min: 0.1, max: 1.0, help: "How fast to move"}
setup:
  text: "Put one cube on the table, 17 to 30 cm in front of the arm."
  image: setup.jpg
simulation:
  supported: true
  scene: scene.py
success:
  check: object_lifted
  object: "{object}"
  timeout_s: 30
"""

PARAMS = """\
params:
  object: {type: string, required: true, help: "What to pick up"}
  speed: {type: number, default: 0.5, min: 0.1, max: 1.0, help: "How fast to move"}
"""

LEARNED = (
    SKILL_FILE.replace("kind: coded", "kind: learned")
    .replace(PARAMS, "")
    .replace("{object}", "red cube")
    + f"""\
action: {{space: joint, mode: absolute, rate_hz: 30, seconds: 15}}
model:
  runtime: lerobot
  policy: act
  weights: "someone/pick-cube@{"0123456789" * 4}"
  joint_units: degrees
  inputs:
    images: {{front: observation.images.front}}
    state: [shoulder_pan, shoulder_lift, gripper]
  outputs:
    action: [shoulder_pan, shoulder_lift, gripper]
trained_on:
  arms: [so101]
  episodes: 50
  simulated: true
  reference_images: {{front: reference_front.jpg}}
finetune: {{supported: true, suggested_demos: 50}}
"""
)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path


def problems(folder: Path, text: str) -> str:
    """Everything the user would see. The file must be refused."""
    file = folder / "file.yaml"
    file.write_text(text)
    with pytest.raises(FileError) as caught:
        load_skill(file) if "requires:" in text else load_profile(file)
    return str(caught.value).replace(str(folder) + "/", "")


def test_a_profile_is_read_in_our_units(folder: Path) -> None:
    (folder / "p.yaml").write_text(PROFILE)
    profile = load_profile(folder / "p.yaml")
    base = profile.joints[0]
    assert base.limits == pytest.approx((-math.pi / 2, math.pi / 2))
    assert base.max_speed == pytest.approx(math.pi / 3)
    assert base.max_accel == pytest.approx(math.pi / 3 / 0.25)
    assert profile.gripper.max_opening == pytest.approx(0.055)
    assert profile.limits.payload == pytest.approx(0.1)
    low, high = profile.limits.workspace
    assert low == pytest.approx((0.05, -0.25, 0))
    assert high == pytest.approx((0.28, 0.25, 0.3))
    assert profile.geometry.tool_offset.xyz == pytest.approx((0, 0, 0.01))
    assert profile.geometry.tool_offset.rpy == pytest.approx((0, math.pi / 2, 0))
    assert profile.major_version == 1


def test_both_kinds_of_skill_are_read(folder: Path) -> None:
    (folder / "coded.yaml").write_text(SKILL_FILE)
    (folder / "learned.yaml").write_text(LEARNED)
    coded, learned = load_skill(folder / "coded.yaml"), load_skill(folder / "learned.yaml")
    assert isinstance(coded, CodedSkill)
    assert isinstance(learned, LearnedSkill)
    assert coded.requires.region is not None
    assert coded.requires.region.radius == pytest.approx((0.17, 0.3))


@pytest.mark.parametrize(
    ("before", "after", "line", "expected"),
    [
        # A misspelt field, a missing one, and a repeated one.
        ("home_deg: 0", "hme_deg: 0", 18, "Did you mean `home_deg`?"),
        ("    max_speed_dps: 60\n  - name: shoulder", "  - name: shoulder", 15, "is missing"),
        ("author: priya", "author: priya\nauthor: sam", 6, "`author` appears twice"),
        # Wrong kinds of value.
        ("pin: 13", 'pin: "13"', 16, 'a whole number, but it is the text "13"'),
        ("type: pwm_servo, pin: 13", "type: servo, pin: 13", 16, "Use `pwm_servo`, `bus_servo`"),
        ("max_speed_dps: 60", "max_speed_dps: -5", 19, "greater than 0, but it is -5"),
        ("max_speed_dps: 60", "max_speed_dps: .nan", 19, "finite number"),
        ("profile_version: 1.0.0", "profile_version: 1.0", 3, "but it is 1.0"),
        ("model: my-arm", "model: My Arm", 2, "Lower-case letters"),
        # Values that make no sense together.
        ("limits_deg: [-90, 90]", "limits_deg: [90, -90]", 17, "Write [-90, 90]."),
        ("limits_deg: [-90, 90]", "limits_deg: [-120, 120]", 17, "the servo only turns 180"),
        ("home_deg: 0", "home_deg: 120", 18, "outside this joint's limits"),
        ("pin: 14", "pin: 13", 21, "shoulder and base both use pin 13"),
        ("pin: 13", "pin: 13, channel: 2", 16, "either a pin or a channel"),
        ("name: shoulder", "name: base", 14, "2 joints are called `base`"),
        ("backend: firmware", "backend: serial_bus", 15, "base needs a `bus_servo` actuator"),
        ("  closed_deg: 5\n", "", 28, "Add `closed_deg`"),
        ("max: [280, 250, 300]", "max: [280, -300, 300]", 37, "In y, `min` (-250) isn't below"),
        # Files that aren't where they should be.
        ("file: my_arm.urdf", "file: ../../etc/passwd", 11, "outside this folder"),
        ("file: my_arm.urdf", "file: /etc/passwd", 11, "outside this folder"),
        # A newer format.
        ("schema_version: 1", "schema_version: 2", 1, "This can't be 2"),
    ],
)
def test_profile_mistakes_are_explained(
    folder: Path, before: str, after: str, line: int, expected: str
) -> None:
    assert before in PROFILE
    message = problems(folder, PROFILE.replace(before, after, 1))
    assert expected in message
    assert f"file.yaml, line {line}" in message
    assert "Fix: " in message


@pytest.mark.parametrize(
    ("before", "after", "line", "expected"),
    [
        ("  speed: {type", "  sim: {type", 25, "already an option called `--sim`"),
        ("  speed: {type", "  Speed: {type", 25, "can't be the name of an option"),
        ("default: 0.5", "default: 5", 25, "It can't be more than 1"),
        ("default: 0.5, ", "", 25, "no default"),
        ("required: true", "required: true, default: x", 24, "can't have a default"),
        ('sdk: ">=0.1,<0.2"', "sdk: new", 7, "isn't a version range"),
        ("scene: scene.py", "scene: ../scene.py", 31, "outside this folder"),
        ("  scene: scene.py\n", "", 29, "no scene to simulate"),
        ("kind: coded", "kind: magic", 1, "Use `coded`, `learned`"),
        ("kind: coded\n", "", 1, "Add `kind`"),
    ],
)
def test_skill_mistakes_are_explained(
    folder: Path, before: str, after: str, line: int, expected: str
) -> None:
    assert before in SKILL_FILE
    message = problems(folder, SKILL_FILE.replace(before, after, 1))
    assert expected in message
    assert f"file.yaml, line {line}" in message


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("0123456789" * 4, "main", "pinned to an exact commit"),
        ("space: joint,", "space: ee,", "needs a frame"),
        ("  joint_units: degrees\n", "", "`joint_units` is missing"),
        ("space: joint,", "space: joint, frame: base,", "no frame or rotation"),
        ("someone/pick-cube@", "./../weights@", "points outside this folder"),
        (", seconds: 15", "", "`seconds` is missing"),
        ("  simulated: true\n", "", "`simulated` is missing"),
        ("timeout_s: 30", "timeout_s: 15", "Make `timeout_s` at least 20."),
        ("{front: observation", "{wrist: observation", "sees through the wrist camera"),
        ("{front: reference", "{wrist: reference", "doesn't see through the wrist camera"),
        ("kind: learned\n", f"kind: learned\n{PARAMS}", "never hears of any options"),
    ],
)
def test_learned_skill_mistakes_are_explained(
    folder: Path, before: str, after: str, expected: str
) -> None:
    assert expected in problems(folder, LEARNED.replace(before, after, 1))


HAND = (
    LEARNED.replace("space: joint,", "space: ee, frame: base, rotation: quarter_turn,")
    .replace("  joint_units: degrees\n", "")
    .replace("[shoulder_pan, shoulder_lift, gripper]", "[x, y, z, turn_cos, turn_sin, gripper]")
    .replace(
        "  reference_images: {front: reference_front.jpg}\n",
        "  area: {x_mm: [60, 440], y_mm: [-320, 320]}\n",
    )
    + "tested_on: {gen3lite: {trials: 100, successes: 62}}\n"
)


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("  area: {x_mm: [60, 440], y_mm: [-320, 320]}\n", "", "`area` is missing"),
        ("[x, y, z, ", "[z, y, x, ", "Write `[x, y, z, turn_cos, turn_sin, gripper]`."),
        ("  inputs:\n", "  joint_units: degrees\n  inputs:\n", "There are no joints here."),
        ("{front: obs", "{side: a, front: obs", "only see through one camera"),
        ("  area:", "  reference_images: {front: a.jpg}\n  area:", "nothing to compare"),
        ("successes: 62", "successes: 101", "more often than it was tried"),
        ("trials: 100", "trials: 0", "equal to 1"),
        ("space: ee, frame: base, rotation: quarter_turn,", "space: joint,", "`joint_units`"),
    ],
)
def test_a_network_that_only_knows_the_hand(
    folder: Path, before: str, after: str, expected: str
) -> None:
    (folder / "hand.yaml").write_text(HAND)
    skill = load_skill(folder / "hand.yaml")
    assert isinstance(skill, LearnedSkill)
    assert skill.trained_on.area
    assert before in HAND
    assert expected in problems(folder, HAND.replace(before, after, 1))


def test_every_problem_is_listed_at_once_in_order(folder: Path) -> None:
    text = PROFILE.replace("author: priya", "athor: priya").replace("pin: 14", "pin: -1")
    message = problems(folder, text)
    assert message.index("`author` is missing") < message.index("`athor` isn't a field")
    assert message.index("`athor` isn't a field") < message.index("but it is -1")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a: [1", "isn't valid YAML"),
        ("", "has no fields"),
        ("- 1\n- 2\n", "has no fields"),
        ("a: &x 1\nb: *x\n", "aliases"),
        ("a: " + "[" * 100_000, "nested too deeply"),
        ("a: !!python/object/apply:os.system [ls]\n", "isn't valid YAML"),
    ],
)
def test_files_that_are_not_ours(folder: Path, text: str, expected: str) -> None:
    assert expected in problems(folder, text)


def test_an_explanation_cannot_rewrite_the_screen(folder: Path) -> None:
    """Someone may only want to look at what a stranger wrote."""
    # Windows doesn't allow such a name.
    file = folder / ("a.yaml" if sys.platform == "win32" else "a\x1b[2Jb.yaml")
    file.write_text('"\\e]0;x\\a": 1\n"\\u202e": 1\nkind: coded\n')
    with pytest.raises(FileError) as error:
        load_skill(file)
    assert "isn't a field here" in str(error.value)
    assert all(c.isprintable() or c == "\n" for c in str(error.value))


def test_missing_binary_and_huge_files(folder: Path) -> None:
    (folder / "binary").write_bytes(b"\xff\xfe\x00\x81")
    (folder / "huge").write_text("a: 1\n" * 100_000)
    for name, expected in [
        ("nothing", "no such file"),
        ("binary", "isn't a text file"),
        ("huge", "larger than"),
    ]:
        with pytest.raises(FileError, match=expected):
            load_profile(folder / name)


json_like = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner),
    max_leaves=8,
)
fields = st.sampled_from([*yaml.safe_load(PROFILE), *yaml.safe_load(LEARNED)])


@given(changes=st.dictionaries(fields, json_like, min_size=1, max_size=4))
def test_any_mistake_gives_an_explanation_not_a_crash(
    tmp_path_factory: pytest.TempPathFactory, changes: dict[str, object]
) -> None:
    file = tmp_path_factory.mktemp("any") / "file.yaml"
    for text, load in ((PROFILE, load_profile), (LEARNED, load_skill)):
        file.write_text(yaml.safe_dump({**yaml.safe_load(text), **changes}), encoding="utf-8")
        found: tuple[Problem, ...] = ()
        try:
            load(file)
        except FileError as error:
            found = error.problems
        assert all(problem.problem and problem.fix for problem in found)
