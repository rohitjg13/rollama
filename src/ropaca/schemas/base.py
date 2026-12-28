"""Types shared by the file formats.

Files use units people think in, with the unit in the name (`limits_deg`). The rest of the code uses
metres, radians, seconds and kilograms. The conversion happens here and in the properties of the
models, and nowhere else.
"""

import math
from pathlib import PurePosixPath
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, Strict
from pydantic_core import PydanticCustomError


class Model(BaseModel):
    """Strict on purpose. A misspelt field or a number in quotes should be an error, not a guess."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


def mistake(problem: str, fix: str, *field: str | int) -> PydanticCustomError:
    """An error in plain language. `field` points at the part of the file to blame."""
    return PydanticCustomError(
        "mistake", "{problem} {fix}", {"problem": problem, "fix": fix, "field": field}
    )


def _ascending(pair: tuple[float, float]) -> tuple[float, float]:
    low, high = pair
    if low >= high:
        raise mistake(
            f"The first number must be smaller than the second, but this is [{low:g}, {high:g}].",
            f"Write [{high:g}, {low:g}]." if low > high else "Give two different numbers.",
        )
    return pair


# They show nothing, although Python calls them printable.
BLANK = "\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0"


def is_visible(letter: str) -> bool:
    return letter.isprintable() and letter not in BLANK


def _without_codes(text: str) -> str:
    """People read these texts before they let an arm move, so they can't rewrite the screen."""
    if any(not (is_visible(letter) or letter == "\n") for letter in text):
        raise mistake("This has characters in it that nobody can see.", "Type it again, by hand.")
    return text


def inside_folder(path: str) -> str:
    parts = PurePosixPath(path)
    if not path or parts.is_absolute() or ".." in parts.parts or "\\" in path or ":" in path:
        raise mistake(
            f"`{path}` points outside this folder.",
            "Put the file next to this one, and write its path from here, such as `model/arm.xml`.",
        )
    return path


# YAML has lists, not tuples, so these accept a list. The numbers inside stay strict.
Pair = Annotated[tuple[float, float], Strict(False)]
Range = Annotated[Pair, AfterValidator(_ascending)]
Triple = Annotated[tuple[float, float, float], Strict(False)]

RelativePath = Annotated[str, AfterValidator(inside_folder)]
Positive = Annotated[float, Field(gt=0)]
Text = Annotated[str, Field(min_length=1), AfterValidator(_without_codes)]
Slug = Annotated[
    str,
    Field(
        pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$",
        max_length=64,
        description="Lower-case letters, digits and single hyphens.",
    ),
]
Version = Annotated[
    str,
    Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$",
        description="Three numbers, such as 1.0.0.",
    ),
]


def major(version: str) -> int:
    return int(version.split(".")[0])


def radians(pair: tuple[float, float]) -> tuple[float, float]:
    return math.radians(pair[0]), math.radians(pair[1])


def metres(values: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = values
    return x / 1000, y / 1000, z / 1000
