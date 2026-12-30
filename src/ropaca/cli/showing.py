"""`ropaca show`: what one robot skill does, what it needs and who made it. Nothing is installed."""

import json as writer
from pathlib import Path
from typing import Any

import typer

from ropaca import APP_NAME, library
from ropaca.cli import pulling, words
from ropaca.library import NotFound
from ropaca.schemas import FileError, LearnedSkill, Skill

FINGERS = {
    "two_finger": "A gripper with two fingers",
    "parallel": "A gripper with two fingers that both move",
    "pivot": "A gripper with one finger that swings towards the other",
}
FEEDBACK = {"position": "their position", "position_and_load": "their position and load"}


def show(name: str, *, json: bool) -> None:
    if library.is_shared(name):
        index, new = pulling.newest(name)
        about, skill, code = pulling.about(index, new), new.skill, f"{new.source}/tree/{new.commit}"
        more = f"`{APP_NAME} pull {name}` installs it, and asks first."
    else:
        try:
            folder, skill = library.skill(name)
        except (NotFound, FileError) as error:
            raise words.not_there(error) from None
        about, code = _ours(name, folder, skill), str(folder)
        more = f"`{APP_NAME} check {name}` says whether it suits your arm."
    if json:
        found: dict[str, Any] = {"name": name, "code": code}
        if skill:
            fields = ("version", "description", "license", "kind", "tags")
            found |= skill.model_dump(mode="json", include=set(fields))
            found |= {"needs": needs(skill), "options": [*skill.params]}
        typer.echo(writer.dumps(found, indent=1))
        return
    typer.echo(about)
    if skill is None:
        typer.echo(f"It needs a newer {APP_NAME}, so this one can't say more about it.")
        return
    for title, lines in (
        ("Needs", needs(skill)),
        ("Options", _options(skill)),
        ("Before", [skill.setup.text] if skill.setup else []),
    ):
        for number, line in enumerate(lines):
            typer.echo(words.theirs(f"  {title if number == 0 else '':<8}  ", line))
    typer.echo(f"\n{more}")


def _ours(name: str, folder: Path, skill: Skill) -> str:
    built_in = name in library.built_in_skills()
    made = f"{APP_NAME}. It comes with the program" if built_in else "Someone on this computer"
    lines = [
        ("Skill", f"{skill.name} {skill.version}"),
        ("Does", skill.description),
        ("Made by", made),
        ("License", skill.license),
    ]
    said = [words.theirs(f"  {title:<8}  ", text) for title, text in lines]
    return "\n".join([*said, f"  Code      {folder}"])  # in one piece, so that it can be copied


def _options(skill: Skill) -> list[str]:
    return [
        f"--{name.replace('_', '-')}: {option.help.rstrip('.')}"
        + (". Needed." if option.required else f". Usually {option.default}.")
        for name, option in skill.params.items()
    ]


def needs(skill: Skill) -> list[str]:
    """What the matcher compares with an arm, in words."""
    wants = skill.requires
    found = [f"At least {wants.min_joints} joints"]
    if isinstance(skill, LearnedSkill):
        learned = ", ".join(skill.trained_on.arms)
        if skill.action.space == "joint":
            found.append(f"The kind of arm that it learned on: {learned}")
        else:
            others = [arm for arm in skill.tested_on if arm not in skill.trained_on.arms]
            tested = f", and was tested on {', '.join(others)}" if others else ""
            found.append(f"No special kind of arm. It learned on {learned}{tested}")
    if wants.gripper:
        fingers = FINGERS[wants.gripper.type]
        found.append(f"{fingers}, which opens at least {wants.gripper.min_opening_mm:g} mm")
    if wants.payload_g:
        found.append(f"Strength to carry {wants.payload_g:g} g")
    if region := wants.region:
        (near, far), (right, left) = region.radius_mm, region.angle_deg
        way = " with the hand pointing straight down" if region.approach == "down" else ""
        found.append(
            f"Reach: from {near / 10:g} to {far / 10:g} cm away{way}, "
            f"from {_side(right)} to {_side(left)}"
        )
    for camera in wants.cameras:
        found.append(f"A {camera.role} camera with {camera.min_width}x{camera.min_height} pixels")
    if wants.feedback != "none":
        found.append(f"Motors that report {FEEDBACK[wants.feedback]}")
    if wants.compute.gpu != "none":
        found.append("A GPU" + (", if you have one" if wants.compute.gpu == "helpful" else ""))
    if "ram_gb" in wants.compute.model_fields_set:
        found.append(f"A computer with {wants.compute.ram_gb:g} GB of memory")
    return found


def _side(angle: float) -> str:
    if not angle:
        return "straight ahead"
    return f"{abs(angle):g} degrees to its {'right' if angle < 0 else 'left'}"
