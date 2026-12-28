"""What nobody may share."""

import shutil
import sys
from pathlib import Path

import pytest

from ropaca import installing, library, vetting
from ropaca.schemas import FileError

# In two parts, so that nothing takes this file for one with a real key in it.
SECRETS = [
    "-----BEGIN RSA PRIV" + "ATE KEY-----",
    "ghp_" + "a1B2" * 9,
    "hf_" + "aBcDe" * 7,
    "AKIA" + "ABCDEFGH12345678",
    "pass" + 'word = "correct-horse"',
    '"api_key": ' + '"0123456789abcdef"',
]


@pytest.fixture
def skill(tmp_path: Path) -> Path:
    folder = tmp_path / "wave"
    shutil.copytree(library.skill("wave")[0], folder, ignore=shutil.ignore_patterns("__pycache__"))
    return folder


def wrong(folder: Path) -> str:
    with pytest.raises(FileError) as error:
        vetting.check(folder, vetting.files_in(folder))
    return str(error.value)


def test_built_in_skills_could_be_shared() -> None:
    for name in library.built_in_skills():
        folder = library.skill(name)[0]
        assert vetting.check(folder, vetting.files_in(folder)).name == name


@pytest.mark.parametrize("secret", SECRETS)
def test_a_secret_is_found_and_not_repeated(skill: Path, secret: str) -> None:
    (skill / "notes.txt").write_text(f"Hello\n\n  {secret}\n")
    said = wrong(skill)
    assert "notes.txt, line 3" in said
    assert "looks like a" in said
    assert secret not in said


@pytest.mark.parametrize(
    "path",
    [
        "/Users/mia/robots/cube.png",
        "/home/mia/cube.png",
        "/mnt/c/Users/mia/cube.png",  # Windows, seen from the Linux in it
        r"C:\Users\mia\cube.png",
        r"C:\\Users\\mia",
        str(Path.home() / "x"),
    ],
)
def test_a_path_with_someones_name_in_it(skill: Path, path: str) -> None:
    (skill / "notes.json").write_text(f'{{"from": "{path}"}}')
    said = wrong(skill)
    assert "someone's own folder" in said
    assert "mia" not in said


@pytest.mark.parametrize(
    "text",
    [
        "Write /home/you/skills, or https://example.com/home/page.",
        '{"pad_token": "<|endoftext|>"}',
        'joints(key="shoulder_pan")',
    ],
)
def test_harmless_text(skill: Path, text: str) -> None:
    (skill / "notes.txt").write_text(text)
    vetting.check(skill, vetting.files_in(skill))


@pytest.mark.parametrize(
    ("file", "content", "says"),
    [
        ("LICENSE", "", "There is no license"),
        ("README.md", " \n", "There is no README"),
        ("model.pkl", "x", "could hide a program"),
        ("weights/model.pt", "x", "could hide a program"),
        ("helper.abi3.so", "x", "could hide a program"),  # Python prefers it to helper.py
        ("na\u00efve.txt", "x", "name that isn't allowed"),
        ("what?.txt", "x", "name that isn't allowed"),
        (".env", "x", "hold passwords"),
        ("id_ed25519", "x", "hold passwords"),
        ("uv.lock", "x", "doesn't install packages"),
        ("requirements.txt", "x", "doesn't install packages"),
        ("scene.py", "import helper\n", "`helper` isn't there"),
        ("scene.py", "from scipy.spatial import KDTree\n", "`scipy` isn't there"),
    ],
)
def test_what_is_refused(skill: Path, file: str, content: str, says: str) -> None:
    if sys.platform == "win32" and "?" in file:
        pytest.skip("Windows allows no such name either")
    (skill / file).parent.mkdir(exist_ok=True)
    (skill / file).write_text(content)
    assert says in wrong(skill)


def test_imports_are_followed_through_the_skills_own_files(skill: Path) -> None:
    (skill / "scene.py").write_text("import json, numpy\nimport helper\n")
    (skill / "helper.py").write_text("import torch\n")
    (skill / "train.py").write_text("import tensorflow\n")  # the skill never uses it
    said = wrong(skill)
    assert "helper.py, line 1" in said
    assert "tensorflow" not in said


@pytest.mark.parametrize("name", ["Proprietary", "LicenseRef-mine", "free"])
def test_a_license_that_nobody_knows(skill: Path, name: str) -> None:
    file = skill / "skill.yaml"
    file.write_text(file.read_text().replace("license: Apache-2.0", f"license: {name}"))
    assert "isn't the name of a known license" in wrong(skill)


def test_links_and_sizes(skill: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (skill / "link").symlink_to("/etc/passwd")
    assert "This is a link" in wrong(skill)
    (skill / "link").unlink()
    monkeypatch.setattr(vetting, "MAX_BYTES", 5000)
    assert "larger than" in wrong(skill)
    monkeypatch.setattr(installing, "MAX_FILES", 5)
    assert "more than 5 files" in wrong(skill)


def test_only_safetensors(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text('{"from": "/Users/mia/data"}')
    (tmp_path / "model.bin").touch()
    with pytest.raises(FileError) as error:
        vetting.check_weights(tmp_path)
    for says in ("isn't part of a model", "no weights in the format", "someone's own folder"):
        assert says in str(error.value)
