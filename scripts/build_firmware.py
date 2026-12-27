"""Builds the program for the ESP32, as the one file that `ropaca flash` puts on a board.

    uv run scripts/build_firmware.py           # build it into the package
    uv run scripts/build_firmware.py --check   # or only see whether the package has the right one

The first time, PlatformIO fetches Espressif's tools, about 3 GB. They go to PLATFORMIO_CORE_DIR.
"""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
IMAGE = ROOT / "src/ropaca/firmware/esp32.bin"
BUILT = ROOT / "firmware/.pio/build/esp32"
# A test compares this with the source, because a build takes too long to do it in every test run.
BUILT_FROM = ROOT / "firmware/built-from.txt"
SETTINGS = (
    "CMakeLists.txt",
    "in_order.py",
    "partitions.csv",
    "platformio.ini",
    "sdkconfig.defaults",
)
PLACES = {"bootloader": 0x1000, "partitions": 0x8000, "firmware": 0x10000}


def fingerprint() -> str:
    """Of everything that the program is made from."""
    files = [ROOT / "firmware" / name for name in SETTINGS]
    for folder in ("src", "lib"):
        files += sorted(path for path in (ROOT / "firmware" / folder).rglob("*") if path.is_file())
    return hashlib.sha256(b"".join(path.read_bytes() for path in files)).hexdigest()


def build() -> bytes:
    platformio = ["uvx", "--from", "platformio==6.2.0", "pio", "run", "-d", str(ROOT / "firmware")]
    # Without the setting, it reports what it does to its makers.
    environment = {**os.environ, "PLATFORMIO_SETTING_ENABLE_TELEMETRY": "no"}
    subprocess.run(platformio, check=True, env=environment)  # noqa: S603 - nothing is made up
    image = bytearray()
    for name, place in PLACES.items():
        image += b"\xff" * (place - len(image))
        image += (BUILT / f"{name}.bin").read_bytes()
    return bytes(image)


def without_checksums(image: bytes) -> bytes:
    """What has to be the same wherever it is built. The program contains a checksum of its debug
    file, which knows the folder. The checksums at its end are about that one, too."""
    debug_file = PLACES["firmware"] + 0xB0
    return image[:debug_file] + image[debug_file + 32 : -33]


if __name__ == "__main__":
    image = build()
    if "--check" not in sys.argv:
        IMAGE.write_bytes(image)
        BUILT_FROM.write_text(fingerprint() + "\n")
    elif (new := without_checksums(image)) != (old := without_checksums(IMAGE.read_bytes())):
        other = sum(a != b for a, b in zip(new, old, strict=False)) + abs(len(new) - len(old))
        name = IMAGE.relative_to(ROOT)
        sys.exit(f"{name} isn't what this builds: {other} bytes differ. Build it again.")
    print(f"{len(image) / 1000:.0f} kB")
