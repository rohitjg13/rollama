"""ROS moves an arm that belongs to ropaca, or only watches it. See ros/README.md.

Nothing here needs ROS, so ropaca's own tests use it as well, with a stand-in for ROS. What such a
stand-in needs is what `node.Ros` has.
"""

import itertools
import threading
import time

from ropaca_ros.server import Refused

ANSWERS = 30.0  # seconds. ropaca checks the whole movement before it says yes or no


class Order:
    """Something that ropaca was asked to do."""

    def __init__(self, tell, cancel):
        self._tell, self.cancel = tell, cancel  # `tell` hears the text of each progress
        self._begun, self._over = threading.Event(), threading.Event()
        self.success, self.code, self.why = False, "", ""

    def hear(self, message):
        kind = message["kind"]
        if kind == "progress":
            self._tell(message["text"])
        elif kind == "accepted":
            self._begun.set()
        elif kind == "ended":
            self.end(message["success"], message["code"], message["why"])
        else:
            self.end(False, message["code"], message["why"])

    def end(self, success, code, why):
        if not self._over.is_set():
            self.success, self.code, self.why = success, code, why
            self._over.set()

    def wait(self, cancelled=lambda: False):
        """Until it is over. Nobody knows how long a movement takes, but the first answer comes
        soon. `cancelled` is asked again and again."""
        until, told = time.monotonic() + ANSWERS, False
        while not self._over.wait(0.02):
            if cancelled() and not told:
                self.cancel()
                told = True
            if not self._begun.is_set() and time.monotonic() > until:
                self.end(False, "timeout", "ropaca doesn't answer.")


class Offering:
    """What one program of ropaca offers. ROS sees one arm at a time."""

    _taken = threading.Lock()

    def __init__(self, ros, say):
        self._ros, self._say, self._offer = ros, say, None
        self._numbers, self._orders = itertools.count(1), {}

    def answer(self, message):
        kind = message["kind"]
        if kind == "offer":
            if self._offer:
                raise Refused("in_use", "ropaca has offered its arm already.")
            if not self._taken.acquire(timeout=1):  # one that has just ended may need a moment
                raise Refused("in_use", "Another program of ropaca offers an arm to ROS already.")
            try:
                self._ros.show(message, self)
            except BaseException:
                self._taken.release()
                raise
            self._offer = message
            return "done", {}
        if self._offer is None:
            raise Refused("not_ready", "ropaca hasn't offered an arm yet.")
        if kind == "state":
            self._ros.publish(message["joints"], message["gripper"])
        elif order := self._orders.get(message.get("number")):
            order.hear(message)
        return None

    def order(self, kind, tell=lambda text: None, **fields):
        """Ask ropaca for something. Someone has to wait for what comes back."""
        number = next(self._numbers)
        order = Order(tell, lambda: self._send(order, "cancel", number=number))
        self._orders[number] = order
        self._send(order, kind, number=number, **fields)
        return order

    def _send(self, order, kind, **fields):
        try:
            self._say(kind, **fields)
        except OSError:
            order.end(False, "hardware_fault", "The connection to ropaca broke off.")

    def close(self):
        """ropaca has gone, and its arm stands still."""
        for order in self._orders.values():
            order.end(False, "hardware_fault", "ropaca has ended.")
        if self._offer:
            self._offer = None
            self._ros.hide()
            self._taken.release()
