"""Run independent read-only lookups a few at a time.

Only for work that reads: registry tag checks and Compose renders. Each lookup
still runs in full; nothing is cached, so results are as fresh as running them
one after another. Results come back in input order, so callers log and report
exactly as before. Lookups overlap only off the main thread and off threads
that asked for one at a time; see ``map_in_order``.
"""

from __future__ import annotations

import contextvars
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

_Item = TypeVar("_Item")
_Result = TypeVar("_Result")

# Kept low so a plan does not trigger registry throttling by itself.
REGISTRY_CHECK_WORKERS = 4
COMPOSE_RENDER_WORKERS = 8

_thread_state = threading.local()


def run_lookups_one_at_a_time_on_this_thread() -> None:
    """Make every later ``map_in_order`` call on this thread run in sequence.

    For background daemon threads such as the auto-update scheduler. Python
    waits for pool workers before it exits, so a stalled lookup started from
    such a thread would hold up shutdown; run directly on the daemon thread, it
    cannot.
    """

    _thread_state.one_at_a_time = True


def map_in_order(
    function: Callable[[_Item], _Result],
    items: Sequence[_Item],
    *,
    max_workers: int,
) -> list[_Result]:
    """Return ``function(item)`` for each item, in input order.

    The first exception, in input order, is raised after the lookups already
    running finish; lookups not yet started are dropped. Each worker runs in a
    copy of the caller's context, so WebUI request timing and per-request read
    reuse keep working.

    On the main thread the lookups run one after another. That is where the
    CLI updater receives Ctrl+C and stop signals, and an interrupt there must
    end the one running command at once rather than wait for several. WebUI
    requests and update jobs run on other threads and get the speed-up. A
    thread that called ``run_lookups_one_at_a_time_on_this_thread`` also runs
    them one after another.
    """

    if (
        len(items) <= 1
        or max_workers <= 1
        or threading.current_thread() is threading.main_thread()
        or getattr(_thread_state, "one_at_a_time", False)
    ):
        return [function(item) for item in items]
    executor = ThreadPoolExecutor(
        max_workers=min(max_workers, len(items)),
        thread_name_prefix="wudup-read",
    )
    try:
        futures = [
            executor.submit(contextvars.copy_context().run, function, item)
            for item in items
        ]
        return [future.result() for future in futures]
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
