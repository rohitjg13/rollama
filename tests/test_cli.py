import subprocess
import sys
from importlib.metadata import version
from pathlib import Path


def rollama(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the installed command, as a user would."""
    command = Path(sys.executable).with_name("rollama")
    return subprocess.run([command, *args], capture_output=True, text=True, timeout=30)


def test_version() -> None:
    result = rollama("--version")
    assert result.returncode == 0
    assert result.stdout.strip() == f"rollama {version('rollama')}"


def test_unknown_option_is_wrong_usage() -> None:
    assert rollama("--no-such-option").returncode == 2
