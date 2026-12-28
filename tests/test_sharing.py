from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from ropaca import library, template
from ropaca.cli import app
from ropaca.template import SHAPES, Measured, Sizes

pytestmark = pytest.mark.usefixtures("home")

ENDS = {"base": (-85, 88), "shoulder": (-60, 82), "elbow": (-40, 120), "wrist": (-30, 121)}
ENDS |= {"hand": (-88, 87)}


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def tin_man() -> Path:
    """An arm that someone has set up here."""
    servos = [{"type": "pwm_servo", "channel": i} for i in range(6)]
    sizes = Sizes(shoulder=95, upper=140, lower=130, hand=130, thick=44, opening=50)
    folder = library.own_arms() / "tin-man"
    template.draw(folder, Measured("tin-man", "Tin Man", sizes, servos, ENDS, (0, 90)))
    return folder


def said(*words: str, code: int = 0) -> str:
    ended = CliRunner().invoke(app, words)
    assert ended.exit_code == code, ended.output
    return " ".join(ended.output.split())


def test_an_arm_goes_from_one_computer_to_another(
    here: Path, tin_man: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tin_man / "notes.txt").write_text("The key is under the mat.")
    text = said("profile", "export", "--arm", "tin-man", "--author", "Zoë: a maker")
    assert "Made the folder tin-man: arm.xml, profile.yaml" in text
    assert "given as: Zoë: a maker" in text
    assert "what others may do with it: CC0-1.0" in text
    assert sorted(file.name for file in (here / "tin-man").iterdir()) == ["arm.xml", "profile.yaml"]
    assert "is something called tin-man already" in said(
        "profile", "export", "--arm", "tin-man", code=2
    )

    monkeypatch.setenv("ROPACA_HOME", str(here / "another computer"))
    assert "Did you mean" not in said("profile", "import", "tinman", code=2)
    text = said("profile", "import", "tin-man")
    assert "Added Tin Man, by Zoë: a maker. Nobody has tested it on this computer." in text
    assert "ropaca setup --arm tin-man" in text
    assert library.arm("tin-man").profile.author == "Zoë: a maker"
    assert "an arm called tin-man already" in said("profile", "import", "./tin-man", code=2)


def test_nobody_exports_our_arm_as_their_own_by_accident(here: Path) -> None:
    text = said("profile", "export", "--author", "Zoë", code=2)
    assert "No arm is set up on this computer." in text
    assert list(here.iterdir()) == []


def test_an_arm_with_meshes_brings_them_and_its_licenses(here: Path) -> None:
    said("profile", "export", "--arm", "wx250s")
    before = library.arm("wx250s").file.parent
    for name in ("LICENSE", "assets/interbotix_black.png", "wx250s.xml"):
        assert (here / "wx250s" / name).read_bytes() == (before / name).read_bytes()


def test_a_model_that_uses_files_from_elsewhere_stays_here(here: Path) -> None:
    said("profile", "export", "--arm", "koch")
    (here / "koch" / "assets").rename(here / "assets")
    model = next((here / "koch").glob("*.xml"))
    model.write_text(model.read_text().replace('meshdir="assets"', 'meshdir="../assets"'))
    profile = here / "koch" / "profile.yaml"
    profile.write_text(profile.read_text().replace("model: koch", "model: my-koch", 1))
    said("profile", "validate", "./koch")
    assert "Move that into" in said("profile", "import", "./koch", code=2)
    assert not (library.own_arms() / "my-koch").exists()


def test_which_arms_setup_can_measure(tin_man: Path) -> None:
    for joints, shape in SHAPES.items():
        servos = [{"type": "pwm_servo", "channel": i} for i in range(joints + 1)]
        sizes = Sizes(shoulder=95, upper=140, lower=130, hand=130, thick=44, opening=50)
        ends = {name: ENDS.get(name, (-90, 90)) for name in shape}
        arm = Measured("an-arm", "An arm", sizes, servos, ends, (0, 90))
        assert template.is_like_ours(template.draw(tin_man.parent / str(joints), arm))
    assert not any(
        template.is_like_ours(library.arm(name)) for name in ("so101", "koch", "wx250s", "panda")
    )
    assert "setup` can measure such an arm" in said("profile", "validate", "tin-man")

    # In someone else's model, the elbow turns the other way.
    model = tin_man / "arm.xml"
    text = model.read_text()
    elbow = text.index('name="elbow"', text.index("<joint"))
    model.write_text(text[:elbow] + text[elbow:].replace('axis="0 1 0"', 'axis="0 -1 0"', 1))
    assert "setup` can't measure such an arm" in said("profile", "validate", "tin-man")


def test_a_mistake_in_a_profile(tin_man: Path) -> None:
    profile = yaml.safe_load((tin_man / "profile.yaml").read_text())
    profile["joints"][2]["limits_deg"] = [120, -40]
    (tin_man / "profile.yaml").write_text(yaml.safe_dump(profile, sort_keys=False))
    assert "limits_deg" in said("profile", "validate", "tin-man", code=2)
