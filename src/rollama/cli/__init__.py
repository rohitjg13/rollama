"""The command line."""

from typing import Annotated

import typer

from rollama import APP_NAME, __version__

app = typer.Typer(name=APP_NAME, no_args_is_help=True)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"{APP_NAME} {__version__}")
        raise typer.Exit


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


def main() -> None:
    app()
