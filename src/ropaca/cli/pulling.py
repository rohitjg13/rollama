"""Finds and installs skills that others share, and asks first. Nothing here runs any of them."""

import contextlib
import difflib
import sys
from collections.abc import Iterator

import typer

from ropaca import APP_NAME, installing, library, registry
from ropaca.cli import fetching, keys, words
from ropaca.library import NotFound
from ropaca.schemas import FileError
from ropaca.schemas.registry import Index, Published

RISK = (
    "This code runs with your permissions. We haven't checked that it is safe. It can read, change "
    f"and\ndelete your files, use the network, and move an arm past all of {APP_NAME}'s limits. "
    "Look at it first."
)
NO_RESULTS = "The list has no results from real arms, so take it as untested on hardware."
UNTOUCHED = "Nothing was changed."


def search(wanted: list[str], *, json: bool) -> None:
    with _explained():
        index = _index()
    names = sorted({each.name for each in index.skills})
    shared = [entry for name in names if (entry := index.newest(name))]
    here = {entry.name: entry.version for entry in library.entries()}
    found = [
        {
            "name": each.name,
            "version": each.version,
            "description": each.description,
            "kind": each.kind,
            "tags": each.tags,
            "installed": here.get(each.name) if shares else each.version,
            "built_in": not shares,
        }
        for shares, group in (
            (False, [library.skill(name)[1] for name in library.built_in_skills()]),
            (True, shared),
        )
        for each in group
        if all(
            word.lower() in " ".join([each.name, each.description, *each.tags]).lower()
            for word in wanted
        )
    ]
    if json:
        import json as writer

        typer.echo(writer.dumps(found, indent=1))
        return
    if not found:
        typer.echo("There is no such skill.")
        return
    width = max(len(str(each["name"])) for each in found)
    for each in found:
        state = "built in" if each["built_in"] else each["version"]
        state = f"{state}, installed" if each["name"] in here else state
        typer.echo(f"  {each['name']:<{width}}  {each['description']} ({state})")
    if not all(each["built_in"] for each in found):
        typer.echo(
            f"\nThose with an author's name are programs by people we don't know. {NO_RESULTS}\n"
            f"`{APP_NAME} pull` shows who made one, and asks before it installs anything."
        )


def pull(name: str, *, yes: bool = False) -> None:
    with _explained():
        if name in library.built_in_skills():
            typer.echo(f"{name} comes with {APP_NAME}, so it is here already.")
            return
        if not library.is_shared(name):
            why = f"`{name}` can't be the name of a shared skill. They look like priya/fold-towel."
            raise words.stop(why, words.WRONG_USAGE)
        _get(_index(), name, yes=yes)
        folder, skill = library.skill(name)
        # What a learned skill needs besides, so that it works without a connection from now on.
        fetching.get(folder, skill, yes=yes)


def update(name: str | None) -> None:
    with _explained():
        if name is not None:
            _needs_to_be_installed(name)
        chosen = [name] if name else [each for each in library.skills() if library.is_shared(each)]
        if not chosen:
            typer.echo(f"No skills are installed besides those that come with {APP_NAME}.")
            return
        index, code = _index(), words.WORKED
        for each in chosen:
            try:
                _get(index, each, yes=False)
            except typer.Exit as stopped:  # it has said why, and the others can still go on
                code = max(code, stopped.exit_code)
    raise typer.Exit(code)


def remove(name: str) -> None:
    with _explained():
        _needs_to_be_installed(name)
        installing.remove(name)
    typer.echo(f"Removed {name}. The records of its runs are still in `{APP_NAME} logs`.")


def _needs_to_be_installed(name: str) -> None:
    if name in library.built_in_skills():
        raise words.stop(f"{name} comes with {APP_NAME}, and stays as it is.", words.WRONG_USAGE)
    if not library.is_shared(name):
        library.skill(name)  # says what is wrong with the name
        raise words.stop("That is a folder of your own.", words.WRONG_USAGE)
    if not library.receipt(name).is_file():
        library.entry(name)


def _get(index: Index, name: str, *, yes: bool) -> None:
    """The version that people should have now, unless it is here."""
    new, before = index.newest(name), None
    with contextlib.suppress(NotFound):
        before = library.entry(name)
    if before and (why := _other_account(before, index)):
        raise words.stop(why, words.NETWORK)
    usable = before is not None and index.why_revoked(name, before.version) is None
    if before and usable and library.is_whole(before):
        published = {each.version: each for each in index.versions(name)}.get(before.version)
        if published and (published.sha256, published.commit) != (before.sha256, before.commit):
            raise words.stop(
                f"{name} {before.version} has other files in the list than it had before, and a "
                f"published version never changes. So something is wrong there. {UNTOUCHED}",
                words.NETWORK,
            )
        if new is None or new.number <= before.number:
            typer.echo(f"{name} {before.version} is installed, and there is nothing newer.")
            if published and published.withdrawn:
                typer.echo(f"Its author has withdrawn this version: {published.withdrawn}")
            return
    if new is None:
        raise words.stop(_why_not(index, name), words.NETWORK)
    for other in library.entries():
        if other.author == new.author and (why := _other_account(other, index)):
            raise words.stop(why, words.NETWORK)
    typer.echo(_about(index, new, before), err=True)
    if not yes:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise words.stop(
                f"Someone has to agree to that. Run `{APP_NAME} pull {name}` in a terminal, or add "
                "--yes to it.",
                words.WRONG_USAGE,
            )
        if keys.ask(f"Do you trust {new.author}? [y/N]").strip().lower() not in ("y", "yes"):
            raise words.stop(UNTOUCHED, words.STOPPED)
    try:
        installing.install(new)
    except installing.Unsafe as error:
        raise words.stop(f"{name} was refused. {error} {UNTOUCHED}", words.NETWORK) from None
    except FileError as error:
        raise words.stop(f"{name} was refused.\n{error}\n{UNTOUCHED}", words.NETWORK) from None
    except OSError as error:
        why = f"{name} couldn't be installed. {error}. {UNTOUCHED}"
        raise words.stop(why, words.NETWORK) from None
    typer.echo(
        f"Installed {name} {new.version}. `{APP_NAME} check {name}` says whether it suits your "
        f"arm, and\n`{APP_NAME} run {name} --sim` tries it in simulation."
    )


def _other_account(known: Published, index: Index) -> str | None:
    """The number of an account stays the same, and its name can get a new owner."""
    if all(
        each.publisher_id == known.publisher_id
        for each in index.skills
        if each.author == known.author
    ):
        return None
    return (
        f"The name {known.author} belongs to another account on GitHub now than when you installed "
        f"{known.name}. {UNTOUCHED} If you know that this is right, remove {known.name} first."
    )


def _why_not(index: Index, name: str) -> str:
    versions = index.versions(name)
    if not versions:
        close = difflib.get_close_matches(name, {each.name for each in index.skills}, 1)
        hint = f"Did you mean `{close[0]}`?" if close else f"`{APP_NAME} search` shows all."
        return f"There is no shared skill called `{name}`. {hint}"
    last = versions[0]
    if why := index.why_revoked(name, last.version):
        return f"{name} {last.version} was revoked, so {APP_NAME} doesn't install it: {why}"
    return f"The author of {name} has withdrawn it: {last.withdrawn}"


def _about(index: Index, new: Published, before: Published | None) -> str:
    """Who made it and what it can do, in our words. What the author says is marked as theirs."""
    size = f"{new.bytes / 1e6:.1f} MB" if new.bytes >= 1e6 else f"{new.bytes / 1e3:.1f} KB"
    lines = [
        "",
        f"  Skill     {new.name} {new.version}"
        + (f", instead of {before.version}" if before else ""),
        f"  Made by   {new.author} on GitHub, account number {new.publisher_id}",
        f'  They say  "{new.description}"',
        f"  Code      {new.source}/tree/{new.commit}",
    ]
    if before:
        lines.append(f"  Changes   {new.source}/compare/{before.commit}...{new.commit}")
    lines += [
        f"  License   {new.license}",
        f"  Size      {size}",
        "",
        RISK,
        NO_RESULTS,
    ]
    others = library.built_in_skills() + sorted({each.name for each in index.skills})
    if alike := registry.lookalikes(new.name, others):
        lines.append(
            f"Careful: this isn't {' or '.join(alike[:3])}, and the names are alike. Make sure "
            "that it is the one you want."
        )
    return "\n".join([*lines, ""])


def _index() -> Index:
    try:
        return registry.refresh()
    except OSError as error:
        last = registry.copy()
        if last is None:
            raise words.stop(str(error), words.NETWORK) from None
        when = f"{last.checked.astimezone():%d %B %Y}"
        typer.echo(f"{error}\nSo this is how it was on {when}.", err=True)
        return last.index


@contextlib.contextmanager
def _explained() -> Iterator[None]:
    try:
        yield
    except (NotFound, FileError) as error:
        raise words.not_there(error) from None
    except OSError as error:
        raise words.stop(str(error), words.FAILED) from None
    except KeyboardInterrupt:
        why = "You stopped it. A skill is installed completely or not at all."
        raise words.stop(f"\n{why}", words.STOPPED) from None
