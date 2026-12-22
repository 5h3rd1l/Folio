"""Suspend-aware waits for the two local workers. Never wake a sleeping machine."""

import asyncio
import os
import time


async def wait_for_work(signal: asyncio.Event, seconds: float | None) -> None:
    if seconds is None:
        await signal.wait()
        return
    if seconds <= 0 or signal.is_set():
        return
    if hasattr(os, "timerfd_create") and hasattr(time, "CLOCK_BOOTTIME"):
        loop = asyncio.get_running_loop()
        fd = None
        try:
            fd = os.timerfd_create(time.CLOCK_BOOTTIME, flags=os.TFD_NONBLOCK)
            os.timerfd_settime(fd, initial=max(seconds, 0.001))
            loop.add_reader(fd, signal.set)
        except (OSError, NotImplementedError):
            if fd is not None:
                os.close(fd)
        else:
            try:
                await signal.wait()
            finally:
                loop.remove_reader(fd)
                os.close(fd)
            return
    try:
        await asyncio.wait_for(signal.wait(), seconds)
    except TimeoutError:
        pass
