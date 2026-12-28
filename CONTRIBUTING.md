# Help with ropaca

You don't need a robot, and you don't have to write code.

**What helps most right now: a real arm.** Everything has only been tested in simulation. If you have an SO-101 or a homemade
arm, go through the checklist [for an SO-101](docs/hardware-checklist-so101.md) or [for a homemade arm](docs/hardware-checklist-homemade.md),
and [tell us what happened](https://github.com/rohitjg13/ropaca/issues/new?template=arm.yml), also if nothing worked. Read [SAFETY.md](SAFETY.md) first.

Other ways to help:

- Tell us [what goes wrong](https://github.com/rohitjg13/ropaca/issues/new?template=bug.yml), or which sentence you didn't understand.
- [Make a robot skill](docs/first-skill.md). It stays in your own repository.
- [Describe your arm](docs/add-your-arm.md), so that others who have the same one don't have to.
- Change ropaca itself, as below.

## Change the code

You need [uv](https://docs.astral.sh/uv/) and Git.

```bash
git clone https://github.com/rohitjg13/ropaca
cd ropaca
uv sync
uv run ropaca demo
```

Before you send a change:

```bash
uv run ruff check .
uv run ruff format .
uv run mypy
uv run pytest tests/test_library.py   # the tests for what you have changed
```

`uv run pytest` runs all of them, which takes many minutes. GitHub does that too. Some tests keep time, and fail if your computer is
busy with something else.

If the change is larger than an afternoon's work, open an issue first, so that you don't work for nothing. [The roadmap](ROADMAP.md)
says what we don't plan. [How it is built](docs/architecture.md), [units and frames](docs/conventions.md) and
[why things are as they are](docs/decisions.md) have pages of their own.

## Three rules

1. **A robot skill never mentions pins, motors or boards. The description of an arm never mentions tasks.** The part between them
   translates. We don't take a change that breaks this, even if it is shorter.
2. **Say what is true.** Every number comes from a recorded run. What nobody has tried on a real arm is called "untested on
   hardware". Bad results stay in.
3. **All movements go through the safety layer.** Nothing else may send a target to a motor.

## Style

- Short, plain sentences, in the code and to the user. An error says what is wrong and what to do about it.
- The smallest change that works, with a test that fails without it.
- One thing per commit. Messages begin with `feat:`, `fix:`, `docs:`, `test:`, `ci:` or `chore:`.
- Models, pictures and code by others need a clear licence and a line in [THIRD_PARTY.md](THIRD_PARTY.md).

What you send is under the same licence as ropaca, Apache-2.0.

Please [be kind](CODE_OF_CONDUCT.md).
