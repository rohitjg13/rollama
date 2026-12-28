"""Read a YAML file into a model, and explain what is wrong with it in plain language."""

import difflib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import TypeAdapter, ValidationError
from pydantic_core import ErrorDetails

Location = tuple[int | str, ...]

# A profile or manifest is a page or two. Anything much larger is a mistake or an attack.
MAX_BYTES = 256 * 1024
MAX_DEPTH = 30


def visible(text: str) -> str:
    """Strangers may have written it. So it can't do anything to a terminal but show letters."""
    return "".join(
        letter if letter.isprintable() or letter in "\n\t" else "\N{REPLACEMENT CHARACTER}"
        for letter in text
    )


@dataclass(frozen=True)
class Problem:
    file: Path
    line: int
    field: str
    problem: str
    fix: str

    def __str__(self) -> str:
        where = f"{self.file}, line {self.line}"
        if self.field:
            where += f": {self.field}"
        return visible(f"{where}\n  Problem: {self.problem}\n  Fix:     {self.fix}")


class FileError(Exception):
    """A file has problems. The message is ready to show to a user."""

    def __init__(self, *problems: Problem) -> None:
        self.problems = problems
        super().__init__("\n".join(str(problem) for problem in problems))


def read[T](path: Path, adapter: TypeAdapter[T]) -> T:
    """Read and check a file. Raises FileError listing every problem found."""
    root, data = _parse(path)
    lines = dict(_lines(root))
    for location, line in _repeated(root):
        name = str(location[-1])
        raise FileError(
            Problem(path, line, _name(location, None), f"`{name}` appears twice.", "Remove one.")
        )
    try:
        return adapter.validate_python(data)
    except ValidationError as error:
        schema = adapter.json_schema()
        problems = [_explain(path, e, data, lines, schema) for e in error.errors()]
        raise FileError(*sorted(problems, key=lambda p: p.line)) from None


def fields(path: Path) -> dict[str, Any]:
    """What is in the file, as its author wrote it. Raises FileError if that can't be read."""
    _, data = _parse(path)
    return dict(data)


def mistake_at(path: Path, location: Location, problem: str, fix: str) -> FileError:
    """An error that only shows up later, such as a joint that the geometry file doesn't have."""
    root, data = _parse(path)
    lines = dict(_lines(root))
    here = _in_file(location, lines)
    return FileError(Problem(path, lines.get(here, 1), _name(here, data), problem, fix))


def _parse(path: Path) -> tuple[yaml.MappingNode, Any]:
    def fail(problem: str, fix: str, line: int = 1) -> FileError:
        return FileError(Problem(path, line, "", problem, fix))

    if not path.is_file():
        raise fail("There is no such file.", "Check the path.")
    if path.stat().st_size > MAX_BYTES:
        raise fail(f"This file is larger than {MAX_BYTES // 1024} KB.", "Check it's the right one.")
    try:
        text = path.read_text(encoding="utf-8")
        # An alias can make a tiny file expand into an enormous one.
        deep = 0
        for event in yaml.parse(text, yaml.SafeLoader):
            # Reading what is in thousands of lists in lists would take hours.
            deep += isinstance(event, yaml.CollectionStartEvent)
            deep -= isinstance(event, yaml.CollectionEndEvent)
            if deep > MAX_DEPTH:
                raise fail("This file is nested too deeply.", "Make it simpler.")
            if isinstance(event, yaml.AliasEvent):
                line = event.start_mark.line + 1 if event.start_mark else 1
                raise fail("YAML aliases (`*name`) aren't allowed.", "Write the value out.", line)
        root = yaml.compose(text, yaml.SafeLoader)
        data = yaml.safe_load(text)
    except UnicodeDecodeError:
        raise fail("This isn't a text file.", "Save it as UTF-8.") from None
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        what = getattr(error, "problem", None) or "it can't be read"
        raise fail(
            f"This isn't valid YAML: {what}.",
            "Check the indentation, colons and quotes on this line and the one above.",
            mark.line + 1 if mark else 1,
        ) from None
    if not isinstance(root, yaml.MappingNode):
        raise fail("This file has no fields.", "Start it with `schema_version: 1`.")
    return root, data


def _children(node: yaml.Node) -> Iterator[tuple[int | str, yaml.Node, int]]:
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            yield str(key.value), value, key.start_mark.line + 1
    elif isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            yield index, item, item.start_mark.line + 1


def _lines(node: yaml.Node, at: Location = ()) -> Iterator[tuple[Location, int]]:
    for part, child, line in _children(node):
        yield (*at, part), line
        yield from _lines(child, (*at, part))


def _repeated(node: yaml.Node, at: Location = ()) -> Iterator[tuple[Location, int]]:
    """YAML quietly keeps the last of two equal keys, which hides mistakes."""
    seen = set()
    for part, child, line in _children(node):
        if part in seen:
            yield (*at, part), line
        seen.add(part)
        yield from _repeated(child, (*at, part))


def _in_file(location: Location, lines: dict[Location, int]) -> Location:
    """The deepest part of a location that is really in the file.

    Pydantic adds the name of the chosen type to a location, which the file doesn't contain.
    """
    found: Location = ()
    for part in location:
        if (*found, part) in lines:
            found = (*found, part)
    return found


def _name(location: Location, data: Any) -> str:
    """`joints > base > limits_deg`, using an item's own name when it has one."""
    words = []
    for part in location:
        try:
            data = data[part]
        except (KeyError, IndexError, TypeError):
            data = None
        if isinstance(part, int):
            named = data.get("name") if isinstance(data, dict) else None
            words.append(str(named) if named else f"item {part + 1}")
        else:
            words.append(part)
    return " > ".join(words)


def _schema_at(schema: dict[str, Any], location: Location) -> dict[str, Any]:
    """Follow a location through a JSON Schema, to find what was expected there."""
    node = schema

    def resolve(node: dict[str, Any]) -> dict[str, Any]:
        if "$ref" in node:
            return dict(schema["$defs"][node["$ref"].split("/")[-1]])
        return node

    for part in location:
        node = resolve(node)
        options = [resolve(o) for o in node.get("anyOf", []) if o.get("type") != "null"]
        if options:
            node = options[0]
        tags = node.get("discriminator", {}).get("mapping", {})
        if part in tags:
            node = {"$ref": tags[part]}
        elif isinstance(part, int):
            node = node.get("items") or {}
        else:
            node = node.get("properties", {}).get(part) or node.get("additionalProperties") or {}
    return resolve(node) if isinstance(node, dict) else {}


def _show(value: Any) -> str:
    if isinstance(value, str):
        return f'the text "{value}"'
    if value is None:
        return "empty"
    if isinstance(value, bool):
        return "yes/no"
    if isinstance(value, dict):
        return "a group of fields"
    if isinstance(value, list):
        return f"a list of {len(value)}"
    return f"{value}"


def _explain(
    path: Path,
    error: ErrorDetails,
    data: Any,
    lines: dict[Location, int],
    schema: dict[str, Any],
) -> Problem:
    location, kind, context = error["loc"], error["type"], error.get("ctx", {})
    if kind == "mistake":
        location = (*location, *context["field"])
        problem, fix = context["problem"], context["fix"]
        here = _in_file(location, lines)
        return Problem(path, lines.get(here, 1), _name(here, data), problem, fix)

    here = _in_file(location, lines)
    expected = _schema_at(schema, location)
    examples = expected.get("examples", [])
    last = str(location[-1]) if location else ""
    example = f"For example, `{last}: {_yaml(examples[0])}`." if examples else ""
    about = expected.get("description", "").split("\n")[0]
    fix = example or about or "Check this value."

    if kind in ("missing", "union_tag_not_found"):
        if kind == "union_tag_not_found":
            last = str(context["discriminator"]).strip("'")
            fix = f"Add `{last}` to say which kind this is."
        elif not example:
            fix = f"Add it. {about}".strip()
        problem = f"`{last}` is missing."
    elif kind == "extra_forbidden":
        beside = _schema_at(schema, location[:-1]).get("properties", {})
        close = difflib.get_close_matches(last, beside, 1)
        problem = f"`{last}` isn't a field here."
        fix = f"Did you mean `{close[0]}`?" if close else f"The fields are: {', '.join(beside)}."
    elif kind in ("literal_error", "union_tag_invalid"):
        choices = str(context.get("expected") or context.get("expected_tags")).replace("'", "`")
        problem = f"This can't be {_show(context.get('tag', error['input']))}."
        fix = f"Use {choices}."
    elif kind == "string_pattern_mismatch":
        problem = f"`{error['input']}` isn't written the right way."
        fix = " ".join(filter(None, [about, example])) or fix
    else:
        rule = error["msg"].replace("Input should be", "This should be")
        rule = rule.replace("a valid integer", "a whole number").replace("a valid ", "a ")
        problem = f"{rule}, but it is {_show(error['input'])}."
    return Problem(path, lines.get(here, 1), _name(here, data), problem, fix)


def _yaml(value: Any) -> str:
    return (
        yaml.safe_dump(value, default_flow_style=True, width=1000).removesuffix("\n...\n").strip()
    )
