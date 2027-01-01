"""Films the clips for the README and the website. Everything in them is from real simulated runs.

    uv run --group media scripts/make_media.py docs/assets/hero.gif
    uv run --group media scripts/make_media.py website/static/pick-cube.webp
    uv run --group media scripts/make_media.py website/static/arms

The first shows the same command on every arm in ARMS, next to each other. The second shows the
robot skill that the file is named after, only on the first of these arms, larger and without the
command, and puts a still picture next to the clip. The third makes a picture of every built-in arm.
After the last two, run make_files.py. `website/static/two-arms.webp` is the first one without the
commands, for the home page.
"""

import contextlib
import itertools
import math
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ropaca import folders, library, matcher
from ropaca.cli import words
from ropaca.matcher import Trials
from ropaca.protocol import ParamValue
from ropaca.robot import Robot
from ropaca.runtime import run as runtime
from ropaca.schemas import Skill
from ropaca.sim import Simulation
from ropaca.types import TICK

ARMS = ("so101", "wx250s")
SKILL, SEED = "pick-cube", 7
# What differs from the usual options, or has to be given.
PARAMS: dict[str, dict[str, ParamValue]] = {
    "pick-cube": {"object": "red cube"},
    "press-button": {"button": "red button"},
    "draw-shape": {"shape": "star"},
    "tic-tac-toe": {"speed": 1.0},
}
# In the first scene, the pen has a colour that is easy to see. In the others, the network does its
# task, which it doesn't manage every time.
SEEDS = {"draw-shape": 5, "pick-red-cube": 6000010, "put-red-cube": 46030643}
COMMAND = 'ropaca run pick-cube --object "red cube" --arm '

WIDTH, PICTURE, TEXT = 960, 400, 176  # pixels
EVERY = 4  # ticks from one frame to the next
WEBSITE = (960, 600)  # pixels
MOST = 170  # frames of a clip there. What takes longer is shown faster, and the clip says so.
HOLD = 1500  # milliseconds that the last frame stays, on the website
TYPING, PAUSE, ENDING = 14, 8, 26  # frames

FONTS = ("/System/Library/Fonts/Menlo.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf")
SIZE, LINE = 13, 19
PAPER, INK = "#0c3429", "#f2f8f4"
COLOURS = {"31": "#ff8a80", "32": "#7ddf9c", "33": "#f6c453"}  # by the numbers terminals use


@dataclass
class Take:
    """What one arm did, frame by frame, and what was printed before each frame."""

    command: str
    pictures: list[Image.Image] = field(default_factory=list)
    lines: list[tuple[int, str]] = field(default_factory=list)


def film(
    arm: str,
    width: int,
    height: int = PICTURE,
    label_size: int = SIZE,
    name: str = SKILL,
    times: int = 1,
) -> Take:
    robot = library.arm(arm)
    folder, skill = library.skill(name)
    take = Take(COMMAND + arm)
    checks = matcher.compare(skill, runtime.planner_for(robot, skill))
    level = matcher.level(checks, Trials(0, 0))
    summary = words.headline(skill.name, robot.profile.display_name, level)
    take.lines += [(0, line) for line in (summary + "\n" + words.table(checks)).split("\n")]

    @contextlib.contextmanager
    def show(simulation: Simulation) -> Iterator[None]:
        ticks = itertools.count()

        def look() -> None:
            if next(ticks) % (EVERY * times) == 0:
                large = Image.fromarray(simulation.picture(2 * width, 2 * height))
                take.pictures.append(large.resize((width, height), Image.Resampling.LANCZOS))

        simulation.after_tick = look
        yield

    ended = runtime.simulate(
        arm,
        robot,
        folder,
        skill,
        options(skill),
        runtime.Options(seed=SEEDS.get(skill.name, SEED)),
        say=lambda text: take.lines.append((len(take.pictures), f"  {text}")),
        show=show,
    )
    if not ended.result or not ended.result.success:
        sys.exit(f"{arm} didn't manage it: {words.ending(ended)}")
    end = max(number for number, _ in take.lines)
    take.lines.append((end, words.ending(ended)))
    take.pictures = take.pictures[: end + ENDING]
    for picture in take.pictures:
        _label(picture, robot, label_size, f", {times} times as fast" if times > 1 else "")
    return take


def options(skill: Skill) -> dict[str, ParamValue]:
    usual = {key: param.default for key, param in skill.params.items() if param.default is not None}
    return {**usual, **PARAMS.get(skill.name, {})}


def clip(name: str) -> list[Image.Image]:
    """One robot skill on the first arm, as fast as it takes to fit."""
    folder, skill = library.skill(name)
    seen = runtime.simulate(
        ARMS[0],
        library.arm(ARMS[0]),
        folder,
        skill,
        options(skill),
        runtime.Options(seed=SEEDS.get(skill.name, SEED)),
    )
    times = max(1, math.ceil(seen.seconds / (EVERY * TICK) / MOST))
    return film(ARMS[0], *WEBSITE, label_size=30, name=name, times=times).pictures


def side_by_side() -> list[Image.Image]:
    takes = [film(arm, WIDTH // len(ARMS), label_size=18).pictures for arm in ARMS]
    frames = []
    for number in range(max(map(len, takes))):
        frame = Image.new("RGB", (WIDTH, PICTURE))
        for column, pictures in enumerate(takes):
            picture = pictures[min(number, len(pictures) - 1)]
            frame.paste(picture, (column * WIDTH // len(ARMS), 0))
        frames.append(frame)
    return frames


def portrait(robot: Robot) -> Image.Image:
    """The arm at its home position, on an empty table."""
    width, height = WEBSITE
    simulation = Simulation(robot)
    simulation.connect()
    large = Image.fromarray(simulation.picture(2 * width, 2 * height))
    simulation.disconnect()
    picture = large.resize(WEBSITE, Image.Resampling.LANCZOS)
    _label(picture, robot, 30)
    return picture


def _label(picture: Image.Image, robot: Robot, size: int, more: str = "") -> None:
    place = (picture.width - 12, picture.height - 10)
    text = f"Simulated {robot.profile.display_name}{more}"
    ImageDraw.Draw(picture).text(place, text, "#3b4a45", _font(size), anchor="rs")


def compose(takes: list[Take]) -> list[Image.Image]:
    """Each command is typed, and then its arm moves below what it prints."""
    opening = TYPING + PAUSE
    frames = []
    for number in range(opening + max(len(take.pictures) for take in takes)):
        frame = Image.new("RGB", (WIDTH, TEXT + PICTURE), PAPER)
        part = WIDTH // len(takes)
        for column, take in enumerate(takes):
            typed = take.command[: len(take.command) * (number + 1) // TYPING]
            now = max(0, number - opening)
            frame.paste(take.pictures[min(now, len(take.pictures) - 1)], (column * part, TEXT))
            printed = [line for at, line in take.lines if at <= now and number >= opening]
            _write(frame, column * part, [f"\x1b[33m$\x1b[0m {typed}", *printed])
        frames.append(frame)
    # Some people have animations switched off, and see only the first frame. Show them the result.
    return frames[-ENDING // 2 :] + frames[: -ENDING // 2]


def _write(frame: Image.Image, left: int, lines: list[str]) -> None:
    """The last lines that fit, as a terminal would show them."""
    draw = ImageDraw.Draw(frame)
    for row, line in enumerate(lines[-(TEXT // LINE) :]):
        x, colour = left + 16.0, INK
        for part in re.split(r"(\x1b\[\d+m)", line):
            if part.startswith("\x1b"):
                colour = COLOURS.get(part[2:-1], INK)
            else:
                draw.text((x, 4 + row * LINE), part, colour, _font(SIZE))
                x += draw.textlength(part, _font(SIZE))


def _font(size: int) -> ImageFont.FreeTypeFont:
    path = next(path for path in FONTS if Path(path).exists())
    return ImageFont.truetype(path, size)


def save(frames: list[Image.Image], file: Path) -> None:
    # One palette for all frames, or colours that should stay the same would flicker.
    sample = Image.new("RGB", (frames[0].width, frames[0].height * 4))
    for row in range(4):
        sample.paste(frames[(len(frames) - 1) * row // 3], (0, row * frames[0].height))
    palette = sample.quantize(255, method=Image.Quantize.MEDIANCUT, kmeans=3)
    small = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in frames]
    file.parent.mkdir(parents=True, exist_ok=True)
    small[0].save(
        file,
        save_all=True,
        append_images=small[1:],
        duration=round(EVERY * TICK * 1000),
        loop=0,
        optimize=True,
        disposal=1,
    )
    seconds = len(frames) * EVERY * TICK
    print(f"{file}: {seconds:.1f} seconds, {file.stat().st_size / 1e6:.1f} MB")


def save_for_website(frames: list[Image.Image], file: Path) -> None:
    """The site's security policy allows pictures but no videos, so this is a picture that moves."""
    still = file.with_name(f"{file.stem}-still.webp")
    frames[-1].save(still, quality=80, method=6)
    frames[0].save(
        file,
        save_all=True,
        append_images=frames[1:],
        duration=[round(EVERY * TICK * 1000)] * (len(frames) - 1) + [HOLD],
        loop=0,
        quality=60,
        method=6,
    )
    for each in (file, still):
        print(f"{each}: {each.stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Say where to write the clip.")
    if sys.argv[1].endswith("arms"):
        for profile in sorted(folders.built_in("profiles").glob("*/profile.yaml")):
            goal = Path(sys.argv[1], f"{profile.parent.name}.webp")
            goal.parent.mkdir(exist_ok=True)
            portrait(Robot.load(profile)).save(goal, quality=80, method=6)
        sys.exit()
    if sys.argv[1].endswith(".webp"):
        goal = Path(sys.argv[1])
        save_for_website(side_by_side() if goal.stem == "two-arms" else clip(goal.stem), goal)
        sys.exit()
    save(compose([film(arm, WIDTH // len(ARMS)) for arm in ARMS]), Path(sys.argv[1]))
