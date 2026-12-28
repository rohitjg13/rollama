"""The command line. Nothing heavy is imported at the top, so that `--help` stays quick."""

import io
import os
import sys
from pathlib import Path
from typing import Annotated, Any, Literal

import typer
from typer.core import TyperCommand, TyperGroup

from ropaca import APP_NAME, __version__

ROADMAP = f"https://github.com/rohitjg13/{APP_NAME}/blob/main/ROADMAP.md"


# All other commands take these over from the first one.
HELP = {"help_option_names": ["--help", "-h"]}


class PerSkill(TyperGroup):
    """A command that has a subcommand for every skill, with the options from its manifest."""

    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        if args and args[0].startswith("-") and args[0] not in HELP["help_option_names"]:
            typer.echo(f"The skill's name comes first, and then {args[0]}.", err=True)
            raise typer.Exit(2)
        return super().parse_args(ctx, args)

    def list_commands(self, ctx: Any) -> list[str]:
        from ropaca import library

        return library.usable_skills()

    def get_command(self, ctx: Any, cmd_name: str) -> Any:
        from ropaca.cli import per_skill

        return per_skill.command(str(self.name), cmd_name, completing=ctx.resilient_parsing)


class OneSkill(TyperCommand):
    """`ropaca run pick-cube`, with an answer for `--object red cube` and for `--sim true`."""

    allow_extra_args = True

    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        rest = super().parse_args(ctx, args)
        if ctx.args and not ctx.resilient_parsing:
            typer.echo(
                f"`{' '.join(ctx.args)}` doesn't belong to any option. Put words that belong "
                'together in quotes, as in --object "red cube". Options such as --sim stand alone.',
                err=True,
            )
            raise typer.Exit(2)
        return rest


app = typer.Typer(
    name=APP_NAME,
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    context_settings=HELP,
)
making = typer.Typer(no_args_is_help=True)
describing = typer.Typer(no_args_is_help=True)
for _where, _name, _help in (
    (app, "run", "Run a skill."),
    (app, "test", "Run a skill many times, and count how often it works."),
    (making, "scene", "Show the scenes that a skill is tested in, and agree to them."),
):
    _where.add_typer(
        typer.Typer(cls=PerSkill, no_args_is_help=True, subcommand_metavar="SKILL [OPTIONS]"),
        name=_name,
        help=f"{_help} Your own is a folder, such as ./my-skill. SKILL --help shows its options.",
        short_help=_help,
    )
app.add_typer(making, name="skill", help="Make your own skills.")
app.add_typer(describing, name="profile", help="Share the description of an arm.")

Arm = Annotated[
    str | None,
    typer.Option(
        envvar=f"{APP_NAME.upper()}_ARM",
        help="The arm to use: its name, or a profile's folder. Without this, the arm that you "
        "set up, or else a simulated SO-101.",
        show_default=False,
    ),
]
Json = Annotated[bool, typer.Option("--json", help="Print the result as JSON.")]
Paper = Literal["a4", "letter"]
Sim = Annotated[bool, typer.Option("--sim", help="Use a simulated arm.")]
Yes = Annotated[
    bool,
    typer.Option(
        "--yes", help="Download what a learned skill needs without asking. An arm still asks."
    ),
]
Device = Annotated[
    Literal["cuda", "mps", "cpu"] | None,
    typer.Option(
        help="What runs the model: an NVIDIA GPU, an Apple GPU or the processor. The fastest one "
        "that is there if left out.",
        show_default=False,
    ),
]
Headless = Annotated[bool, typer.Option("--headless", help="Don't open the live view.")]


Folder = Annotated[str, typer.Argument(help="The skill's folder, such as ./my-skill.")]
Virtual = Annotated[
    str | None,
    typer.Option(
        "--arm",
        help="Which arm to simulate. The first one that suits the skill if left out.",
        show_default=False,
    ),
]


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"{APP_NAME} {__version__}")
        raise typer.Exit


@making.command("new")
def new_skill(
    name: Annotated[str, typer.Argument(help="What to call it, such as draw-a-star.")],
    source: Annotated[
        str | None,
        typer.Option("--from", metavar="SKILL", help="Start with a copy of this skill."),
    ] = None,
) -> None:
    """Make a skill of your own here. It already runs, and you change it from there."""
    from ropaca.cli import commands

    commands.new_skill(name, source)


@making.command("validate")
def validate_skill(folder: Folder, arm: Virtual = None) -> None:
    """Check whether a skill can be shared, and try it in simulation. Nothing is uploaded."""
    from ropaca.cli import publishing

    publishing.validate(folder, arm)


@describing.command("validate")
def validate_profile(
    arm: Annotated[str, typer.Argument(help="The path of its folder, or its name.")],
) -> None:
    """Look for mistakes in the description of an arm. Nothing moves."""
    from ropaca.cli import commands

    commands.validate_profile(arm)


@describing.command("export")
def export_profile(
    arm: Arm = None,
    author: Annotated[
        str | None,
        typer.Option(help="Who made this arm. Everyone who gets the folder can read it."),
    ] = None,
) -> None:
    """Copy the description of your arm to a folder here, for others who have the same arm."""
    from ropaca.cli import commands

    commands.export_profile(arm, author)


@describing.command("import")
def import_profile(
    folder: Annotated[str, typer.Argument(help="Its path, such as ./tin-man.")],
) -> None:
    """Add an arm that someone else has described."""
    from ropaca.cli import commands

    commands.import_profile(folder)


@app.callback()
def root(
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_print_version, is_eager=True, help="Show the version and exit."
        ),
    ] = False,
) -> None:
    """Run any robot skill with one command."""


@app.command()
def demo(arm: Arm = None, headless: Headless = False) -> None:
    """Watch a simulated arm do a few things. It needs no robot."""
    from ropaca.cli import commands

    commands.demo(arm, headless=headless)


@app.command("list")
def list_skills(arm: Arm = None, json: Json = False) -> None:
    """List the skills, and whether they suit your arm."""
    from ropaca.cli import commands

    commands.list_skills(arm, json=json)


@app.command()
def check(
    skill: Annotated[str, typer.Argument(help="A skill's name, or the path of its folder.")],
    arm: Arm = None,
    json: Json = False,
) -> None:
    """Check whether a skill suits your arm. Nothing moves."""
    from ropaca.cli import commands

    commands.check(skill, arm, json=json)


@app.command()
def show(
    skill: Annotated[
        str, typer.Argument(help="A skill's name, such as priya/fold-towel, or its folder.")
    ],
    json: Json = False,
) -> None:
    """Say what a skill does, what it needs and who made it. Installs nothing."""
    from ropaca.cli import showing

    showing.show(skill, json=json)


@app.command()
def search(
    wanted: Annotated[
        list[str] | None, typer.Argument(metavar="[WORDS]", help="All if left out.")
    ] = None,
    arm: Annotated[
        str | None, typer.Option(help="Also say which ones suit this arm, such as so101.")
    ] = None,
    json: Json = False,
) -> None:
    """Find skills that others share."""
    from ropaca.cli import pulling

    pulling.search(wanted or [], arm, json=json)


Shared = Annotated[str, typer.Argument(help="Its author and its name, such as priya/fold-towel.")]


@app.command()
def pull(
    skill: Shared,
    yes: Annotated[
        bool,
        typer.Option(
            "--yes",
            help="Install it without asking. Its code can then do all that you can do here.",
        ),
    ] = False,
) -> None:
    """Install a skill that someone else shares. Asks first whether you trust them."""
    from ropaca.cli import pulling

    pulling.pull(skill, yes=yes)


@app.command()
def update(
    skill: Annotated[str | None, typer.Argument(help="Only this one. All if left out.")] = None,
) -> None:
    """Get newer versions of installed skills. Asks before each, as their code is new."""
    from ropaca.cli import pulling

    pulling.update(skill)


@app.command("rm")
def remove(skill: Shared) -> None:
    """Remove an installed skill."""
    from ropaca.cli import pulling

    pulling.remove(skill)


@app.command()
def publish(folder: Folder, arm: Virtual = None) -> None:
    """Put a skill of yours on GitHub, and ask for a place in the public list. Asks you first."""
    from ropaca.cli import publishing

    publishing.publish(folder, arm)


@app.command()
def withdraw(
    skill: Shared,
    version: Annotated[str, typer.Argument(help="Such as 1.0.0.")],
    why: Annotated[str, typer.Argument(help="Everyone can read this.")],
) -> None:
    """Ask people not to install a version of your skill any more. Asks you first."""
    from ropaca.cli import publishing

    publishing.withdraw(skill, version, why)


@app.command()
def submit(
    skill: Annotated[str, typer.Argument(help="Its name in the public list.")],
    arm: Arm = None,
    sim: Annotated[bool, typer.Option("--sim", help="Send the simulated tests.")] = False,
    video: Annotated[
        str | None, typer.Option(help="The address of a video of the test, for a real arm.")
    ] = None,
) -> None:
    """Send what `ropaca test` has recorded to the public list. Asks you first."""
    from ropaca.cli import publishing

    publishing.submit(skill, arm, sim=sim, video=video)


@app.command()
def logs(
    run: Annotated[int | None, typer.Argument(help="The number of one run, to explain it.")] = None,
    count: Annotated[int, typer.Option("--count", "-n", min=1, help="How many to list.")] = 20,
    invalid: Annotated[
        str | None,
        typer.Option(metavar="WHY", help="Mark this run as one that doesn't count, and say why."),
    ] = None,
    json: Json = False,
) -> None:
    """List what has been run, or explain one run."""
    from ropaca.cli import commands

    commands.logs(run, count, invalid, json=json)


@app.command()
def report(
    run: Annotated[
        int, typer.Argument(help=f"The number of the run. `{APP_NAME} logs` lists them.")
    ],
    out: Annotated[Path | None, typer.Option(help="The file to write.", show_default=False)] = None,
) -> None:
    """Write a file about a run for a bug report, without your name in it. Sends nothing."""
    from ropaca.cli import reporting

    reporting.report(run, out)


@app.command()
def replay(
    run: Annotated[
        int, typer.Argument(help=f"The number of the run. `{APP_NAME} logs` lists them.")
    ],
    headless: Headless = False,
    picture: Annotated[
        Path | None, typer.Option(help="Write a picture of the end of it to this PNG file.")
    ] = None,
    clip: Annotated[
        Path | None,
        typer.Option(help="Write all of it to this PNG file, which moves in a browser."),
    ] = None,
) -> None:
    """Watch a run again, in simulation."""
    from ropaca.cli import commands

    commands.replay(run, headless=headless, picture=picture, clip=clip)


@app.command()
def setup(
    arm: Arm = None,
    port: Annotated[
        str | None, typer.Option(help="Where the arm is plugged in, if that isn't found.")
    ] = None,
) -> None:
    """Set up a real arm, step by step. For a homemade one: --arm homemade"""
    from ropaca.cli import commands

    commands.setup(arm, port=port)


@app.command()
def flash(
    port: Annotated[
        str | None, typer.Option(help="Where the board is plugged in, if that isn't found.")
    ] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Don't ask before replacing its program.")] = (
        False
    ),
) -> None:
    """Put our program on the board of a homemade arm. Nothing moves."""
    from ropaca.cli import commands

    commands.flash(port, yes=yes)


@app.command()
def calibrate(
    camera: Annotated[str, typer.Argument(help="Its role.")] = "front",
    sheet: Annotated[
        Paper | None, typer.Option("--print", help="Only make the sheet to print, for this paper.")
    ] = None,
) -> None:
    """Show a real arm's camera where it stands."""
    from ropaca.cli import commands

    commands.calibrate(camera, sheet=sheet)


@app.command()
def doctor(
    config: Annotated[
        bool, typer.Option("--config", help="Show every setting, and where it comes from.")
    ] = False,
    json: Json = False,
) -> None:
    """Check your computer and your arm. Nothing moves."""
    from ropaca.cli import commands

    commands.settings(json=json) if config else commands.doctor(json=json)


@app.command()
def control(arm: Arm = None, sim: Sim = False, headless: Headless = False) -> None:
    """Move an arm with the keyboard."""
    from ropaca.cli import commands

    commands.control(arm, sim=sim, headless=headless)


@app.command()
def record(
    task: Annotated[
        str, typer.Argument(help='What the arm shall learn, in words: "Pick up the red cube".')
    ],
    out: Annotated[
        Path,
        typer.Option(help="The folder for the examples. If it has some already, more are added."),
    ],
    leader: Annotated[
        str | None,
        typer.Option(
            metavar="PORT",
            help="Move the arm with an SO-101 leader arm that is plugged in here. Without this, "
            "you use the keyboard. Gamepads don't work yet.",
        ),
    ] = None,
    episodes: Annotated[int, typer.Option(min=1, help="How many examples to record now.")] = 50,
    seconds: Annotated[
        float, typer.Option(min=1, help="The longest that one of them may take.")
    ] = 30,
    fps: Annotated[
        int,
        typer.Option(
            min=1, max=50, help="Pictures a second. To train a skill further, use its `rate_hz`."
        ),
    ] = 10,
    speed: Annotated[
        float, typer.Option(min=0.01, max=1, help="A share of the arm's full speed.")
    ] = 0.25,
    arm: Arm = None,
    sim: Sim = False,
    headless: Headless = False,
    yes: Annotated[
        bool, typer.Option("--yes", help="Download what is missing without asking.")
    ] = False,
) -> None:
    """Record examples that a neural network can learn from. They stay on this computer.

    You move the arm, and LeRobot records it. A real arm asks first.
    """
    from ropaca.cli import commands

    commands.record(
        arm, task, out, leader, episodes, seconds, fps, speed, sim=sim, headless=headless, yes=yes
    )


@app.command()
def finetune(
    skill: Annotated[
        str, typer.Argument(help="A learned skill: its name, or the path of its folder.")
    ],
    data: Annotated[Path, typer.Option(help=f"The examples, from `{APP_NAME} record`.")],
    out: Annotated[
        Path | None,
        typer.Option(help="The folder for the new skill. Without this, it is named for the arm."),
    ] = None,
    steps: Annotated[
        int | None,
        typer.Option(min=1, help="How long to train. A guess if left out.", show_default=False),
    ] = None,
    device: Device = None,
    cloud: Annotated[
        bool,
        typer.Option(
            "--cloud",
            help="Only show how to do it on a rented computer, which costs money. Nothing starts.",
        ),
    ] = False,
    arm: Arm = None,
    yes: Annotated[
        bool, typer.Option("--yes", help="Download what is missing and train, without asking.")
    ] = False,
) -> None:
    """Train a learned skill on your own examples. This makes a new skill, and shows the command."""
    from ropaca.cli import commands

    commands.finetune(skill, data, out, steps, device, arm, cloud=cloud, yes=yes)


@app.command()
def ros(
    arm: Arm = None,
    sim: Sim = False,
    headless: Headless = False,
    allow_moves: Annotated[
        bool,
        typer.Option("--allow-moves", help="Let every program in the ROS network move the arm."),
    ] = False,
    speed: Annotated[
        float, typer.Option(min=0.01, max=1, help="A share of the arm's full speed.")
    ] = 0.25,
) -> None:
    """Let programs in ROS 2 see an arm, and move it if you allow that. Needs our bridge."""
    from ropaca.cli import commands

    commands.ros(arm, sim=sim, headless=headless, allow_moves=allow_moves, speed=speed)


@app.command()
def stop(
    release: Annotated[
        bool, typer.Option("--release", help="Also switch the motors off. The arm goes limp.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Don't wait until you hold the arm.")] = False,
) -> None:
    """Stop a real arm that another terminal is moving."""
    from ropaca.cli import commands

    commands.stop(release=release, yes=yes)


def main() -> None:
    # Or else every Python that this starts would first look for its packages in the folder that
    # someone happens to be in, and run what it finds there.
    os.environ["PYTHONSAFEPATH"] = "1"
    if sys.platform == "win32":
        # Into a file or a pipe, Python writes in an old alphabet there, and fails at other letters.
        for stream in (sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(encoding="utf-8")
    app()
