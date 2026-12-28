"""`ropaca report`: one run as a file for a bug report. It is only written, and never sent."""

import getpass
import platform
import re
from pathlib import Path

import typer

from ropaca import APP_NAME, __version__, recorder, vetting
from ropaca.cli import commands, words
from ropaca.recorder import Run

ISSUES = f"https://github.com/rohitjg13/{APP_NAME}/issues/new?template=bug.yml"

# What `ropaca logs` tells already, and what only says something on this computer.
TOLD = {
    "id", "started", "skill", "skill_version", "arm", "arm_name", "params", "events", "result",
    "trace", "invalid", "objects", "calibration", "test", "final", "schema_version", "ropaca",
}  # fmt: skip

# Of a path, only the last name says something about the mistake.
QUOTED = re.compile(r"""(["'`])[^"'`\n]*[/\\]([^"'`/\\\n]+)\1""")
PATH = re.compile(r"""(?<![\w:/.])(?:~?/|[A-Za-z]:\\)[^\s"'`<>|]*[/\\]([^\s"'`/\\]+)""")
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Many USB devices have their serial number in the name of their port.
PORT = re.compile(r"\b((?:tty|cu)\.\w*?(?:usbmodem|usbserial|SLAB_USBtoUART)|usb-)[\w.:-]*")


def report(number: int, out: Path | None) -> None:
    try:
        run = recorder.load(number)
    except recorder.Unreadable as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None
    text = anonymous(_written(run))
    out = out or Path(f"{APP_NAME}-report-{number}.md")
    typer.echo(text)
    try:
        with out.open("x", encoding="utf-8") as file:
            file.write(text)
    except OSError as error:
        why = "It is there already" if isinstance(error, FileExistsError) else error.strerror
        raise words.stop(f"{out} can't be written. {why}.", words.WRONG_USAGE) from None
    typer.echo(
        f"All of that is in {out} now, and nothing has been sent. Read it once more, take out what "
        f"nobody else should see, and put the rest into {ISSUES}"
    )


def _written(run: Run) -> str:
    more = run.model_dump(mode="json", exclude=TOLD)
    objects = [f"- {each.model_dump_json(exclude_defaults=True)}" for each in run.objects]
    return "\n".join(
        [
            f"# Run {run.id} of {run.skill}",
            "",
            f"{APP_NAME} {run.ropaca} ran it, and {__version__} wrote this, with Python "
            f"{platform.python_version()} on {platform.system()} {platform.release()} "
            f"({platform.machine()}).",
            "",
            "```text",
            re.sub(r"\x1b\[\d*m", "", commands.explain(run)),  # colours
            "```",
            "",
            *(f"- {name}: {value}" for name, value in more.items()),
            *(
                ["", "What was on the table, as the simulation has it:", "", *objects]
                * bool(objects)
            ),
            "",
        ]
    )


def anonymous(text: str) -> str:
    """Without what says who someone is. It can't know everything, so people have to read it."""
    text = QUOTED.sub(r"\1…/\2\1", text)
    text = PATH.sub(r"…/\1", text)
    text = PORT.sub(r"\1…", ADDRESS.sub("(address)", text))
    for shape in vetting.SECRETS.values():
        text = re.sub(shape.decode(), "(secret)", text)
    names = {getpass.getuser(): "(user)", platform.node().split(".")[0]: "(computer)"}
    for name, instead in names.items():
        if len(name) > 2:
            text = re.sub(rf"(?i)(?<!\w){re.escape(name)}(?!\w)", instead, text)
    return text
