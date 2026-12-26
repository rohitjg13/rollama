import shutil
from pathlib import Path

import pytest

from rollama import library
from rollama.library import NotFound

ARMS = Path(__file__).parent / "arms"
SKILLS = Path(__file__).parents[1] / "skills"


def test_every_built_in_skill_is_complete() -> None:
    assert {"wave", "pick-cube"} <= set(library.skills())
    for name in library.skills():
        folder, skill = library.skill(name)
        assert skill.name == name == folder.name
        assert (folder / "README.md").is_file()
        assert (folder / "LICENSE").is_file()


def test_a_folder_is_found_by_its_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shutil.copytree(SKILLS / "wave", tmp_path / "my-wave")
    monkeypatch.chdir(tmp_path)
    for path in ("./my-wave", "./my-wave/skill.yaml", str(tmp_path / "my-wave")):
        folder, skill = library.skill(path)
        assert (folder, skill.name) == (tmp_path / "my-wave", "wave")
    assert library.arm(str(ARMS / "sketch")).profile.display_name


def test_a_folder_never_replaces_a_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Or `rollama run wave` could run whatever is in the folder that somebody unpacked."""
    shutil.copytree(SKILLS / "pick-cube", tmp_path / "wave")
    shutil.copytree(SKILLS / "pick-cube", tmp_path / "other")
    monkeypatch.chdir(tmp_path)
    assert library.skill("wave")[0] == SKILLS / "wave"
    with pytest.raises(NotFound, match=r"write `\./other`"):
        library.skill("other")


@pytest.mark.parametrize(
    ("name", "hint"),
    [
        ("pick-cub", "Did you mean `pick-cube`"),
        ("make-coffee", "There is: pick-cube, wave"),
        ("./nowhere", "There is no skill.yaml in"),
        ("..", "There is no skill.yaml in"),
    ],
)
def test_a_wrong_name_gets_a_hint(name: str, hint: str) -> None:
    with pytest.raises(NotFound, match=hint):
        library.skill(name)


def test_the_fingerprint_changes_with_any_file(tmp_path: Path) -> None:
    copy = tmp_path / "wave"
    shutil.copytree(SKILLS / "wave", copy)
    before = library.fingerprint(SKILLS / "wave")
    assert library.fingerprint(copy) == before
    (copy / "__pycache__").mkdir(exist_ok=True)
    (copy / "__pycache__/skill.pyc").write_bytes(b"x")
    assert library.fingerprint(copy) == before
    (copy / "skill.py").rename(copy / "skill2.py")
    renamed = library.fingerprint(copy)
    (copy / "skill2.py").write_text("x = 1\n")
    assert len({before, renamed, library.fingerprint(copy)}) == 3
