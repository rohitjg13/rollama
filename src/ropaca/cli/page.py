"""Shows what a camera sees in the browser, as a film.

The page can only show. Nothing that another program or a website sends to it has any effect, and
without the key in its address it answers nothing at all.
"""

import contextlib
import functools
import http.server
import secrets
import threading
import webbrowser
from collections.abc import Callable
from types import TracebackType
from typing import Self

import numpy as np
from numpy.typing import NDArray

from ropaca import APP_NAME
from ropaca.cameras import opencv

FRAME = b"--next\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n%s\r\n"
HTML = f"""<!DOCTYPE html>
<html lang="en">
<title>{APP_NAME}: live picture</title>
<style>body {{ margin: 0; background: #111 }}
img {{ width: 100vw; height: 100vh; object-fit: contain }}</style>
<img src="film" alt="What the camera sees. The terminal says what to do.">
""".encode()


class Page:
    def __init__(self, announce: Callable[[str], None], *, open_browser: bool = True) -> None:
        """`announce` gets the address."""
        self._frame, self._number, self._over = b"", 0, False
        self._news = threading.Condition()
        key, page = secrets.token_urlsafe(16), self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                kinds = {
                    f"/{key}/": "text/html; charset=utf-8",
                    f"/{key}/film": "multipart/x-mixed-replace; boundary=next",
                }
                if self.path not in kinds:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", kinds[self.path])
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                with contextlib.suppress(OSError):  # the browser was closed
                    if self.path.endswith("film"):
                        page._send_film(self.wfile.write)
                    else:
                        self.wfile.write(HTML)

            def log_message(self, format: str, *args: object) -> None:
                """The terminal is for the user."""

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, *_: object) -> None:
                """Someone has hung up."""

        self._server = Server(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.address = f"http://127.0.0.1:{self._server.server_address[1]}/{key}/"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()
        announce(self.address)
        if open_browser:
            webbrowser.open(self.address)

    def show(self, image: NDArray[np.uint8]) -> None:
        """The next picture, in RGB."""
        cv2 = opencv()
        frame = cv2.imencode(".jpg", cv2.cvtColor(image, cv2.COLOR_RGB2BGR))[1].tobytes()
        with self._news:
            self._frame, self._number = frame, self._number + 1
            self._news.notify_all()

    def _has_news(self, sent: int) -> bool:
        return self._over or self._number > sent

    def _send_film(self, write: Callable[[bytes], object]) -> None:
        sent = 0
        while not self._over:
            with self._news:
                self._news.wait_for(functools.partial(self._has_news, sent))
                frame, sent = self._frame, self._number
            # Browsers show a picture only once the next one begins, so send each of them twice.
            write(2 * (FRAME % (len(frame), frame)))

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        with self._news:
            self._over = True
            self._news.notify_all()
        self._server.shutdown()
        self._server.server_close()
