"""Checks a skill before others get it, and sends skills and results to the public list. Nothing
leaves this computer before someone has seen what, and has agreed."""

import contextlib
import itertools
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path

import typer
from pydantic import ValidationError

from ropaca import APP_NAME, folders, learned, library, matcher, publishing, recorder, vetting
from ropaca.cli import commands, keys, starting, words
from ropaca.library import NotFound
from ropaca.matcher import Level, Trials
from ropaca.protocol import ParamValue
from ropaca.publishing import UPSTREAM, Account, Failed, Publication
from ropaca.recorder import Run
from ropaca.robot import Robot
from ropaca.runtime import run as runtime
from ropaca.runtime.run import Options
from ropaca.runtime.worker import WorkerFailed
from ropaca.schemas import FileError, LearnedSkill, Skill
from ropaca.schemas.registry import Results, Tested
from ropaca.schemas.skill import named

# How many scenes to try until it works in one. This only shows that it runs. `test` counts.
SCENES = 5

NOTHING = "Nothing was uploaded."
AGAIN = "You can run the same command again. It goes on where it stopped."


def validate(folder: str, arm: str | None) -> None:
    with _explained():
        _checked(folder, arm)


def publish(folder: str, arm: str | None) -> None:
    with _explained(), tempfile.TemporaryDirectory(prefix=f"{APP_NAME}-") as place:
        path, skill, files = _checked(folder, arm)
        _needs_a_person("publish")
        typer.echo("\nLooking at what is online already ...")
        new = Publication(Path(place), path, skill, files)
        if new.is_published:
            typer.echo(f"{new.name} {skill.version} is in the list, with exactly these files.")
            return
        typer.echo(_what_goes_online(new))
        _agree()
        address = _upload(lambda: new.upload(typer.echo))
        typer.echo(
            f"\nYour skill is online, and here you see how it goes on:\n\n  {address}\n\n"
            f"Checks run there first. Once it is merged, `{APP_NAME} pull {new.name}` installs it."
        )


def withdraw(name: str, version: str, why: str) -> None:
    with _explained(), tempfile.TemporaryDirectory(prefix=f"{APP_NAME}-") as folder:
        _needs_a_person("withdraw")
        place = Path(folder) / "list"
        me, files = publishing.withdraw(place, name, version, why)
        typer.echo(
            f"\nThis asks {UPSTREAM} on GitHub, in public and as {me.login}, to mark {name} "
            f'{version} as withdrawn:\n\n  "{why}"\n\n'
            "Then nobody gets it any more, and those who have it keep it. Its files stay online. "
            f"If it does harm,\nreport it instead: {publishing.HARM}"
        )
        _agree()
        title = f"Withdraw {name} {version}"
        branch = f"withdraw/{name}/{version}"
        address = _upload(lambda: publishing.propose(place, me, branch, title, why, files))
        typer.echo(f"\nHere you see how it goes on:\n\n  {address}")


def submit(name: str, arm: str | None, *, sim: bool, video: str | None) -> None:
    with _explained(), tempfile.TemporaryDirectory(prefix=f"{APP_NAME}-") as folder:
        path, skill = library.skill(name)
        if name not in library.built_in_skills() and not library.is_shared(name):
            why = "Only for skills that others can get too. Publish it first, and test that one."
            raise words.stop(why, words.WRONG_USAGE)
        robot = library.arm(commands.which(arm))
        model = robot.profile.model
        ours = folders.built_in("profiles") / model / "profile.yaml"
        is_own = not ours.is_file()
        if not is_own and library.arm_fingerprint(Robot.load(ours)) != library.arm_fingerprint(
            robot
        ):
            why = (
                f"{robot.file} calls itself {model}, but it isn't the {model} that comes with "
                f"{APP_NAME}. Others would take these results for that one. Give it another "
                "`model`, and test it again."
            )
            raise words.stop(why, words.WRONG_USAGE)
        runs = _tests(path, skill, robot, simulated=sim)
        if not sim and not video:
            why = "Results from a real arm need a link to a video of the test. Add --video."
            raise words.stop(why, words.WRONG_USAGE)
        try:
            tests = [_test(each, video) for each in runs]
        except ValidationError as error:
            what = error.errors()[0]
            why = f"These results can't be sent. {what['loc'][0]}: {what['msg']}."
            if what["loc"][0] == "video":
                why = "The address of the video has to begin with https://"
            raise words.stop(why, words.WRONG_USAGE) from None
        _needs_a_person("submit")

        def results(me: Account) -> Results:
            return Results(
                schema_version=1,
                skill=skill.name,
                version=skill.version,
                skill_hash=runs[0][0].skill_hash,
                arm=f"{me.author}/{model}" if is_own else model,
                simulated=sim,
                submitter=me.author,
                submitter_id=me.id,
                tests=tests,
            )

        place = Path(folder) / "list"
        try:
            me, found = publishing.add_to_results(place, results, robot)
        except (OSError, ValueError) as error:
            raise words.stop(str(error), words.WRONG_USAGE) from None
        text = publishing.written(found)
        total = Trials(sum(t.successes for t in found.tests), sum(t.trials for t in found.tests))
        kind = "simulated" if sim else "real"
        typer.echo(
            f"\n{skill.name} {skill.version} on {'a simulated' if sim else 'a real'} "
            f"{robot.profile.display_name}: {total}\n\n"
            f"This goes to {UPSTREAM} on GitHub, in public and as {me.login}. It is all of it, "
            f"without any pictures:\n\n  registry/{found.place}\n\n"
            + "\n".join(f"    {line}" for line in text.splitlines())
            + (_own_arm(place, found.own_arm, robot) if found.own_arm else "")
            + "\n\nIt will be called community reported, because nobody can check it. It never "
            "makes an arm Verified."
        )
        _agree()
        title = f"Results: {skill.name} {skill.version} on {model}, {kind}"
        about = f"Community reported: {total}\n\nMade by `{APP_NAME} submit`."
        branch = f"results/{skill.name}/{skill.version}/{model}-{kind}"
        files = {found.place: text}
        address = _upload(lambda: publishing.propose(place, me, branch, title, about, files))
        typer.echo(f"\nHere you see how it goes on:\n\n  {address}")


def _checked(folder: str, arm: str | None) -> tuple[Path, Skill, dict[str, bytes]]:
    """A folder that has passed all checks, also in simulation. Nothing goes online here."""
    if library.is_shared(folder) or not library.is_path(folder):
        folder = f"./{folder}"
    path, skill = library.skill(folder)
    model = vetting.weights_in(path, skill)
    files = vetting.files_in(path, without=model)
    vetting.check(path, files)
    if model:
        vetting.check_weights(model)
    size = sum(map(len, files.values()))
    typer.echo(f"{skill.name} {skill.version}, {len(files)} files, {_size(size)}")
    typer.echo(
        "Its files are in order, and no passwords, keys or names of home folders were found."
    )
    typer.echo(_try(path, skill, arm, folder))
    return path, skill, files


def _try(folder: Path, skill: Skill, arm: str | None, said: str) -> str:
    """Run it in simulation, and say what that showed. Stops if it doesn't work at all."""
    if not skill.simulation.supported:
        return "It wasn't run, because it says that it can't be simulated."
    if isinstance(skill, LearnedSkill):
        try:
            learned.python()
            learned.weights(folder, skill.model.weights)
        except WorkerFailed:
            return (
                "It wasn't run, because LeRobot or its model isn't on this computer. "
                f"`{APP_NAME} test {said} --sim` gets them."
            )
    params = _options(skill)
    for name in [arm] if arm else dict.fromkeys([commands.USUAL, *library.arms()]):
        robot = library.arm(library.arm_name(name))
        checks = matcher.compare(skill, runtime.planner_for(robot, skill))
        if matcher.level(checks, Trials(0, 0)) is not Level.NOT_COMPATIBLE:
            break
    else:
        which = arm or "any arm that this computer knows"
        raise words.stop(
            f"{skill.name} doesn't suit {which}, so nobody could run it.", words.FAILED
        )
    shown = " ".join(f'--{key.replace("_", "-")} "{value}"' for key, value in params.items())
    typer.echo(f"Running it on a simulated {robot.profile.display_name} {shown}".rstrip() + " ...")
    with commands.stoppable() as stop:
        for seed in range(SCENES):
            ended = runtime.simulate(name, robot, folder, skill, params, Options(seed), stop=stop)
            if stop.is_set():
                raise words.stop("You stopped it.", words.STOPPED)
            if ended.result and ended.result.success:
                return (
                    f"It worked in scene {seed + 1}. That only shows that it runs. "
                    f"`{APP_NAME} test {said} --sim{starting.needed(skill)}` counts how often it "
                    "works."
                )
            typer.echo(f"  Scene {seed + 1}: {words.ending(ended)}")
            if ended.trace:
                break
    raise words.stop("So it doesn't work, not even in simulation. Correct that.", words.FAILED)


def _options(skill: Skill) -> dict[str, ParamValue]:
    """Values for all options, also if nobody is there to choose any."""
    things = {name.strip("{}") for name in named(skill.success) if name.startswith("{")}
    chosen: dict[str, ParamValue] = {}
    for key, param in skill.params.items():
        value = param.default
        if param.choices and value is None:
            value = param.choices[0]
        elif param.type in ("number", "integer") and value is None:
            value = next((each for each in (param.min, param.max) if each is not None), 1)
            value = int(value) if param.type == "integer" else float(value)
        elif param.type == "boolean" and value is None:
            value = False
        elif value is None and key in things:
            value = "red cube"
        if value is None:
            raise words.stop(
                f"Nobody can try the skill without knowing what to write for `{key}`. In "
                "skill.yaml, give it a `default` or `choices`.",
                words.FAILED,
            )
        chosen[key] = value
    return chosen


def _what_goes_online(new: Publication) -> str:
    files = [f"    {each}" for each in new.changes] or ["    nothing, all files are there already"]
    lines = [
        "",
        f"  Skill  {new.name} {new.skill.version}, license {new.skill.license}",
        f"  Code   {new.source}" + (", a new public repository" if new.is_new else ""),
        *files,
    ]
    if new.model:
        lines.append(f"  Model  {new.model.address}, in public")
        if new.model.commit:
            lines.append("    nothing, it is there already")
        else:
            sizes = {name: path.stat().st_size for name, path in new.model.files.items()}
            lines += [f"    {name}, {_size(size)}" for name, size in sizes.items()]
        lines.append("    The skill.yaml online names this place. Yours stays as it is.")
    lines += [
        f"  List   a pull request to {UPSTREAM}, from a copy of it in your account",
        f"    new: registry/skills/{new.name}/{new.skill.version}.yaml",
        "    changed: registry/index.json",
        "",
        "Everyone can see and copy all of this, and what others have copied can't be taken back. A "
        "published version\nnever changes. You can only withdraw it.",
        f"You appear as {new.me.login}, with GitHub's address {new.me.address}.",
    ]
    if new.alike:
        lines.append(
            f"The name is like {' or '.join(new.alike[:3])}, so a maintainer has to look at it, "
            "and may say no."
        )
    return "\n".join([*lines, ""])


def _own_arm(place: Path, where: str, robot: Robot) -> str:
    """What else goes online if the arm is someone's own."""
    there = place / "registry" / where / "profile"
    files = sorted(file for file in there.rglob("*") if file.is_file())
    profile = robot.profile
    return "\n".join(
        [
            "\n\nAnd the arm that you tested, so that others can see what it is. It is shown apart "
            f"from those that come with {APP_NAME}.\n\n  registry/{where}/profile\n",
            *(f"    {each.relative_to(there)}  {_size(each.stat().st_size)}" for each in files),
            f"\n  Its name for people: {profile.display_name}",
            f"  Its author: {profile.author}",
            f"  Its license, which says what others may do with it: {profile.license}",
            f"\nThese are copies of what is in {robot.file.parent}. Look at them first, and only "
            "send what you may share.",
        ]
    )


def _tests(folder: Path, skill: Skill, robot: Robot, *, simulated: bool) -> list[list[Run]]:
    """All tests of exactly these files on exactly this arm, also the bad ones. The oldest first."""
    now, major = library.fingerprint(folder), str(robot.profile.major_version)
    profile = library.arm_fingerprint(robot)
    runs = [
        run
        for run in reversed(list(recorder.newest()))
        if run.test
        and (run.skill, run.skill_version) == (skill.name, skill.version)
        and (run.arm_model, run.profile_version.split(".")[0]) == (robot.profile.model, major)
    ]
    found = [
        list(group)
        for _, group in itertools.groupby(
            (
                run
                for run in runs
                if run.skill_hash == now
                and run.profile_hash == profile
                and run.simulated == simulated
                and not run.true_positions  # that is no measure of the skill
            ),
            key=lambda run: run.test,
        )
    ]
    if any(not run.invalid for run in itertools.chain.from_iterable(found)):
        return found
    how = " --sim" if simulated else ""
    why = f"There are no tests of {skill.name} {skill.version} on this arm to send."
    if any(run.simulated != simulated for run in runs):
        why += f" There are {'real' if simulated else 'simulated'} ones."
        why += " Leave out --sim to send those." if simulated else " Add --sim to send those."
    elif any(run.skill_hash == now and run.profile_hash != profile for run in runs):
        why += (
            f" Those that are there had other files for the arm, or are from before {APP_NAME} "
            "wrote that down."
        )
    raise words.stop(f"{why} `{APP_NAME} test {skill.name}{how}` makes some.", words.WRONG_USAGE)


def _test(runs: list[Run], video: str | None) -> Tested:
    first, valid = runs[0], [run for run in runs if not run.invalid]
    failed = [run for run in valid if not (run.result and run.result.success)]
    assert first.test  # noqa: S101
    return Tested(
        began=first.test,
        ropaca=first.ropaca,
        profile_version=first.profile_version,
        profile_hash=first.profile_hash,
        params=dict(first.params),
        trials=len(valid),
        successes=len(valid) - len(failed),
        failures=Counter((run.result and run.result.code) or "other" for run in failed),
        invalid=len(runs) - len(valid),
        judged_by_person=sum(run.judged_by_person for run in valid),
        video=video,
    )


def _needs_a_person(command: str) -> None:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        why = f"Someone has to look at what goes online, and agree. So `{APP_NAME} {command}` only"
        raise words.stop(f"{why} works in a terminal. {NOTHING}", words.WRONG_USAGE)


def _agree() -> None:
    if keys.ask("Upload that? [y/N]").strip().lower() not in ("y", "yes"):
        raise words.stop(NOTHING, words.STOPPED)


def _upload(work: Callable[[], str]) -> str:
    try:
        return work()
    except KeyboardInterrupt:
        raise words.stop(f"\nYou stopped it halfway. {AGAIN}", words.STOPPED) from None
    except (Failed, FileError, OSError) as error:
        raise words.stop(f"{error}\n\nIt stopped halfway. {AGAIN}", words.NETWORK) from None


def _size(size: int) -> str:
    return f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{size / 1e3:.1f} KB"


@contextlib.contextmanager
def _explained() -> Iterator[None]:
    """Everything that goes wrong before the upload."""
    try:
        yield
    except (NotFound, FileError) as error:
        raise words.not_there(error) from None
    except Failed as error:
        raise words.stop(f"{error}\n{NOTHING}", words.NETWORK) from None
    except OSError as error:
        raise words.stop(f"{error}\n{NOTHING}", words.FAILED) from None
    except KeyboardInterrupt:
        raise words.stop(f"\nYou stopped it. {NOTHING}", words.STOPPED) from None
