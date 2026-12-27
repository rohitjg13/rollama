"""The sheet to print: a chessboard with a small code in every white square, and points to touch.

The codes tell the squares apart, so a part of the board is enough to know where the rest is. This
kind of board is called ChArUco.

Its frame has the origin in the middle of the board, +x to the right, +y to the top of the page and
+z out of the paper. In metres, as everywhere.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from ropaca import APP_NAME
from ropaca.cameras import opencv
from ropaca.perception import pictures
from ropaca.types import Array

type Paper = Literal["a4", "letter"]

# Few and large squares, so that a camera with 640 x 480 pixels can read the codes from 1 m away.
COLUMNS, ROWS = 5, 6
SQUARE, CODE = 0.036, 0.027
CORNERS = (COLUMNS - 1) * (ROWS - 1)


def _middle(column: int, row: int) -> tuple[float, float]:
    """The middle of a square, counted from the top left. A square is black if the sum is even."""
    return (column - (COLUMNS - 1) / 2) * SQUARE, ((ROWS - 1) / 2 - row) * SQUARE


# Where the arm touches the sheet: in black squares that are far apart, because then a small mistake
# turns the sheet by less.
POINTS = {
    "A": _middle(0, 0),
    "B": _middle(4, 0),
    "C": _middle(2, 2),
    "D": _middle(0, 4),
    "E": _middle(3, 5),
    "F": _middle(4, 4),
}
CHECK = "F"  # not for the calibration, but for the check after it

# In millimetres. The board fits on both kinds of paper, and no printer has to print near the edge.
SIZES: dict[Paper, tuple[float, float]] = {"a4": (210, 297), "letter": (215.9, 279.4)}
MARGIN = 13
POINT = 72 / 25.4  # PDF's own unit, for each millimetre
BLACK, WHITE = 0, 1

TEXT = (
    'Print this page at 100 % or "actual size", and not with "fit to page". Then measure the line',
    "above. If it isn't exactly 100 mm long, the arm will miss things: look for the scale in the",
    "print window, and print the page again. The sheet also has to be flat. Hold it against a book",
    f"for the camera's first pictures. When {APP_NAME} asks for it, tape it to the table without",
    "the book.",
)


@dataclass(frozen=True)
class Seen:
    """The corners between the squares that are visible in one picture."""

    width: int  # of the picture
    height: int
    corners: Array  # where they are on the sheet: n x 2
    pixels: Array  # and in the picture: n x 2
    blur: float  # how many pixels it takes from black to white


def see(image: NDArray[np.uint8]) -> Seen | None:
    """Finds the board in a picture (RGB), even if a part of it is hidden. None if it can't."""
    cv2, board = opencv(), _board()
    options = cv2.aruco.CharucoParameters()
    options.tryRefineMarkers = True  # finds many more codes that are only a few pixels wide
    grey = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = grey.shape
    zoom = max(1, round(1280 / width))
    large = cv2.resize(grey, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
    places, numbers, _, _ = cv2.aruco.CharucoDetector(board, options).detectBoard(large)
    # With fewer, or if all are on one line, nobody can tell how the sheet lies.
    if numbers is None or len(numbers) < 6 or board.checkCharucoCornersCollinear(numbers):
        return None
    pixels = (places.reshape(-1, 2).astype(float) + 0.5) / zoom - 0.5
    corners = _on_sheet(board.getChessboardCorners())[numbers.ravel()]
    return Seen(width, height, corners, pixels, _blur(grey, corners, pixels))


def pairs(corners: Array, others: Array, apart: tuple[float, float] = (0, 0)) -> Any:
    """Which corners have one of the others at this distance from them: the numbers of both."""
    return np.nonzero(np.linalg.norm(corners[:, None] + apart - others, axis=2) < SQUARE / 100)


def _blur(grey: NDArray[np.uint8], corners: Array, pixels: Array) -> float:
    """Looks across the edge between every two neighbouring corners. A hand that moves only blurs
    the edges in one direction, so the worse of the two directions counts."""
    offsets = np.linspace(-1, 1, 25) * max(3, grey.shape[1] / 200)
    worst = 0.0
    for way in ((SQUARE, 0), (0, SQUARE)):
        start, end = pairs(corners, corners, way)
        if not len(start):
            continue
        along = pixels[end] - pixels[start]
        across = np.column_stack([-along[:, 1], along[:, 0]])
        across /= np.linalg.norm(across, axis=1, keepdims=True)
        middle = (pixels[start] + pixels[end]) / 2
        places = middle[:, None] + offsets[:, None] * across[:, None]
        light = pictures.sample(grey[..., None].astype(np.float32), places)[..., 0]
        steepest = abs(np.diff(light, axis=1)).max(axis=1) / (offsets[1] - offsets[0])
        worst = max(worst, float(np.median(np.ptp(light, axis=1) / (steepest + 1e-6))))
    return worst


def _board() -> Any:
    cv2 = opencv()
    codes = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    return cv2.aruco.CharucoBoard((COLUMNS, ROWS), SQUARE, CODE, codes)


def _on_sheet(places: Any) -> Array:
    """From OpenCV's frame for a board, which begins at the top left with +y down."""
    x, y = np.asarray(places, dtype=float)[:, :2].T
    return np.column_stack([x - COLUMNS * SQUARE / 2, ROWS * SQUARE / 2 - y])


# --- The page -------------------------------------------------------------------------------------


def pdf(paper: Paper) -> bytes:
    """One page, drawn to scale."""
    board = _board()
    width, height = SIZES[paper]
    square, code, cell = 1000 * SQUARE, 1000 * CODE, 1000 * CODE / 6
    # In millimetres from the bottom left of the page, as in every PDF.
    middle = np.array([width / 2, height - MARGIN - ROWS * square / 2])
    left, bottom = middle - (COLUMNS * square / 2, ROWS * square / 2)

    def boxes(centres: Iterable[Any], wide: float, high: float) -> Array:
        """The left, the bottom, the width and the height of each."""
        size = np.array([wide, high])
        return np.array([[*(middle + 1000 * np.array(c) - size / 2), *size] for c in centres])

    black = [_middle(x, y) for y in range(ROWS) for x in range(COLUMNS) if (x + y) % 2 == 0]
    codes = _on_sheet(np.mean(board.getObjPoints(), axis=1))
    # A code is a black square with 4 x 4 cells in it, and some of them are white.
    cells = [
        centre + CODE / 6 * np.array([column - 1.5, 1.5 - row])
        for number, centre in zip(board.getIds(), codes, strict=True)
        for row, column in np.argwhere(board.getDictionary().getMarkerBits(int(number)))
    ]
    crosses = np.vstack([boxes(POINTS.values(), 14, 0.5), boxes(POINTS.values(), 0.5, 14)])
    start, line = width / 2 - 50, bottom - 11
    ruler = [(start - 0.1, line - 0.1, 100.2, 0.2)]
    ruler += [(start + 10 * i - 0.1, line, 0.2, 2.5 if i % 5 else 4) for i in range(11)]
    drawing = [
        f"{POINT} 0 0 {POINT} 0 0 cm",  # from here on, everything is in millimetres
        _fill(BLACK, boxes(black, square, square)),
        _fill(BLACK, boxes(codes, code, code)),
        _fill(WHITE, boxes(cells, cell, cell)),
        _fill(WHITE, crosses),
        _fill(BLACK, ruler),
        *(
            _write(letter, middle + 1000 * np.array(place) + 3, 8, WHITE)
            for letter, place in POINTS.items()
        ),
        _write("0", (start - 5, line)),
        _write("100 mm", (start + 102, line)),
        *(_write(text, (left, line - 7 - 4.5 * i)) for i, text in enumerate(TEXT)),
    ]
    return _file(width * POINT, height * POINT, "\n".join(drawing).encode("ascii"))


def _fill(colour: int, boxes: Iterable[Any]) -> str:
    """All in one go, or thin lines would show between boxes that touch."""
    return f"{colour} g {' '.join('{:.3f} {:.3f} {:.3f} {:.3f} re'.format(*b) for b in boxes)} f"


def _write(text: str, place: Any, size: float = 3.5, colour: int = BLACK) -> str:
    x, y = place
    text = text.replace("(", r"\(").replace(")", r"\)")
    return f"BT {colour} g /F {size} Tf {x:.3f} {y:.3f} Td ({text}) Tj ET"


def _file(width: float, height: float, drawing: bytes) -> bytes:
    parts = [
        # Asks the program that prints it not to change the size. Not every one listens.
        b"<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None >> >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.3f %.3f] /Contents 4 0 R "
        b"/Resources << /Font << /F 5 0 R >> >> >>" % (width, height),
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(drawing), drawing),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    file, table = b"%PDF-1.7\n", b""
    for number, part in enumerate(parts, 1):
        table += b"%010d 00000 n \n" % len(file)
        file += b"%d 0 obj\n%s\nendobj\n" % (number, part)
    return file + (
        b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\n"
        b"startxref\n%d\n%%%%EOF\n" % (len(parts) + 1, table, len(parts) + 1, len(file))
    )
