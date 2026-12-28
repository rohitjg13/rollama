import ast
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from ropaca import APP_NAME

SOURCE = Path(__file__).parents[1] / "src" / APP_NAME


def ropaca(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the installed command, as a user would."""
    command = Path(sys.executable).with_name("ropaca")
    return subprocess.run([command, *args], capture_output=True, text=True, timeout=30)


def test_version() -> None:
    result = ropaca("--version")
    assert result.returncode == 0
    assert result.stdout.strip() == f"ropaca {version('ropaca')}"


def test_the_name_is_written_in_one_place() -> None:
    """So that it can be changed. Docstrings don't count, and neither do the names of modules."""
    found = {
        part.value
        for file in SOURCE.rglob("*.py")
        for node in ast.walk(ast.parse(file.read_text()))
        for part in ast.iter_child_nodes(node)
        if isinstance(part, ast.Constant) and not isinstance(node, ast.Expr)
        if APP_NAME in str(part.value).lower()
    }
    assert found == {APP_NAME, f"{APP_NAME}.worker"}


def test_help_does_not_wait_for_the_simulator() -> None:
    """Or it would take seconds to appear."""
    code = "import sys, ropaca.cli; print({'mujoco', 'numpy', 'cv2'} & set(sys.modules))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.stdout.strip() == "set()", done.stderr


def test_h_is_short_for_help_everywhere() -> None:
    for words in ("", "demo", "skill new", "run", "run wave"):
        done = ropaca(*words.split(), "-h")
        assert (done.returncode, "Usage: ropaca" in done.stdout) == (0, True), done.stderr


def test_unknown_option_is_wrong_usage() -> None:
    assert ropaca("--no-such-option").returncode == 2
