"""Everything the README shows is real: its commands, its code, its output and its numbers."""

import json
import random
import re
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

import ropaca
from ropaca import library
from ropaca.cli import app
from ropaca.matcher import Trials
from ropaca.schemas import LearnedSkill

ROOT = Path(__file__).parents[1]
README = (ROOT / "README.md").read_text()
NETWORKS = {"pick-red-cube", "put-red-cube"}


def blocks(language: str, text: str = README) -> list[str]:
    found = re.findall(r"^```(\w*)\n(.*?)^```$", text, re.S | re.M)
    return [text for name, text in found if name == language]


def commands(text: str) -> list[list[str]]:
    found = re.findall(r"(?:^| )ropaca (\w.*?)(?: +#.*)?$", "\n".join(blocks("bash", text)), re.M)
    return [[word.strip('"') for word in re.findall(r'"[^"]*"|\S+', each)] for each in found]


REAL = re.search(r"^## A real SO-101$.*?(?=^## Write)", README, re.S | re.M)
assert REAL


@pytest.mark.rendering
def test_its_commands_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    random.seed(1)  # the same scenes every time, because even a good robot skill misses a rare one
    assert REAL
    tried = commands(README.replace(REAL[0], ""))
    assert len(tried) >= 3
    for words in tried:
        words = ["2" if word == "20" else word for word in words]  # enough trials for here
        if NETWORKS & {*words}:  # they would download 800 MB. nightly.yml does that
            words = ["check", *(word for word in words[1:] if word != "--sim")]
        done = CliRunner().invoke(app, words)
        assert done.exit_code == 0, done.output


def test_its_commands_for_a_real_arm_exist() -> None:
    """Nobody runs these here, so all that this can say is that they are spelled right."""
    assert REAL
    so101, homemade = REAL[0].split("## A homemade arm")
    first = ["setup", "control", "calibrate", "run", "stop"]
    assert [words[0] for words in commands(so101)] == first
    assert [words[0] for words in commands(homemade)] == ["flash", "setup", "list"]
    pages = ("add-your-arm", "hardware-checklist-homemade", "hardware-checklist-so101")
    guides = [(ROOT / f"docs/{page}.md").read_text() for page in pages]
    for text in (REAL[0], *guides):
        assert commands(text)
        for words in commands(text):
            assert CliRunner().invoke(app, [*words, "--help"]).exit_code == 0, words


def test_the_code_on_the_home_page_is_the_skill() -> None:
    page = (ROOT / "website/src/routes/+page.svelte").read_text()
    found = re.search(r"const CODE = `(.*?)`;", page, re.S)
    assert found
    assert (ROOT / "skills/pick-cube/skill.py").read_text().endswith(f"\n\n{found[1]}")


def test_its_code_is_the_skill() -> None:
    (code,) = blocks("python")
    assert code in (ROOT / "skills/pick-cube/skill.py").read_text()


def test_its_example_of_a_check_is_real() -> None:
    (example,) = (block for block in blocks("") if "NOT COMPATIBLE" in block)
    done = CliRunner().invoke(app, ["check", "pick-cube", "--arm", "koch"])
    assert done.output == example


def test_its_numbers_are_the_recorded_ones() -> None:
    results = [
        each
        for each in json.loads((ROOT / "docs/results.json").read_text())
        if not each["true_positions"]
    ]
    assert all(each["simulated"] for each in results)  # or else the table needs more words
    titles, _, *shown = re.findall(r"^\|.*\|$", README[README.index("## Does it work?") :], re.M)
    arms = titles.strip("| ").split(" | ")[1:]
    assert set(arms) == {each["arm_name"] for each in results}

    def words(each: dict[str, Any]) -> str:
        said = [value for value in each["params"].values() if isinstance(value, str)]
        return ", ".join([each["skill"], *said])

    count = {
        (words(each), each["arm_name"]): f"{each['worked']} of {each['trials']}" for each in results
    }
    expected = [
        f"| {what} | " + " | ".join(count.get((what, arm), "") for arm in arms) + " |"
        for what in dict.fromkeys(what for what, _ in count)
    ]
    assert sorted(shown) == sorted(expected)
    example = re.search(r"(\d+) of (\d+) means that the true rate is probably (\S+)\.", README)
    assert example
    assert f"likely {example[3]}" in str(Trials(int(example[1]), int(example[2])))


@pytest.mark.parametrize("name", sorted(NETWORKS))
def test_a_network_says_what_was_recorded(name: str) -> None:
    """ropaca shows the numbers in its skill.yaml to everybody, so nobody may type in others."""
    skill = library.skill(name)[1]
    assert isinstance(skill, LearnedSkill)
    recorded = {
        each["arm"]: (each["worked"], each["trials"], each["skill_version"], each["left_out"])
        for each in json.loads((ROOT / "docs/results.json").read_text())
        if each["skill"] == skill.name
    }
    said = {arm: (it.successes, it.trials, skill.version, 0) for arm, it in skill.tested_on.items()}
    assert said == recorded


def test_it_says_whether_it_is_ahead_of_the_released_version() -> None:
    """Or else people install that one, and miss half of what they read about."""
    ahead = re.findall(r"ahead of the released version, ([\d.]+)\.\*\*", README)
    unreleased = "\n## Not released yet\n" in (ROOT / "CHANGELOG.md").read_text()
    assert ahead == ([ropaca.__version__] if unreleased else [])


def test_the_website_is_complete_and_its_number_is_recorded() -> None:
    """Without building it, which needs Node. CI builds it in a job of its own."""
    page = (ROOT / "website/src/routes/+page.svelte").read_text()
    guides = (ROOT / "website/src/lib/guides.ts").read_text()
    files = re.findall(r'(?:src|srcset|href)="([^":#{]+)"', page)
    (films,) = re.findall(r"const FILMS = \[(.+)\]", page)
    clips = re.findall(r'<Clip name="(.+?)"', page) + re.findall(r'"(.+?)"', films)
    assert {"two-arms", "network", "pick-cube"} <= {*clips}
    files += [f"/{clip}{still}.webp" for clip in clips for still in ("", "-still")]
    for file in files:
        if guide := re.fullmatch(r"/docs/(.+)/", file):
            assert f'slug: "{guide[1]}"' in guides, file
        elif skill := re.fullmatch(r"/skills/(.+)/", file):
            assert skill[1] in library.built_in_skills(), file
        elif file.endswith("/"):
            assert (ROOT / f"website/src/routes{file}+page.svelte").is_file(), file
        else:
            assert (ROOT / f"website/static{file}").is_file(), file
    for file in re.findall(r'file: "(.+)"', guides):
        assert (ROOT / file).is_file(), file
    results = json.loads((ROOT / "docs/results.json").read_text())
    so101 = next(each for each in results if each["arm"] == "so101")
    assert so101["params"]["object"] == "red cube"
    shown = re.findall(r"picked up a red cube in (\d+) of (\d+) trials", page)
    assert shown == [(str(so101["worked"]), str(so101["trials"]))]
    changes = (ROOT / "CHANGELOG.md").read_text()
    for name, texts in (("pick", (page, README, changes)), ("put", (README, changes))):
        network = {each["worked"] for each in results if each["skill"] == f"{name}-red-cube"}
        for text in texts:
            assert re.search(rf"in {min(network)} to {max(network)} of 100\s", text)
