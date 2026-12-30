import shutil
from pathlib import Path

import pytest

from ropaca import library
from ropaca.library import NotFound
from ropaca.schemas import FileError

ARMS = Path(__file__).parent / "arms"
SKILLS = Path(__file__).parents[1] / "skills"


def test_every_built_in_skill_is_complete() -> None:
    assert {"wave", "pick-cube"} <= set(library.skills())
    for name in library.skills():
        folder, skill = library.skill(name)
        assert skill.name == name == folder.name
        assert (folder / "README.md").is_file()
        assert (folder / "LICENSE").is_file()
        # Or else it would have another hash, and nobody's results would be about the same skill.
        files = [file for file in folder.iterdir() if file.suffix in (".py", ".yaml")]
        assert len(files) >= 2
        assert not any(b"\r" in file.read_bytes() for file in files)


def test_a_folder_is_found_by_its_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shutil.copytree(SKILLS / "wave", tmp_path / "my-wave")
    monkeypatch.chdir(tmp_path)
    for path in ("./my-wave", "./my-wave/skill.yaml", str(tmp_path / "my-wave")):
        folder, skill = library.skill(path)
        assert (folder, skill.name) == (tmp_path / "my-wave", "wave")
    assert library.arm(str(ARMS / "sketch")).profile.display_name


def test_what_an_arm_is_called(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "so101").mkdir()
    monkeypatch.chdir(tmp_path)
    for said in ("so101", "SO-101", "so 101"):
        assert library.arm_name(said) == "so101"
    for said in ("./so101", "so101/profile.yaml", str(tmp_path / "so101")):
        assert library.arm_name(said) == str(tmp_path / "so101")
    assert library.arm_name("nothing-like-it") == "nothing-like-it"


def test_a_folder_never_replaces_a_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Or `ropaca run wave` could run whatever is in the folder that somebody unpacked."""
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
        ("make-coffee", "There is: dance, draw-shape, pick-cube"),
        ("./nowhere", "There is no folder .*nowhere"),
        ("..", "There is no skill.yaml in"),
    ],
)
def test_a_wrong_name_gets_a_hint(name: str, hint: str) -> None:
    with pytest.raises(NotFound, match=hint):
        library.skill(name)


def test_a_file_that_cannot_work_is_found_before_anything_runs(tmp_path: Path) -> None:
    shutil.copytree(SKILLS / "wave", tmp_path / "wave")
    for file in ("skill.py", "scene.py"):
        code = tmp_path / "wave" / file
        right = code.read_text()
        code.write_text("x = 1\nif x\n")
        with pytest.raises(FileError, match=rf"{file}, line 2\n  Problem: expected ':'"):
            library.skill(str(tmp_path / "wave"))
        code.unlink()
        with pytest.raises(FileError, match=rf"{file}.*\n  Problem: The skill needs this file"):
            library.skill(str(tmp_path / "wave"))
        code.write_text(right)
    library.skill(str(tmp_path / "wave"))


def test_the_fingerprint_changes_with_any_file_that_counts(tmp_path: Path) -> None:
    copy = tmp_path / "wave"
    shutil.copytree(SKILLS / "wave", copy)
    before = library.fingerprint(SKILLS / "wave")
    assert library.fingerprint(copy) == before
    (copy / "__pycache__").mkdir(exist_ok=True)
    (copy / "__pycache__/skill.pyc").write_bytes(b"x")
    (copy / "README.md").write_text("It waves.")
    assert library.fingerprint(copy) == before
    (copy / "skill.py").rename(copy / "skill2.py")
    renamed = library.fingerprint(copy)
    (copy / "skill2.py").write_text("x = 1\n")
    assert len({before, renamed, library.fingerprint(copy)}) == 3
