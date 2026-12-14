"""Run independent read-only lookups a few at a time.

Only for work that reads: registry tag checks and Compose renders. Each lookup
still runs in full; nothing is cached, so results are as fresh as running them
one after another. Results come back in input order, so callers log and report
exactly as before.
"""

from __future__ import annotations

import contextvars
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

_Item = TypeVar("_Item")
_Result = TypeVar("_Result")

# Kept low so a plan does not trigger registry throttling by itself.
REGISTRY_CHECK_WORKERS = 4
COMPOSE_RENDER_WORKERS = 8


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
    """

    if len(items) <= 1 or max_workers <= 1:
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
