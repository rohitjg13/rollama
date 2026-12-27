"""Finding out where a camera stands, from a printed sheet that the arm touches.

In this order: `sheet.pdf` to print, `camera.advice` and `camera.lens` for the lens, `camera.place`
for the camera above the sheet, `touch.fit` for the sheet in front of the arm, and
`camera.in_base` and `camera.locate` for the result and its check.
"""


class NotGoodEnough(Exception):
    """These pictures or touches can't give a good result. The text says what to do about it."""
