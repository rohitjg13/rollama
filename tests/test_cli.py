import ast
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from rollama import APP_NAME

SOURCE = Path(__file__).parents[1] / "src" / APP_NAME


def rollama(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the installed command, as a user would."""
    command = Path(sys.executable).with_name("rollama")
    return subprocess.run([command, *args], capture_output=True, text=True, timeout=30)


def test_version() -> None:
    result = rollama("--version")
    assert result.returncode == 0
    assert result.stdout.strip() == f"rollama {version('rollama')}"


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


def test_unknown_option_is_wrong_usage() -> None:
    assert rollama("--no-such-option").returncode == 2
