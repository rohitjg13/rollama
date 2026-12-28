#!/usr/bin/env python3
"""Check all files in `registry/`, and combine them into the index that ropaca and the website read.

uv run scripts/make_index.py                    # only check them
uv run scripts/make_index.py website/v1.json    # and write the index
"""

import argparse
import sys
from pathlib import Path

from ropaca import folders, library, registry
from ropaca.schemas import FileError

REGISTRY = Path(__file__).parents[1] / "registry"


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("out", nargs="?", type=Path, help="where to write the index")
    options.add_argument("--registry", type=Path, default=REGISTRY)
    given = options.parse_args()
    try:
        index = registry.combine(given.registry)
        results = registry.results(given.registry)
    except FileError as error:
        sys.exit(str(error))
    names = sorted({each.name for each in index.skills})
    for name in names:
        if alike := registry.lookalikes(name, [*library.built_in_skills(), *names]):
            print(f"A maintainer has to look at {name}. It is like {', '.join(alike)}.")
    if given.out:
        folders.write(given.out, registry.compiled(index))
    print(f"{len(index.skills)} versions of {len(names)} skills, all in order.")
    print(f"{len(results)} files with results that people have sent.")


if __name__ == "__main__":
    main()
