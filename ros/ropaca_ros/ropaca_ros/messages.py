"""What the bridge and ropaca say to each other. See ros/README.md.

This runs in ROS's own Python and imports nothing from ropaca. `ros/messages.json` has examples that
both sides are tested with.
"""

import itertools
import json
import sys

VERSION = 1
MAX_LINE = 1024 * 1024  # far larger than any real message
PIECE = 512 * 1024  # bytes of a file in one message, before they become base64


class Wrong(ValueError):
    """This isn't a message, or not one that the other side would accept."""


def _text(value):
    return isinstance(value, str)


def _yes_or_no(value):
    return isinstance(value, bool)


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _real(value):
    # Neither NaN nor infinite, nor a whole number that is too long for a float.
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    return number and abs(value) <= sys.float_info.max


def _many(kind, least=0):
    return lambda value: isinstance(value, list) and len(value) >= least and all(map(kind, value))


def _object(**fields):
    return lambda value: (
        isinstance(value, dict)
        and set(value) == set(fields)
        and all(fits(value[name]) for name, fits in fields.items())
    )


def _params(value):
    return isinstance(value, dict) and all(
        isinstance(each, (str, bool)) or _real(each) for each in value.values()
    )


def _path(value):
    return _many(_POSTURE, 2)(value) and len({len(posture) for posture in value}) == 1


def _points(value):
    point = _object(time=_real, joints=_POSTURE, speeds=_many(_real))
    if not _many(point, 1)(value) or value[0]["time"] < 0:
        return False
    if {len(each["speeds"]) for each in value} not in ({0}, {len(value[0]["joints"])}):
        return False
    later = all(a["time"] < b["time"] for a, b in itertools.pairwise(value))
    return later and len({len(point["joints"]) for point in value}) == 1


_POSTURE = _many(_real, 1)
_NAMES = _many(_text, 1)
_CONTROLLER = _object(name=_text, type=_text, joints=_many(_text), active=_yes_or_no)
_SKILL = _object(name=_text, description=_text)

FIELDS = {
    "hello": {"protocol": _count, "version": _text, "key": _text},
    "done": {"number": _count},
    "refused": {"number": _count, "code": _text, "why": _text},
    # ropaca moves an arm that runs in ROS
    "look": {"number": _count},
    "robot": {
        "number": _count,
        "urdf": _text,
        "joints": _many(_text),
        "controllers": _many(_CONTROLLER),
        "simulated": _yes_or_no,
    },
    "read": {"number": _count, "file": _text, "start": _count},
    "piece": {"number": _count, "data": _text, "last": _yes_or_no},
    "use": {
        "number": _count,
        "joints": _NAMES,
        "controller": _text,
        "gripper": _text,
        "gripper_controller": _text,
    },
    "where": {"number": _count},
    "here": {
        "number": _count,
        "time": _real,
        "age": lambda value: _real(value) and value >= 0,
        "joints": _POSTURE,
        "gripper": _real,
        "others": _many(_text),
    },
    "move": {
        "step": _count,
        "tick": lambda value: _real(value) and 0 < value <= 1,
        "path": _path,
        "gripper": _real,
    },
    "stop": {"number": _count},
    # ROS moves an arm that belongs to ropaca
    "offer": {
        "number": _count,
        "name": _text,
        "urdf": _text,
        "joints": _NAMES,
        "gripper": _text,
        "estimated": _yes_or_no,
        "simulated": _yes_or_no,
        "moves": _yes_or_no,
        "skills": _many(_SKILL),
    },
    "state": {"joints": _POSTURE, "gripper": _real},
    "follow": {"number": _count, "points": _points},
    "run": {"number": _count, "skill": _text, "params": _params},
    "accepted": {"number": _count},
    "progress": {"number": _count, "text": _text},
    "cancel": {"number": _count},
    "ended": {"number": _count, "success": _yes_or_no, "code": _text, "why": _text},
}


def encode(kind, **fields):
    """One line. Raises Wrong if it isn't a message that ropaca would accept."""
    message = {"kind": kind, **fields}
    _check(message)
    return json.dumps(message, allow_nan=False, separators=(",", ":")).encode() + b"\n"


def decode(line):
    """The message in this line, as a dict. Raises Wrong if it isn't one."""
    if len(line) > MAX_LINE or not line.endswith(b"\n"):
        raise Wrong("The message was cut off or is far too long.")
    try:
        message = json.loads(line)
    except (ValueError, RecursionError):
        raise Wrong("The message isn't JSON.") from None
    _check(message)
    return message


def _check(message):
    kind = message.get("kind") if isinstance(message, dict) else None
    fields = FIELDS.get(kind) if isinstance(kind, str) else None
    if fields is None:
        raise Wrong("There is no such kind of message.")
    if set(message) != {"kind", *fields}:
        raise Wrong(f"A message of the kind {message['kind']} has other fields.")
    for name, fits in fields.items():
        if not fits(message[name]):
            raise Wrong(f"The {name} of a message of the kind {message['kind']} is wrong.")
