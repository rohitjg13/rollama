"""What someone has agreed to: the scenes that a robot skill is tested in, and how ropaca tells
whether it worked.

From then on, only `skill.py` may change. Otherwise whoever writes a robot skill could make its test
easier, and nobody would notice. This prevents mistakes and shortcuts. It is no protection against
fraud, because whoever controls the computer can change this file as well.
"""

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from pydantic import AwareDatetime, TypeAdapter, ValidationError

from ropaca import folders, library
from ropaca.protocol import Message, ParamValue
from ropaca.schemas import Skill

# These may change. Of the manifest, not everything: see `mark`.
FREE = ("skill.py", "skill.yaml", *library.ABOUT)
# These are newer than the first approvals. They count only if they are in the manifest, so that
# what someone agreed to before still holds.
NEWER = {"some_may_be_missing", "within_mm"}


class Approval(Message):
    when: AwareDatetime
    params: dict[str, ParamValue]  # the options that the scenes were shown with
    mark: str


# By folder. Each set of options has scenes of its own, so someone agrees to each on its own.
_ALL: TypeAdapter[dict[str, list[Approval]]] = TypeAdapter(dict[str, list[Approval]])


def mark(folder: Path, skill: Skill, params: Mapping[str, ParamValue]) -> str:
    """Any change that could make a test easier changes this."""
    rules = skill.model_dump(
        mode="json",
        include={"simulation": True, "success": True, "requires": {"region"}},
        exclude={"success": NEWER - skill.success.model_fields_set},
    )
    text = json.dumps([rules, dict(params)], sort_keys=True)
    text += library.fingerprint(folder, without=FREE)
    return hashlib.sha256(text.encode()).hexdigest()


def approve(folder: Path, skill: Skill, params: Mapping[str, ParamValue]) -> None:
    new = Approval(when=datetime.now(UTC), params=dict(params), mark=mark(folder, skill, params))
    others = [each for each in of(folder) if each.params != new.params]
    everything = {**_load(), str(folder.resolve()): [*others, new]}
    folders.write(_file(), _ALL.dump_json(everything, indent=1).decode())


def of(folder: Path) -> list[Approval]:
    return _load().get(str(folder.resolve()), [])


def holds(approval: Approval, folder: Path, skill: Skill) -> bool:
    """Whether everything is still as it was agreed."""
    return mark(folder, skill, approval.params) == approval.mark


def _load() -> dict[str, list[Approval]]:
    try:
        return _ALL.validate_json(_file().read_bytes())
    except (FileNotFoundError, ValidationError):  # then someone has to agree again
        return {}


def _file() -> Path:
    return folders.data() / "approved.json"
