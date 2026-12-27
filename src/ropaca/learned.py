"""What learned skills need besides ropaca: LeRobot in an environment of its own, and weights.

LeRobot can't share one with ropaca. It needs PyTorch, which is many times larger, and an older
OpenCV than real cameras do. Nothing here downloads anything unless `install` or `fetch` is called,
and whoever calls them has to ask first.
"""

import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

from ropaca import APP_NAME, folders
from ropaca.runtime.worker import WorkerFailed

# PyTorch for computers without an NVIDIA card. PyPI's own would bring 2.5 GB for one.
SMALLER = "https://download.pytorch.org/whl/cpu"

# Added up from the files that each of them really gets, in December 2026.
MAC, LINUX, NVIDIA = "250 MB", "400 MB", "3.2 GB"

# Runs in the new environment. Only data, never code, and without anyone's login.
FETCH = """
import sys
from huggingface_hub import snapshot_download
repository, commit, folder, only_look = sys.argv[1:]
found = snapshot_download(
    repository, revision=commit, local_dir=folder, token=False, dry_run=only_look == "yes",
    allow_patterns=["*.json", "*.safetensors"],
)
if only_look == "yes":
    print(sum(file.file_size for file in found))
"""


def python() -> str:
    """The Python that runs policies. Raises WorkerFailed if it isn't installed."""
    if not installed():
        raise WorkerFailed(
            f"LeRobot isn't installed yet. `{APP_NAME} run` in a terminal does that."
        )
    return str(_python())


def installed() -> bool:
    """Whether all of it is there, and in the versions that this ropaca wants."""
    try:
        return _receipt().read_text(encoding="utf-8") == _wanted().read_text(encoding="utf-8")
    except OSError:
        return False


def size() -> str:
    """What `install` downloads, about."""
    if _wanted().name == "learned-nvidia.txt":
        return NVIDIA
    return MAC if sys.platform == "darwin" else LINUX


def install() -> None:
    """Raises OSError if it doesn't work."""
    # Everything is pinned, with a hash of each file. Wheels only, as others run code to install.
    options = ["--require-hashes", "--only-binary", ":all:", "--extra-index-url", SMALLER]
    command = [str(_python()), "-m", "pip", "--disable-pip-version-check", "install", "-q"]
    try:
        venv.create(_folder(), clear=True, symlinks=os.name != "nt", with_pip=True)
        subprocess.run([*command, *options, "-r", str(_wanted())], check=True)  # noqa: S603
    except subprocess.CalledProcessError:
        raise OSError("LeRobot couldn't be installed. The reason may be above.") from None
    folders.write(_receipt(), _wanted().read_text(encoding="utf-8"))  # last, so it means all


def weights(skill: Path, where: str) -> Path:
    """The folder with a model. `where` is from the manifest. Raises WorkerFailed without one."""
    if where.startswith("./"):
        folder, why = skill / where, f"There is no folder {where} in the skill."
    else:
        folder = _downloaded(where)
        why = f"The model isn't downloaded yet. `{APP_NAME} run` in a terminal does that."
    if not folder.is_dir():
        raise WorkerFailed(why)
    return folder


def weights_size(where: str) -> int:
    """How many bytes `fetch` downloads. Raises OSError without a connection."""
    try:
        return int(_hub(where, only_look=True))
    except ValueError:
        raise OSError("Hugging Face didn't say how large the model is.") from None


def fetch(where: str) -> None:
    """Raises OSError if it doesn't work."""
    folder, new = _downloaded(where), _unfinished(where)
    _hub(where, only_look=False)
    shutil.rmtree(new / ".cache", ignore_errors=True)  # its notes about the download
    new.replace(folder)  # last, so that half a model never looks like a whole one


def _hub(where: str, *, only_look: bool) -> str:
    repository, _, commit = where.partition("@")
    words = [repository, commit, str(_unfinished(where)), "yes" if only_look else "no"]
    try:
        return subprocess.run(  # noqa: S603
            [python(), "-I", "-c", FETCH, *words],
            check=True,
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, "HF_HUB_DISABLE_TELEMETRY": "1"},
        ).stdout
    except subprocess.CalledProcessError:
        raise OSError("The model couldn't be downloaded. The reason is above.") from None


def _folder() -> Path:
    return folders.data() / "learned"


def _python() -> Path:
    return _folder() / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _receipt() -> Path:
    return _folder() / "installed.txt"


def _downloaded(where: str) -> Path:
    return folders.data() / "models" / where.replace("/", "--")


def _unfinished(where: str) -> Path:
    """Even looking at a model makes this folder."""
    folder = _downloaded(where)
    return folder.with_name(f"{folder.name}.new")


def _wanted() -> Path:
    nvidia = Path("/proc/driver/nvidia/version").exists()
    return Path(__file__).with_name("learned-nvidia.txt" if nvidia else "learned.txt")
