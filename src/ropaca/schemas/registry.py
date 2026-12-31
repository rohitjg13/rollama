"""The public list of skills. Each version has a small file in `registry/`, and all of them together
make the index that ropaca and the website read.

The skills themselves stay with whoever made them. A file here says where exactly, and what has to
come from there.
"""

import json
from pathlib import Path
from typing import Annotated, Literal, Self

from packaging.version import Version as Number
from pydantic import (
    AfterValidator,
    AwareDatetime,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from ropaca import APP_NAME
from ropaca.schemas import files
from ropaca.schemas.base import Model, Slug, Text, Version, is_visible, mistake
from ropaca.schemas.skill import SKILL, FailureCode, Skill

# The most that a skill's folder may hold. Large weights belong on Hugging Face.
MAX_BYTES = 50_000_000

# And its manifest. One of a page is about 1.5 kB as JSON, and all of them are in one index. These
# limits can't become wider, because an older ropaca would then refuse the whole index.
MAX_MANIFEST = 16_000
MAX_DEPTH = 12
MAX_NUMBER = 1e9

SHARED_NAME = r"[a-z0-9]+(-[a-z0-9]+)*/[a-z0-9]+(-[a-z0-9]+)*"


def _one_line(text: str) -> str:
    """Or else it could look like something that ropaca says itself."""
    if "\n" in text:
        raise mistake("This has more than one line.", "Write it in one.")
    return text


Line = Annotated[Text, Field(max_length=200), AfterValidator(_one_line)]
SharedName = Annotated[
    str,
    Field(
        pattern=f"^{SHARED_NAME}$",
        max_length=104,
        description="The author's name on GitHub and the skill's own, in lower-case letters.",
        examples=["priya/fold-towel"],
    ),
]
# With an author in front, or without one if it comes with ropaca.
ANY_NAME = f"^({SHARED_NAME}|{SHARED_NAME.rpartition('/')[2]})$"
ShortVersion = Annotated[Version, Field(max_length=32, examples=["1.0.0"])]


def _is_modest(value: JsonValue, depth: int = 1) -> None:
    """Anyone who gets the index has to cope with it, before knowing what it means."""
    if depth > MAX_DEPTH:
        raise mistake("This is nested too deeply.", "Make it simpler.")
    if isinstance(value, str) and not all(is_visible(c) or c in "\n\t" for c in value):
        raise mistake("There is a character in it that nobody can see.", "Take it out.")
    if isinstance(value, int | float) and not abs(value) <= MAX_NUMBER:
        raise mistake("There is a number in it that is too large.", "Make it smaller.")
    if isinstance(value, dict):
        for name, each in value.items():
            _is_modest(name, depth)
            _is_modest(each, depth + 1)
    if isinstance(value, list):
        for each in value:
            _is_modest(each, depth + 1)


class Summary(Model):
    """What people see of a skill before they have it. Every `skill.yaml` has these fields, now and
    later. The rest of it may change."""

    model_config = ConfigDict(extra="ignore")

    name: Slug
    version: ShortVersion
    kind: Slug  # not only those that this ropaca knows
    description: Line
    license: Line
    tags: list[Slug] = []


def _has_a_summary(manifest: dict[str, JsonValue]) -> dict[str, JsonValue]:
    _is_modest(manifest)
    if len(json.dumps(manifest, ensure_ascii=False).encode()) > MAX_MANIFEST:
        why = f"This is larger than {MAX_MANIFEST // 1000} kB."
        raise mistake(why, "Make skill.yaml shorter.")
    try:
        Summary.model_validate(manifest)
    except ValidationError as error:
        first = error.errors()[0]
        why = first["ctx"]["problem"] if first["type"] == "mistake" else f"{first['msg']}."
        raise mistake(why, "Correct it in skill.yaml.", *first["loc"]) from None
    return manifest


class Published(Model):
    """One version of a skill. Once it is in the list, only `withdrawn` may change."""

    name: SharedName
    version: ShortVersion
    source: Annotated[
        str,
        Field(
            pattern=r"^https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9_.-]+$",
            max_length=200,
            description="The author's own repository on GitHub. All of it is the skill's folder.",
            examples=["https://github.com/priya/fold-towel"],
        ),
    ]
    commit: Annotated[
        str, Field(pattern="^[0-9a-f]{40}$", description="All 40 characters of the commit hash.")
    ]
    sha256: Annotated[
        str,
        Field(
            pattern="^[0-9a-f]{64}$",
            description="The hash of all files. `registry/README.md` says how it is made.",
        ),
    ]
    bytes: Annotated[
        int,
        Field(ge=1, le=MAX_BYTES, description="The size of all files together.", examples=[48213]),
    ]
    publisher_id: Annotated[
        int,
        Field(
            ge=1,
            description="The number that GitHub gave the author's account. Someone else can take "
            "over a name, but not this.",
            examples=[12345678],
        ),
    ]
    manifest: Annotated[
        dict[str, JsonValue],
        AfterValidator(_has_a_summary),
        Field(
            description="Everything in `skill.yaml`. It may have fields that an older version "
            "doesn't know, and only that one skill is then too new for it."
        ),
    ]
    withdrawn: Annotated[
        Line | None,
        Field(description="Why its author doesn't want new people to install this version."),
    ] = None

    @property
    def author(self) -> str:
        return self.name.partition("/")[0]

    @property
    def repository(self) -> str:
        return self.source.removeprefix("https://github.com/")

    @property
    def number(self) -> Number:
        return Number(self.version)

    @property
    def summary(self) -> Summary:
        return Summary.model_validate(self.manifest)

    @property
    def skill(self) -> Skill | None:
        """Its manifest, with its author's name. None if it needs a newer ropaca than this one."""
        try:
            skill = SKILL.validate_python(self.manifest)
        except ValidationError:
            return None
        return skill.model_copy(update={"name": self.name})

    @model_validator(mode="after")
    def _check(self) -> Self:
        owner, _, repository = self.repository.partition("/")
        if owner.lower() != self.author:
            raise mistake(
                f"This repository belongs to {owner}, and the skill's name says {self.author}.",
                "Both have to be the same account.",
                "source",
            )
        if repository in (".", "..") or repository.endswith(".git"):
            raise mistake("This isn't the page of a repository.", "Leave out `.git`.", "source")
        for field, says in (("name", self.name.partition("/")[2]), ("version", self.version)):
            if self.manifest[field] != says:
                why = f"This entry is about {says}, and its manifest about {self.manifest[field]}."
                raise mistake(why, "Both have to be the same.", "manifest", field)
        return self


class Entry(Published):
    """A file in `registry/skills/`, such as `priya/fold-towel/1.0.0.yaml`."""

    schema_version: Annotated[Literal[1], Field(examples=[1])]


class Revoked(Model):
    """Versions that do harm. ropaca refuses them, also where they are installed already."""

    name: SharedName
    versions: Annotated[
        list[ShortVersion] | None,
        Field(min_length=1, description="All versions if left out, also those still to come."),
    ] = None
    reason: Annotated[Line, Field(description="People see this.")]


class Tested(Model):
    """One test by `ropaca test`, as it was recorded."""

    began: Annotated[AwareDatetime, Field(examples=["2026-12-28 09:30:00+00:00"])]
    ropaca: Annotated[Line, Field(description="The version that ran it.")]
    profile_version: Annotated[ShortVersion, Field(description="Of the arm's profile.")]
    profile_hash: Annotated[
        str,
        Field(pattern="^[0-9a-f]{64}$", description="Of the profile and the files of its model."),
    ]
    params: Annotated[
        dict[str, Line | int | float | bool], Field(description="The skill's options.")
    ] = {}
    trials: Annotated[int, Field(ge=0, description="Those that count.")]
    successes: Annotated[int, Field(ge=0)]
    failures: Annotated[
        dict[FailureCode | Literal["other"], Annotated[int, Field(ge=1)]],
        Field(description="How often each kind of failure came up."),
    ] = {}
    invalid: Annotated[int, Field(ge=0, description="Trials that don't count.")] = 0
    judged_by_person: Annotated[
        int, Field(ge=0, description="Trials in which a person said whether it worked.")
    ] = 0
    video: Annotated[
        str | None,
        Field(
            pattern=r"^https://[^\s<>\"]+$",
            max_length=300,
            description="Where a film of it is. Tests on real arms need one.",
            examples=["https://example.com/my-test"],
        ),
    ] = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.successes + sum(self.failures.values()) != self.trials:
            raise mistake("Successes and failures aren't as many as the trials.", "Count again.")
        return self


class Results(Model):
    """A file in `registry/results/`: the tests that one person did with one version of a skill on
    one kind of arm. Nobody has checked them, so they are community reported."""

    schema_version: Annotated[Literal[1], Field(examples=[1])]
    skill: Annotated[
        str,
        Field(pattern=ANY_NAME, max_length=104),
    ]
    version: ShortVersion
    skill_hash: Annotated[
        str, Field(pattern="^[0-9a-f]{64}$", description="Of its files, without the README.")
    ]
    arm: Annotated[
        str,
        Field(
            pattern=ANY_NAME,
            max_length=104,
            description=f"An arm that comes with {APP_NAME}. Or one that the submitter has "
            "described, and then their name on GitHub comes first.",
            examples=["so101", "priya/my-arm"],
        ),
    ]
    simulated: bool
    submitter: Annotated[Slug, Field(description="On GitHub, in lower-case letters.")]
    submitter_id: Annotated[int, Field(ge=1, description="The number of that account.")]
    tests: Annotated[list[Tested], Field(min_length=1, max_length=200)]

    @property
    def own_arm(self) -> str | None:
        """The folder for an arm that didn't come with ropaca. All about it is in there, so that
        nobody can take its results for those of an arm that we have tested."""
        if "/" not in self.arm:
            return None
        return f"own-arms/{self.arm}/{self.tests[0].profile_version}"

    @property
    def place(self) -> str:
        """In `registry/`."""
        where = "simulated" if self.simulated else "real"
        if self.own_arm:
            return f"{self.own_arm}/results/{self.skill}/{self.version}-{where}.yaml"
        return f"results/{self.skill}/{self.version}/{self.arm}-{where}/{self.submitter}.yaml"

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not any(each.trials for each in self.tests):
            raise mistake("No trial counts, so this says nothing.", "Test it first.", "tests")
        if len({each.began for each in self.tests}) < len(self.tests):
            raise mistake("One test is there twice.", "Remove one.", "tests")
        if not self.simulated and not all(each.video for each in self.tests):
            raise mistake("A test on a real arm has no video.", "Add a link to one.", "tests")
        if self.own_arm:
            if self.arm.partition("/")[0] != self.submitter:
                raise mistake("This arm is someone else's.", "Describe your own.", "arm")
            if len({(each.profile_version, each.profile_hash) for each in self.tests}) > 1:
                why = "These tests are about several versions of the arm."
                raise mistake(why, "Each version has a file of its own.", "tests")
        return self


class RevokedFile(Model):
    """The file `registry/revoked.yaml`."""

    schema_version: Annotated[Literal[1], Field(examples=[1])]
    revoked: list[Revoked]


class Index(Model):
    """All of it in one file. Another `schema_version` gets another address, so that an older ropaca
    still finds what it can read."""

    schema_version: Literal[1]
    skills: list[Published]
    revoked: list[Revoked]

    @model_validator(mode="after")
    def _check(self) -> Self:
        known: set[tuple[str, str]] = set()
        numbers: dict[str, int] = {}
        for each in self.skills:
            if (each.name, each.version) in known:
                raise mistake(f"{each.name} {each.version} is there twice.", "Remove one.")
            known.add((each.name, each.version))
            if numbers.setdefault(each.author, each.publisher_id) != each.publisher_id:
                raise mistake(
                    f"The skills of {each.author} come from two different accounts on GitHub.",
                    "Find out whether someone has taken over that name.",
                )
        names = {name for name, _ in known}
        for bad in self.revoked:
            missing = [v for v in bad.versions or [] if (bad.name, v) not in known]
            if bad.name not in names or missing:
                what = " ".join([bad.name, *missing[:1]])
                raise mistake(f"There is no {what} to revoke.", "Correct its name or version.")
        return self

    def why_revoked(self, name: str, version: str) -> str | None:
        for each in self.revoked:
            if each.name == name and (each.versions is None or version in each.versions):
                return each.reason
        return None

    def versions(self, name: str) -> list[Published]:
        """The newest first."""
        found = [each for each in self.skills if each.name == name]
        return sorted(found, key=lambda each: each.number, reverse=True)

    def newest(self, name: str) -> Published | None:
        """The version that people should get now, if there is one."""
        return next(
            (
                each
                for each in self.versions(name)
                if each.withdrawn is None and self.why_revoked(name, each.version) is None
            ),
            None,
        )


ENTRY: TypeAdapter[Entry] = TypeAdapter(Entry)
RESULTS: TypeAdapter[Results] = TypeAdapter(Results)
REVOKED: TypeAdapter[RevokedFile] = TypeAdapter(RevokedFile)
INDEX: TypeAdapter[Index] = TypeAdapter(Index)


def load_entry(path: Path) -> Entry:
    """Raises FileError if anything is wrong with the file."""
    return files.read(path, ENTRY)


def load_results(path: Path) -> Results:
    """Raises FileError if anything is wrong with the file."""
    return files.read(path, RESULTS)


def load_revoked(path: Path) -> list[Revoked]:
    """Raises FileError if anything is wrong with the file."""
    return files.read(path, REVOKED).revoked
