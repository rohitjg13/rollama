"""Whether a skill suits an arm, and how sure we are that it works there.

These rules exist only here. Everything that shows a level, on a screen or on the website, gets it
from this file.
"""

import functools
import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
from packaging.specifiers import SpecifierSet

from ropaca import adapter, frames, sdk
from ropaca.protocol import Pose, Refused
from ropaca.runtime.planner import Planner
from ropaca.schemas import Skill
from ropaca.schemas.profile import FEEDBACK_ORDER
from ropaca.schemas.skill import LearnedSkill, Region

# Real trials before a number means anything, and the share that has to succeed.
ENOUGH = 20
GOOD = 0.7

# How finely to look at the region that a skill needs.
STEP = 0.01
SIDEWAYS = math.radians(15)
CEILING = 10.0  # metres. No arm gets there, and trying would take for ever.


class Level(StrEnum):
    VERIFIED = "verified"
    UNRELIABLE = "unreliable"
    UNTESTED = "untested"
    NOT_COMPATIBLE = "not compatible"


@dataclass(frozen=True)
class Check:
    """One thing that a skill needs, and whether the arm has it."""

    name: str
    ok: bool
    text: str


@dataclass(frozen=True)
class Trials:
    successes: int
    total: int

    @property
    def likely(self) -> tuple[float, float]:
        """Where the true rate probably is: the 95% Wilson interval."""
        if not self.total:
            return 0, 1
        n, share, z = self.total, self.successes / self.total, 1.96
        middle = share + z * z / (2 * n)
        spread = z * math.sqrt(share * (1 - share) / n + z * z / (4 * n * n))
        scale = 1 + z * z / n
        return max(0, (middle - spread) / scale), min(1, (middle + spread) / scale)

    def __str__(self) -> str:
        """Never a percentage without the count."""
        if not self.total:
            return "no trials"
        low, high = self.likely
        share = 100 * self.successes / self.total
        # 199 of 200 isn't 100%, and 1 of 200 isn't 0%.
        rounded = min(max(round(share), 1), 99) if 0 < share < 100 else round(share)
        return (
            f"{self.successes} of {self.total} ({rounded}%, "
            f"likely {low * 100:.0f}-{high * 100:.0f}%)"
        )


def level(checks: list[Check], real: Trials) -> Level:
    """`real` counts trials on real arms of this type. Simulated ones never count."""
    if not all(check.ok for check in checks):
        return Level.NOT_COMPATIBLE
    if real.total < ENOUGH:
        return Level.UNTESTED
    return Level.VERIFIED if real.successes >= GOOD * real.total else Level.UNRELIABLE


def may_move_a_real(arm: str, skill: Skill, simulated: Trials) -> bool:
    """Whether what is known about a skill is enough for a real arm of this kind.

    Nobody can foresee what a policy does on an arm that it has never learned on, even if it only
    knows the hand and everything fits. So it has to work in simulation first, for its author or
    for whoever uses it. `simulated` counts the trials of the latter.
    """
    if not isinstance(skill, LearnedSkill) or arm in skill.trained_on.arms:
        return True
    told = skill.tested_on.get(arm)
    known = [simulated, Trials(told.successes, told.trials) if told else Trials(0, 0)]
    return any(each.total >= ENOUGH and each.successes >= each.total / 2 for each in known)


def compare(skill: Skill, planner: Planner) -> list[Check]:
    """Everything the skill needs, with what is missing first."""
    checks = [_joints(skill, planner), *_computer(skill)]
    if isinstance(skill, LearnedSkill):
        checks += _model(skill, planner)
    if sdk.VERSION not in SpecifierSet(skill.sdk):
        checks.append(Check("sdk", False, f"is version {sdk.VERSION} (needs {skill.sdk})"))
    if skill.requires.gripper:
        checks.append(_gripper(skill, planner))
    if skill.requires.payload_g:
        checks.append(_payload(skill, planner))
    if skill.requires.region:
        checks.append(_reach(skill.requires.region, planner))
    checks += _cameras(skill, planner)
    if skill.requires.feedback != "none":
        checks.append(_feedback(skill, planner))
    return sorted(checks, key=lambda check: check.ok)


def _joints(skill: Skill, planner: Planner) -> Check:
    has, needs = len(planner.robot.profile.joints), skill.requires.min_joints
    return Check("joints", has >= needs, f"{has} (needs {needs})")


def _computer(skill: Skill) -> list[Check]:
    """Only what is missing. Hardly any skill needs more than what every computer has."""
    needs, found = skill.requires.compute, []
    if needs.gpu == "required":
        found.append(Check("gpu", False, "can't be used yet (needs one)"))
    if hasattr(os, "sysconf"):  # not on Windows
        has = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
        if has < needs.ram_gb:
            found.append(Check("memory", False, f"{has:.0f} GB (needs {needs.ram_gb:g} GB)"))
    return found


def _model(skill: LearnedSkill, planner: Planner) -> list[Check]:
    """A policy's numbers fit one kind of arm. On another it would run without any complaint. If
    they are about the hand, they fit others too, and what counts is whether someone has tried."""
    action, model, arms = skill.action, skill.model, skill.trained_on.arms
    by_hand = (action.space, action.frame, action.rotation) == ("ee", "base", "quarter_turn")
    unknown = [
        what
        for what, known in (
            (f"a {model.policy} policy", model.policy == "act"),
            (
                f"places of the hand as `{action.frame}` and `{action.rotation}`",
                by_hand or action.space == "joint",
            ),
            (f"{action.mode} actions", action.mode == "absolute"),
            (f"joints in {model.joint_units}", model.joint_units != "percent"),
        )
        if not known
    ]
    if unknown:
        return [Check("model", False, f"has {' and '.join(unknown)}, and that can't run yet")]
    arm = planner.robot.profile.model
    if by_hand:
        return [_seen_there(skill, arm)]
    # The model of the arm, as two kinds of arm can give their joints the same names.
    if arm not in arms:
        text = (
            f"learned on {', '.join(arms)} only. Its numbers are the joint angles of that arm, and "
            "mean nothing on this one"
        )
        return [Check("model", False, text)]
    has = adapter.names(planner.robot)
    for numbers in (model.inputs.state, model.outputs.action):
        if sorted(numbers) != sorted(has):
            text = f"is for the joints {', '.join(numbers)}, and this arm has {', '.join(has)}"
            return [Check("model", False, text)]
    return [Check("model", True, f"learned on this kind of arm, from {_examples(skill)}")]


def _seen_there(skill: LearnedSkill, arm: str) -> Check:
    """For a policy that only knows the hand, which any arm may try in simulation. What a real one
    needs is in `may_move_a_real`."""
    arms, tested = skill.trained_on.arms, skill.tested_on.get(arm)
    text = "never learned on this kind of arm"
    if arm in arms:
        others = f" and {len(arms) - 1} more" if len(arms) > 1 else ""
        text = f"learned on this kind of arm{others}, from {_examples(skill)}"
    elif not tested:
        text += ", and nobody has tested it there. It may work or fail, so try it in simulation"
    if tested:
        text += (
            ". Its author tested it there, only in simulation, and it worked in "
            f"{Trials(tested.successes, tested.trials)}"
        )
    return Check("model", True, text)


def _examples(skill: LearnedSkill) -> str:
    kind = "simulated " if skill.trained_on.simulated else ""
    count = skill.trained_on.episodes
    return f"{count} {kind}example{'s' if count > 1 else ''}"


def _gripper(skill: Skill, planner: Planner) -> Check:
    has, needs = planner.robot.profile.gripper, skill.requires.gripper
    assert needs is not None  # noqa: S101
    if needs.type not in ("two_finger", has.type):
        return Check("gripper", False, f"is a {has.type} gripper (needs a {needs.type} one)")
    return Check(
        "gripper",
        has.max_opening_mm >= needs.min_opening_mm,
        f"opens {has.max_opening_mm:.0f} mm (needs {needs.min_opening_mm:.0f} mm)",
    )


def _payload(skill: Skill, planner: Planner) -> Check:
    limits, needs = planner.robot.profile.limits, skill.requires.payload_g
    return Check(
        "payload",
        limits.payload_g >= needs,
        f"carries {limits.payload_g:.0f} g, {limits.payload_source} (needs {needs:.0f} g)",
    )


def _cameras(skill: Skill, planner: Planner) -> list[Check]:
    has = {camera.role: camera for camera in planner.robot.profile.cameras}
    checks = []
    for needs in skill.requires.cameras:
        camera = has.get(needs.role)
        if camera is None:
            text = f"needs a {needs.role} camera, and this arm has {', '.join(has) or 'none'}"
        else:
            text = (
                f"{needs.role}, {camera.min_width}x{camera.min_height} "
                f"(needs {needs.min_width}x{needs.min_height})"
            )
        ok = (
            camera is not None
            and camera.min_width >= needs.min_width
            and camera.min_height >= needs.min_height
        )
        checks.append(Check("camera", ok, text))
    return checks


def _feedback(skill: Skill, planner: Planner) -> Check:
    profile, needs = planner.robot.profile, skill.requires.feedback
    parts = [joint.feedback for joint in profile.joints] + [profile.gripper.feedback]
    has = min(parts, key=FEEDBACK_ORDER.index)
    words = {"none": "nothing", "position": "position", "position_and_load": "position and load"}
    return Check(
        "feedback",
        FEEDBACK_ORDER.index(has) >= FEEDBACK_ORDER.index(needs),
        f"reports {words[has]} (needs {words[needs]})",
    )


def picks_up(planner: Planner) -> tuple[float, float] | None:
    """From and to how far straight ahead the hand can come down to things on the table. No skill
    needs this, but people want to know it of an arm."""
    down = Region(shape="table_arc", radius_mm=(0, 1), height_mm=(0, 60), approach="down")
    works, middle = _can_work(down, planner), round(planner.kinematics.furthest() / 2 / STEP) * STEP
    if not works(middle, 0):
        return None
    near = far = middle
    while near > STEP and works(near - STEP, 0):
        near -= STEP
    while works(far + STEP, 0):
        far += STEP
    return near, far


def _can_work(region: Region, planner: Planner) -> Callable[[float, float], bool]:
    """Tells for a distance and an angle whether the arm can move there as a skill would."""
    low, high = (max(height, planner.lowest) for height in region.height)
    down = region.approach == "down"
    furthest = planner.kinematics.furthest()  # takes a while, so only once

    def works(distance: float, angle: float) -> bool:
        # Fingers can close towards the arm or across. A skill may take either.
        turns = (angle, angle + math.pi / 2) if down else (None,)
        # Rounded, because many skills ask for the same places, and each takes a while.
        distance = round(float(distance), 6)
        if distance > furthest + STEP or high > CEILING:
            return False
        return any(_fits(planner, distance, float(angle), low, high, turn) for turn in turns)

    return works


@functools.lru_cache(1000)
def _fits(
    planner: Planner, distance: float, angle: float, low: float, high: float, down: float | None
) -> bool:
    """`down` is how far the hand is turned when it has to point down."""
    x, y = distance * math.cos(angle), distance * math.sin(angle)
    home = planner.robot.home
    try:
        if down is not None:
            pose = Pose(position=(x, y, low), rotation=frames.pointing_down(down))
            planner.way_down(pose, high - low, home, gripper=1)
        else:
            for height in (low, high):
                planner.reach(Pose(position=(x, y, height)), home, gripper=1)
    except Refused:
        return False
    return True


def _reach(region: Region, planner: Planner) -> Check:
    """Tries the region in steps, with the same movement that a skill would make there."""
    near, far = region.radius
    right, left = region.angle
    middle = (right + left) / 2
    verb = "work straight down" if region.approach == "down" else "reach"
    works = _can_work(region, planner)
    # Someone may ask for a kilometre. It is enough to try the first step that is too far.
    end = min(far, max(near, planner.kinematics.furthest()) + 3 * STEP) + STEP / 2

    ahead = np.arange(max(near, STEP), end, STEP)
    missing = [distance for distance in ahead if not works(distance, middle)]
    if missing:
        everywhere = np.arange(STEP, min(end, planner.kinematics.furthest() + 3 * STEP), STEP)
        good = [distance for distance in everywhere if works(distance, middle)]
        if not good:
            text = f"can't {verb} anywhere (needs {_cm(near)} to {_cm(far)} cm)"
        elif good[-1] < far - STEP / 2:
            text = f"can't {verb} beyond {_cm(good[-1])} cm (needs {_cm(far)} cm)"
        elif good[0] > near + STEP / 2:
            text = f"can't {verb} closer than {_cm(good[0])} cm (needs {_cm(near)} cm)"
        else:
            text = f"can't {verb} at {_cm(missing[0])} cm (needs {_cm(near)} to {_cm(far)} cm)"
        return Check("reach", False, text)

    sides = np.linspace(right, left, max(2, math.ceil((left - right) / SIDEWAYS)) + 1)
    for angle in sorted(sides, key=lambda side: abs(side - middle)):
        if not all(works(distance, angle) for distance in (max(near, STEP), far)):
            degrees = round(abs(math.degrees(angle)), 3)
            text = f"can't {verb} {degrees:.0f} degrees to the side"
            return Check("reach", False, text)
    return Check("reach", True, f"can {verb} from {_cm(near)} to {_cm(far)} cm")


def _cm(metres: float) -> str:
    # First without the last few digits, because not every processor has the same ones there.
    return f"{round(metres * 100, 3):.0f}"
