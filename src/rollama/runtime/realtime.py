"""Keeps the control loop of a real arm on time."""

import contextlib
import ctypes
import os
import sys
from collections.abc import Iterator

from rollama.types import TICK


@contextlib.contextmanager
def punctual() -> Iterator[None]:
    """Ask the system to wake this thread on time. Without it, macOS is up to 10 ms late.

    It needs no special rights. Where the system says no, the loop still works, only less evenly.
    """
    # Python lets one thread run at a time, and by default for 5 ms before another gets its turn.
    before = sys.getswitchinterval()
    sys.setswitchinterval(0.0005)
    try:
        if sys.platform == "darwin":
            _ask_macos()
        elif sys.platform == "linux":
            with contextlib.suppress(PermissionError):
                os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(10))
        yield
    finally:
        sys.setswitchinterval(before)


def _ask_macos() -> None:
    """The policy that audio programs use: every tick, a little work, done by the middle of it."""
    system = ctypes.CDLL(None)
    system.pthread_self.restype = ctypes.c_void_p
    system.pthread_mach_thread_np.argtypes = [ctypes.c_void_p]
    scale = (ctypes.c_uint32 * 2)()
    system.mach_timebase_info(scale)
    period, work, deadline = (
        int(seconds * 1e9 * scale[1] / scale[0]) for seconds in (TICK, TICK / 4, TICK / 2)
    )
    policy = (ctypes.c_uint32 * 4)(period, work, deadline, True)
    time_constraint = 2  # THREAD_TIME_CONSTRAINT_POLICY in <mach/thread_policy.h>
    thread = system.pthread_mach_thread_np(system.pthread_self())
    system.thread_policy_set(thread, time_constraint, policy, len(policy))
