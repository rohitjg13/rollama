"""What learned skills need besides ropaca: LeRobot in an environment of its own, and weights.
Recording and training happen there too.

LeRobot can't share one with ropaca. It needs PyTorch, which is many times larger, and an older
OpenCV than real cameras do. Nothing here downloads anything unless `install` or `fetch` is called,
and whoever calls them has to ask first.
"""

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import venv
from collections.abc import Iterator
from pathlib import Path

import ropaca
from ropaca import APP_NAME, folders
from ropaca.runtime.worker import WorkerFailed, lend

# PyTorch for computers without an NVIDIA card. PyPI's own would bring 2.5 GB for one.
SMALLER = "https://download.pytorch.org/whl/cpu"

# Added up from the files that each of them really gets, in December 2026.
MAC, LINUX, NVIDIA = "250 MB", "400 MB", "3.2 GB"
# For recording and training, on top of that.
MORE = "80 MB" if sys.platform == "darwin" else "120 MB"

TRAINING = Path(__file__).with_name("training.txt")

# LeRobot 0.7.1 gives argparse types such as `X | None`, and makes all of them `str` right after
# that. Python 3.14 refuses them first, so this does it at once. Without it, nothing of LeRobot
# starts there. It can go once LeRobot runs with 3.14 by itself.
MENDED = """\
import argparse

add = argparse._ActionsContainer.add_argument


def add_argument(self, *names, **options):
    if "type" in options and not callable(options["type"]):
        options["type"] = str
    return add(self, *names, **options)


argparse._ActionsContainer.add_argument = add_argument
"""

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
    _mend()
    return str(_python())


def installed(*, training: bool = False) -> bool:
    """Whether all of it is there, and in the versions that this ropaca wants."""
    lists = {_receipt(): _wanted(), **({_receipt("training"): TRAINING} if training else {})}
    try:
        return all(
            receipt.read_text(encoding="utf-8") == wanted.read_text(encoding="utf-8")
            for receipt, wanted in lists.items()
        )
    except OSError:
        return False


def size() -> str:
    """What `install` downloads, about."""
    if _wanted().name == "learned-nvidia.txt":
        return NVIDIA
    return MAC if sys.platform == "darwin" else LINUX


def install() -> None:
    """Raises OSError if it doesn't work."""
    try:
        venv.create(_folder(), clear=True, symlinks=os.name != "nt", with_pip=True)
    except subprocess.CalledProcessError:
        raise OSError("LeRobot's folder couldn't be made. The reason may be above.") from None
    _install(_wanted(), _receipt(), "--extra-index-url", SMALLER)


def too_new() -> bool:
    """Whether networks run here, but LeRobot can't record or train. For Linux, one of its parts
    (rustypot) isn't made for Python 3.14 yet."""
    made = (_folder() / "lib/python3.14").is_dir() if installed() else sys.version_info >= (3, 14)
    return sys.platform == "linux" and made


def install_training() -> None:
    """On top of `install`. Raises OSError if it doesn't work."""
    _install(TRAINING, _receipt("training"), "--no-deps")


def _install(wanted: Path, receipt: Path, *more: str) -> None:
    # Everything is pinned, with a hash of each file. Wheels only, as others run code to install.
    options = ["--require-hashes", "--only-binary", ":all:", *more, "-r", str(wanted)]
    command = [str(_python()), "-m", "pip", "--disable-pip-version-check", "install", "-q"]
    try:
        subprocess.run([*command, *options], check=True)  # noqa: S603
    except subprocess.CalledProcessError:
        raise OSError(
            "LeRobot couldn't be installed. The reason may be above. If it was the connection, run "
            "the same command again."
        ) from None
    folders.write(receipt, wanted.read_text(encoding="utf-8"))  # last, so it means all


def program(name: str) -> str:
    """One of LeRobot's own programs."""
    _mend()
    return str(_python().with_name(f"{name}.exe" if os.name == "nt" else name))


@contextlib.contextmanager
def surroundings() -> Iterator[dict[str, str]]:
    """The environment variables with which LeRobot's programs find this very ropaca and its plugin,
    and can't reach Hugging Face, whatever their options say."""
    plugin = f"lerobot_robot_{APP_NAME}"
    with tempfile.TemporaryDirectory(prefix=f"{APP_NAME}-") as folder:
        lend(Path(folder), Path(ropaca.__file__).parent)
        lend(Path(folder), folders.built_in(plugin) / plugin)
        yield {**os.environ, "PYTHONPATH": folder, "HF_HUB_OFFLINE": "1", "SVT_LOG": "1"}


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
            env={
                **os.environ,
                "HF_HUB_DISABLE_TELEMETRY": "1",
                "HF_HUB_VERBOSITY": "error",  # it would ask for a login that nobody needs here
                "HF_HUB_DISABLE_PROGRESS_BARS": "1" if only_look else "0",
            },
        ).stdout
    except subprocess.CalledProcessError:
        raise OSError("The model couldn't be downloaded. The reason is above.") from None


def _folder() -> Path:
    return folders.data() / "learned"


def _python() -> Path:
    return _folder() / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _mend() -> None:
    """Also what an older ropaca has installed. Python runs a `.pth` file whenever it starts."""
    name = f"{APP_NAME}_mended"
    for packages in _folder().glob("lib/python*/site-packages"):
        if not (packages / f"{name}.pth").exists():
            folders.write(packages / f"{name}.py", MENDED)
            folders.write(packages / f"{name}.pth", f"import {name}\n")


def _receipt(what: str = "installed") -> Path:
    return _folder() / f"{what}.txt"


def _downloaded(where: str) -> Path:
    return folders.data() / "models" / where.replace("/", "--")


def _unfinished(where: str) -> Path:
    """Even looking at a model makes this folder."""
    folder = _downloaded(where)
    return folder.with_name(f"{folder.name}.new")


def _wanted() -> Path:
    nvidia = Path("/proc/driver/nvidia/version").exists()
    return Path(__file__).with_name("learned-nvidia.txt" if nvidia else "learned.txt")
