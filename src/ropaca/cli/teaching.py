"""Records examples and trains on them. LeRobot's own programs do both, and ropaca starts them."""

import json
import shlex
import shutil
import signal
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import typer

from ropaca import APP_NAME, adapter, cameras, learned, own
from ropaca.cli import fetching, real, words
from ropaca.robot import Robot

# From 0 to 255. Our guess: a lit table is far brighter, even a dark one.
DARK = 30
WAKES = 2.0  # seconds that a camera gets to adapt to the light

# Half as wide and high as what a camera sees. That is enough, and training takes a quarter.
SHRINK = 2
# Seconds to put everything back, at most. Nobody has to wait that long.
RESET = 600

LEADER_JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
LEADER_KEYS = """
You move the arm with the leader arm, from where both are when it begins. So bring this arm to its
home pose first, and the leader to the same one. `{app} control` and its key h do the first half. In
this terminal, these keys work. If it asks for a calibration of the leader arm, that is LeRobot's.

  Right        this example is done. Then put everything back, and press it again for the next
  Left         throw away this example, or the last one if the next hasn't begun, and do it again
  Esc          end, and keep this example
  Ctrl+C       stop at once, and lose this example
"""


@dataclass(frozen=True)
class Examples:
    """What a folder with LeRobot's kind of dataset says about itself."""

    folder: Path
    model: str  # the kind of arm
    simulated: bool
    episodes: int
    frames: int
    rate: float
    names: tuple[str, ...]  # of the joints, in their order
    images: Mapping[str, tuple[int, int]]  # from a camera's role to the height and width

    @classmethod
    def of(cls, folder: Path) -> "Examples":
        """Raises ValueError with a sentence for the user."""
        file = folder / "meta/info.json"
        try:
            info = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ValueError(f"There are no examples in {folder}.") from None
        try:
            maker, _, rest = str(info["robot_type"]).partition("_")
            if maker != APP_NAME or not rest:
                raise ValueError(
                    f"The examples in {folder} weren't recorded with {APP_NAME} or its plugin. "
                    "Their joints may have other zero points, and then the arm would go somewhere "
                    "else than it should."
                )
            features = info["features"]
            names = features["action"]["names"]
            if (
                info["codebase_version"] != "v3.0"
                or names != features["observation.state"]["names"]
            ):
                raise KeyError
            images = {
                name.removeprefix("observation.images."): (each["shape"][0], each["shape"][1])
                for name, each in features.items()
                if name.startswith("observation.images.")
            }
            return cls(
                folder.resolve(),
                rest.removesuffix("_simulated"),
                rest.endswith("_simulated"),
                int(info["total_episodes"]),
                int(info["total_frames"]),
                float(info["fps"]),
                tuple(name.removesuffix(".pos") for name in names),
                images,
            )
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ValueError(f"{file} isn't what LeRobot 0.7 writes.") from None

    @property
    def text(self) -> str:
        what = "simulated example" if self.simulated else "example"
        each = self.frames / self.rate / max(1, self.episodes)
        many = "" if self.episodes == 1 else "s"
        return f"{self.episodes} {what}{many}, {each:.1f} seconds each on average"


# --- Recording ---


@dataclass(frozen=True)
class How:
    task: str
    out: Path
    leader: str | None
    episodes: int
    seconds: float
    rate: int
    speed: float
    headless: bool


def record(arm: str, robot: Robot, config: own.Config | None, how: How, *, yes: bool) -> int:
    """`config` is None for a simulated arm. Returns what LeRobot's program returns."""
    if not how.task.strip():
        raise words.stop("Say in words what the arm shall learn.", words.WRONG_USAGE)
    if how.leader and tuple(adapter.names(robot)) != (*LEADER_JOINTS, adapter.GRIPPER):
        raise words.stop(
            f"An SO-101 leader arm has other joints than a {robot.profile.display_name}. Leave out "
            "--leader to use the keyboard.",
            words.NOT_COMPATIBLE,
        )
    before = 0
    if how.out.exists():
        before = _examples(how.out).episodes
        typer.echo(f"{how.out} has {before} already. These come on top.")
    eyes = _look(config, real.mine(robot, config)) if config else {}
    fetching.for_training(yes=yes)
    typer.echo(
        LEADER_KEYS.format(app=APP_NAME)
        if how.leader
        else "\nThe keys are explained when the arm is ready."
    )
    if config is None:
        typer.echo(
            "This arm is simulated, and its table is empty. That is good for practising, and for "
            "little else."
        )
    code = _start(_recorder(arm, how, eyes, simulated=config is None, more=how.out.exists()))
    # LeRobot makes the folder before anyone has agreed to anything.
    if not before and not _has_any(how.out):
        shutil.rmtree(how.out, ignore_errors=True)
        typer.echo("\nNothing was recorded.")
        return code
    typer.echo(
        f"\n{how.out} has {_examples(how.out).text}. Nothing was uploaded. Train on them with\n"
        f"  {APP_NAME} finetune SKILL --data {shlex.quote(str(how.out))}"
    )
    if config:
        typer.echo(real.how_to_let_go(robot))
    return code


def _recorder(
    arm: str, how: How, eyes: Mapping[str, dict[str, Any]], *, simulated: bool, more: bool
) -> list[str]:
    folder = how.out.resolve()
    robot = [f"--robot.type={APP_NAME}", f"--robot.arm={arm}", f"--robot.fps={how.rate}"]
    robot += [f"--robot.speed={how.speed}", f"--robot.shrink={SHRINK}"]
    if simulated:
        robot += ["--robot.sim=true", f"--robot.view={_yes(not how.headless)}"]
    else:
        robot += [f"--robot.cameras={json.dumps(eyes)}"]
    if how.leader:
        robot += ["--robot.follow_from_here=true"]
        robot += ["--teleop.type=so101_leader", f"--teleop.port={how.leader}", "--teleop.id=leader"]
    else:
        robot += [f"--teleop.type={APP_NAME}_keys"]
    return [
        learned.program("lerobot-record"),
        *robot,
        "--dataset.repo_id=local/examples",
        f"--dataset.root={folder}",
        f"--dataset.single_task={how.task}",
        f"--dataset.num_episodes={how.episodes}",
        f"--dataset.episode_time_s={how.seconds}",
        f"--dataset.reset_time_s={RESET}",
        f"--dataset.fps={how.rate}",
        "--dataset.push_to_hub=false",  # or it uploads them, and to a public place
        f"--resume={_yes(more)}",
        f"--play_sounds={_yes(not simulated)}",
    ]


def _look(config: own.Config, mine: real.Mine) -> dict[str, dict[str, Any]]:
    """How LeRobot finds each camera, after a look through it."""
    roles = [role for role in config.cameras if role in mine.cameras]
    if not roles:
        raise words.stop(
            "Nobody can learn without pictures, and no camera is calibrated yet. Run "
            f"`{APP_NAME} calibrate`.",
            words.HARDWARE,
        )
    found = {}
    try:
        for role in roles:
            place = mine.cameras[role]
            number = cameras.number_of(place, config.cameras[role])
            webcam = cameras.Webcam(number, place)
            try:
                _refuse_the_dark(role, webcam)
            finally:
                webcam.close()
            found[role] = {
                "type": "opencv",
                "index_or_path": number,
                "width": place.width,
                "height": place.height,
                "backend": cameras.SYSTEMS.get(sys.platform, "CAP_V4L2").removeprefix("CAP_"),
            }
    except (OSError, ImportError) as error:
        raise words.stop(str(error), words.HARDWARE) from None
    return found


def _refuse_the_dark(role: str, webcam: cameras.Webcam) -> None:
    image, first = webcam.picture()
    taken = first
    while image.mean() < DARK and taken < first + WAKES:
        image, taken = webcam.picture(after=taken)
    if image.mean() < DARK:
        raise words.stop(
            f"The {role} camera's picture is too dark to learn from. Switch on a light, or uncover "
            "the camera.",
            words.HARDWARE,
        )


def _has_any(folder: Path) -> bool:
    try:
        return Examples.of(folder).episodes > 0
    except ValueError:
        return False


# --- Both ---


def _examples(folder: Path) -> Examples:
    try:
        return Examples.of(folder)
    except ValueError as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None


def _yes(is_it: bool) -> str:
    return "true" if is_it else "false"


def _start(command: list[str]) -> int:
    """Run one of LeRobot's programs in this terminal, until it has ended by itself.

    It is the one that stops the arm. So whatever stops it goes there, and this waits for it.
    """
    program: subprocess.Popen[bytes] | None = None

    def pass_on(number: int, frame: object) -> None:
        # A terminal has sent the others to both. And they aren't ignored, because the program would
        # inherit that.
        if number == signal.SIGTERM and program:
            program.terminate()

    wanted = ["SIGINT", "SIGQUIT", "SIGTSTP", "SIGHUP", "SIGTERM"]  # Windows doesn't have them all
    signals = [getattr(signal, name) for name in wanted if hasattr(signal, name)]
    before = [signal.signal(each, pass_on) for each in signals]
    try:
        with learned.surroundings() as env:
            program = subprocess.Popen(command, env=env)  # noqa: S603
            code = program.wait()
    finally:
        for each, handler in zip(signals, before, strict=True):
            signal.signal(each, handler)
    return code if code >= 0 else 128 - code
