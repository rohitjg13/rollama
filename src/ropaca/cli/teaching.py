"""Records examples and trains on them. LeRobot's own programs do both, and ropaca starts them."""

import json
import math
import shlex
import shutil
import signal
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import typer
import yaml
from pydantic import ValidationError

from ropaca import APP_NAME, adapter, cameras, learned, library, own
from ropaca.cli import fetching, keys, real, words
from ropaca.robot import Robot
from ropaca.runtime.worker import WorkerFailed
from ropaca.schemas import LearnedSkill
from ropaca.schemas.skill import SKILL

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

# Guesses. LeRobot's own example needed 80,000 steps from nothing, for another task.
FROM_NOTHING, FURTHER = 100_000, 20_000
CHECKPOINTS = 5
CHECKPOINT = 0.62  # GB, measured with that same model
# Steps a second. Measured once, with a model that had 52 million parameters.
MEASURED = 2.1, 2.4
# From https://huggingface.co/docs/hub/jobs-pricing
CLOUD, PRICE = "a10g-small", "$1.00 an hour on 28 December 2026"
CLOUD_HOURS = 10
IN_THE_CLOUD = """
{app} starts nothing here, and never rents anything. We have never tried this command ourselves.
{begins}
If you run it:

- It costs money: {price}, for a computer with an NVIDIA A10G. How many hours
  it takes isn't known. It ends after {hours} hours at the latest, finished or not. `hf jobs
  hardware` shows today's prices.
- It uploads your examples, with all their pictures, to a private repository of yours on Hugging
  Face, and puts the model into another private one. Look there whether both really are private.
- You need an account there with credit, and `hf auth login`.
- It uses LeRobot's newest version there, and {app} can only run models that fit version 0.7.1.
- Write your account's name in place of YOUR-NAME.

{command}

Then get the model, and let {app} make the skill from it:

{fetch}
{again}"""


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
            how = f'`{APP_NAME} record "Pick up the red cube" --out {folder}` makes some.'
            raise ValueError(f"There are no examples in {folder}. {how}") from None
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


# --- Training ---


@dataclass(frozen=True)
class Plan:
    source: Path
    skill: LearnedSkill  # the new one
    data: Examples
    out: Path
    old: str  # where the old skill has its weights, from its manifest
    begins: str | None  # the folder with these, if it goes on from them
    why_not: str  # if it begins from nothing
    wanted: int | None  # steps
    device: str | None

    @property
    def steps(self) -> int:
        return self.wanted or (FURTHER if self.begins else FROM_NOTHING)

    @property
    def training(self) -> Path:
        """Where LeRobot keeps what it needs to go on."""
        return self.out.with_name(f"{self.out.name}-training")

    @property
    def trained(self) -> Path:
        return self.training / "checkpoints/last/pretrained_model"


def plan(
    source: Path,
    skill: LearnedSkill,
    robot: Robot,
    folder: Path,
    out: Path | None,
    steps: int | None,
    device: str | None,
    *,
    yes: bool,
) -> Plan:
    data = _examples(folder)
    if data.episodes < 1 or not data.images:
        raise words.stop(f"There are no examples with pictures in {folder}.", words.WRONG_USAGE)
    if data.model != robot.profile.model:
        raise words.stop(
            f"These examples are from the arm {data.model}, and this is a "
            f"{robot.profile.display_name}. Add --arm {data.model}.",
            words.WRONG_USAGE,
        )
    out = (out or Path(f"{skill.name}-{data.model}")).resolve()
    if out.exists():
        raise words.stop(f"There is something called {out} already.", words.WRONG_USAGE)
    if (skill.finetune and not skill.finetune.supported) or skill.model.policy != "act":
        raise words.stop(f"{skill.name} can't be trained further.", words.NOT_COMPATIBLE)
    try:
        new = SKILL.validate_python(_manifest(skill, data, out.name))
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(map(str, first["loc"][1:]))
        raise words.stop(f"The new skill can't be like this. {where}: {first['msg']}", 2) from None
    assert isinstance(new, LearnedSkill)  # noqa: S101 - it says so itself
    weights, why_not = _weights(source, skill, data, yes=yes)
    begins = str(weights) if weights else None
    return Plan(source, new, data, out, skill.model.weights, begins, why_not, steps, device)


def _manifest(skill: LearnedSkill, data: Examples, name: str) -> dict[str, Any]:
    """The old skill's, for this arm and what it has been shown."""
    new = skill.model_dump(mode="json", exclude_unset=True)
    needed = {each["role"]: each for each in new["requires"].get("cameras", [])}
    new.update(name=name, version="0.1.0")
    new["requires"] |= {
        "min_joints": len(data.names) - 1,
        "cameras": [needed.get(role, {"role": role}) for role in data.images],
    }
    new["action"] = {
        "space": "joint",
        "mode": "absolute",
        "rate_hz": data.rate,
        "seconds": skill.action.seconds,
    }
    new["model"] = {
        "runtime": "lerobot",
        "policy": "act",
        "weights": "./weights",
        "joint_units": "degrees",
        "inputs": {
            "images": {role: f"observation.images.{role}" for role in data.images},
            "state": list(data.names),
        },
        "outputs": {"action": list(data.names)},
    }
    new["trained_on"] = {
        "arms": [data.model],
        "episodes": data.episodes,
        "simulated": data.simulated,
    }
    return new


def _weights(
    source: Path, skill: LearnedSkill, data: Examples, *, yes: bool
) -> tuple[Path | None, str]:
    """What to go on from, or why that can't be."""
    policy, joints = skill.model, len(data.names)
    if len(policy.outputs.action) != joints or len(policy.inputs.state) != joints:
        had = len(policy.outputs.action) - 1
        return None, f"it was made for {had} joints, and this arm has {joints - 1}"
    if policy.joint_units != "degrees" or skill.action.mode != "absolute":
        return None, "its numbers mean something else than those in your examples"
    if skill.action.rate_hz != data.rate:
        rates = f"{skill.action.rate_hz:g} times a second, and your examples {data.rate:g} times"
        return None, f"it moves {rates}"
    try:
        folder = learned.weights(source, policy.weights)
    except WorkerFailed:
        if policy.weights.startswith("./"):
            return None, "it has no weights"
        fetching.get(source, skill, yes=yes)
        folder = learned.weights(source, policy.weights)
    try:
        config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        saw = {
            name: tuple(each["shape"][1:])
            for name, each in config["input_features"].items()
            if each["type"] == "VISUAL"
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, "its weights can't be read"
    if saw != {f"observation.images.{role}": size for role, size in data.images.items()}:
        return None, "it saw through other cameras, or pictures of another size"
    return folder, ""


def _trainer(plan: Plan) -> list[str]:
    """LeRobot's command. Nothing in it uploads anything."""
    program = learned.program("lerobot-train")
    if plan.trained.is_dir():
        # The rest is in there, also that nothing gets uploaded.
        config = plan.trained / "train_config.json"
        return [program, f"--config_path={config}", "--resume=true", f"--steps={plan.steps}"]
    command = [
        program,
        *_what_to_train(plan),
        "--dataset.repo_id=local/examples",
        "--policy.push_to_hub=false",
        "--save_checkpoint_to_hub=false",
        f"--output_dir={plan.training}",
        f"--save_freq={math.ceil(plan.steps / CHECKPOINTS)}",
    ]
    return [*command, f"--policy.device={plan.device}"] if plan.device else command


def _what_to_train(plan: Plan) -> list[str]:
    if plan.begins:
        policy = [f"--policy.path={plan.begins}"]
    else:
        # Two seconds foreseen, and one of them done, before it looks again.
        ahead = max(1, round(plan.data.rate))
        policy = ["--policy.type=act", f"--policy.chunk_size={2 * ahead}"]
        policy += [f"--policy.n_action_steps={ahead}"]
    return [
        *policy,
        "--policy.pretrained_backbone_weights=null",  # or it downloads ResNet's
        f"--dataset.root={plan.data.folder}",
        "--dataset.video_backend=pyav",
        "--trackio.enable=false",  # or it sends its log to Hugging Face
        f"--steps={plan.steps}",
        "--batch_size=8",
        "--num_workers=2",  # they only read small pictures, and each takes memory
    ]


def train(plan: Plan, *, yes: bool) -> int:
    """Show the command, and run it after a yes. Then make the skill."""
    if other := _others(plan):
        raise words.stop(
            f"{plan.training} is from a training with {other}. Delete it, or choose another --out.",
            words.WRONG_USAGE,
        )
    if not _is_done(plan):
        _explain(plan)
        if not yes:
            if not (sys.stdin.isatty() and sys.stdout.isatty()):
                typer.echo("Add --yes to run it here.")
                return words.WORKED
            if keys.ask("Run it here and now? [y/N]").strip().lower()[:1] != "y":
                typer.echo("Nothing was started.")
                return words.WORKED
        fetching.for_training(yes=yes)
        code = _start(_trainer(plan))
        if not _is_done(plan):
            again = "The same command goes on from its last checkpoint."
            typer.echo(f"\nThe training isn't finished. {again if plan.trained.is_dir() else ''}")
            return code or words.FAILED
    _make(plan)
    return words.WORKED


def _others(plan: Plan) -> str | None:
    """The examples that a training was begun with, if they aren't these."""
    try:
        text = (plan.trained / "train_config.json").read_text(encoding="utf-8")
    except OSError:
        return None
    root = json.loads(text)["dataset"]["root"]  # none, if it was done in the cloud
    return None if root in (None, str(plan.data.folder)) else str(root)


def _is_done(plan: Plan) -> bool:
    if not (plan.trained / "model.safetensors").is_file():
        return False
    state = plan.trained.with_name("training_state") / "training_step.json"
    if not state.is_file():
        return True  # it was trained elsewhere, and only the model came back
    step = json.loads(state.read_text(encoding="utf-8"))["step"]
    return int(step) >= plan.steps


def _explain(plan: Plan) -> None:
    data, seconds = plan.data, plan.skill.action.seconds
    typer.echo(f"\nThis makes {plan.out}\nfrom {data.text}.")
    typer.echo(_beginning(plan))
    if data.frames / data.rate / data.episodes > seconds:
        typer.echo(
            f"Your examples take longer than the {seconds:g} seconds that the skill gets. Give it "
            "more in the new skill.yaml: `action.seconds`, and `success.timeout_s`."
        )
    slow, fast = (plan.steps / each / 3600 for each in MEASURED)
    typer.echo(
        f"How long {plan.steps:,} steps take depends on your computer. Measured once, on an Apple "
        f"M3 with 10 GPU\ncores and one camera of 320x240: {MEASURED[0]} to {MEASURED[1]} steps a "
        f"second, which would be {fast:.1f} to {slow:.1f} hours.\nWhether so many are enough is a "
        f"guess. It needs up to {CHECKPOINTS * CHECKPOINT:.0f} GB on the disk. Nothing is uploaded."
    )
    typer.echo(f"\n  HF_HUB_OFFLINE=1{_shown(_trainer(plan))[1:]}\n")
    typer.echo("If you run that yourself, run this command again afterwards, to make the skill.")


def _beginning(plan: Plan) -> str:
    if plan.trained.is_dir():
        return f"It goes on from the last checkpoint in {plan.training}."
    if plan.begins:
        return "It goes on from the weights that the skill has."
    return f"It begins from nothing and not from the skill's own weights, because {plan.why_not}."


def in_the_cloud(plan: Plan) -> str:
    # What is only on this computer can't be found there.
    hub, _, commit = plan.old.partition("@")
    there = plan.begins and not hub.startswith("./")
    why_not = plan.why_not or "those are only on this computer"
    plan = replace(plan, begins=hub if there else None, why_not=why_not)
    model = f"YOUR-NAME/{plan.out.name}"
    command = [
        learned.program("lerobot-train"),
        *_what_to_train(plan),
        *([f"--policy.pretrained_revision={commit}"] if there else []),
        f"--dataset.repo_id=YOUR-NAME/{plan.data.folder.name}",
        f"--policy.repo_id={model}",
        "--policy.private=true",
        f"--job.target={CLOUD}",
        f"--job.timeout={CLOUD_HOURS}h",
    ]
    again = [APP_NAME, "finetune", str(plan.source), "--data", str(plan.data.folder)]
    return IN_THE_CLOUD.format(
        app=APP_NAME,
        begins=_beginning(plan),
        price=PRICE,
        hours=CLOUD_HOURS,
        command=_shown(command),
        fetch=_shown([learned.program("hf"), "download", model, "--local-dir", str(plan.trained)]),
        again=_shown([*again, "--out", str(plan.out)]),
    )


def _make(plan: Plan) -> None:
    new = plan.out.with_name(f"{plan.out.name}.new")
    shutil.rmtree(new, ignore_errors=True)
    old = {"weights", library.IGNORED, "README.md", "clip.png", "skill.yaml"}
    # Links stay links, so that nobody's skill can bring files along from elsewhere.
    shutil.copytree(plan.source, new, symlinks=True, ignore=shutil.ignore_patterns(*old, ".*"))
    (new / "weights").mkdir()
    for file in plan.trained.iterdir():
        if file.suffix in (".json", ".safetensors") and file.name != "train_config.json":
            shutil.copy(file, new / "weights")
    # Others get this file too, and they don't need to know the folders of this computer.
    config = new / "weights/config.json"
    says = json.loads(config.read_text(encoding="utf-8")) | {"pretrained_path": None}
    config.write_text(json.dumps(says, indent=4), encoding="utf-8")
    manifest = plan.skill.model_dump(mode="json", exclude_unset=True)
    text = yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True)
    (new / "skill.yaml").write_text(text, encoding="utf-8")
    library.skill(str(new))
    new.replace(plan.out)
    typer.echo(
        f"\nMade {plan.out}, trained on {plan.data.text}.\n"
        "Nobody knows yet how well it works. In simulation, this shows it:\n"
        f"  {APP_NAME} test {shlex.quote(str(plan.out))} --arm {plan.data.model} --sim\n"
        f"LeRobot's own files are still in {plan.training}.\n"
        "They are large, and you can delete them."
    )


# --- Both ---


def _examples(folder: Path) -> Examples:
    try:
        return Examples.of(folder)
    except ValueError as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None


def _yes(is_it: bool) -> str:
    return "true" if is_it else "false"


def _shown(command: list[str]) -> str:
    """To copy into a terminal, with a line for each option."""
    return "  " + shlex.join(command).replace(" --", " \\\n    --")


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
