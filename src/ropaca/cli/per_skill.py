"""Turns a skill's manifest into a command."""

import inspect
from collections.abc import Callable
from typing import Annotated, Any

import typer

from ropaca import library, registry
from ropaca.cli import OneSkill, commands, pulling, words
from ropaca.library import NotFound, NotInstalled
from ropaca.schemas import FileError
from ropaca.schemas.skill import Param

TYPES = {"string": str, "number": float, "integer": int, "boolean": bool}


def command(action: str, name: str, *, completing: bool = False) -> Any:
    """`ropaca <action> <name>`, with the skill's options followed by those of the action."""
    if library.is_shared(name) and not completing:
        registry.look_again()  # it may have been revoked
        if library.receipt(name).is_file() and (old := registry.too_old()):
            typer.echo(old, err=True)
    try:
        try:
            folder, manifest = library.skill(name)
        except NotInstalled:
            if completing:
                raise
            pulling.pull(name)
            folder, manifest = library.skill(name)
    except (NotFound, FileError) as error:
        raise words.not_there(error) from None

    function: Callable[..., None] = getattr(commands, action)
    options = [_option(key, param) for key, param in manifest.params.items()]
    options += [
        parameter
        for parameter in inspect.signature(function).parameters.values()
        if parameter.kind is inspect.Parameter.KEYWORD_ONLY
        and (parameter.name != "device" or manifest.kind == "learned")  # others have no model
    ]

    def call(**values: Any) -> None:
        params = {key: values.pop(key) for key in manifest.params}
        for key, param in manifest.params.items():
            if wrong := param.check(params[key]):
                raise typer.BadParameter(wrong, param_hint=f"--{key.replace('_', '-')}")
        function(name, folder, manifest, params, **values)

    # Typer makes its options from a function's signature, so give it one that fits this skill.
    call.__signature__ = inspect.Signature(options)  # type: ignore[attr-defined]
    call.__annotations__ = {option.name: option.annotation for option in options}
    app = typer.Typer(add_completion=False)
    app.command(name, cls=OneSkill, help=manifest.description)(call)
    return typer.main.get_command(app)


def _option(name: str, param: Param) -> inspect.Parameter:
    limits = {}
    if param.type in ("number", "integer"):
        limits = {"min": param.min, "max": param.max}
    text = param.help + (f" One of: {', '.join(param.choices)}." if param.choices else "")
    option = typer.Option(help=text, **limits)  # type: ignore[arg-type]
    return inspect.Parameter(
        name,
        inspect.Parameter.KEYWORD_ONLY,
        default=inspect.Parameter.empty if param.required else param.default,
        annotation=Annotated[TYPES[param.type], option],
    )
