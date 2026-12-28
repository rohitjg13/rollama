"""Finding out where a camera stands, from a printed sheet that the arm touches.

In this order: `sheet.pdf` to print, `camera.advice` and `camera.lens` for the lens, `camera.place`
for the camera above the sheet, `touch.fit` for the sheet in front of the arm, and
`camera.in_base` and `camera.locate` for the result and its check. If the sheet stays on the table,
`camera.remember` and then `camera.moved` before each run, for a camera that was moved.
"""


class NotGoodEnough(Exception):
    """These pictures or touches can't give a good result. The text says what to do about it."""


class NotSeen(NotGoodEnough):
    """Nobody can tell whether a camera was moved. The text says why, and has no full stop."""
