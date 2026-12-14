"""Tests for the updater's target-tag check running several lookups at once."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from wudup.command import CommandError, CommandResult
from wudup.updater_models import TagUpdate
from wudup.updater_preflight import validate_tag_manifests


def _command_error(image: str, stderr: str) -> CommandError:
    return CommandError(
        CommandResult(
            args=("docker", "manifest", "inspect", image),
            cwd=None,
            returncode=1,
            stderr=stderr,
        )
    )


class _TagCheckRunner:
    """The parts of the update runner that the tag preflight uses."""

    def __init__(self, updates: list[TagUpdate], throttled_once: set[str]) -> None:
        self.updates = updates
        self.throttled_once = set(throttled_once)
        self.inspected: list[str] = []
        self.messages: list[str] = []
        self._lock = threading.Lock()
        self.docker = SimpleNamespace(manifest_inspect=self._manifest_inspect)
        self.compose = SimpleNamespace(pull_rate_limit_retry_delays=(0.0,))
        self.options = SimpleNamespace(dry_run=True)
        self.log = SimpleNamespace(
            info=self.messages.append,
            warning=self.messages.append,
            error=self.messages.append,
        )

    def _tag_updates(self, _matches: object) -> list[TagUpdate]:
        return self.updates

    def _log_command_result(self, _result: CommandResult) -> None:
        return None

    def _manifest_inspect(self, image: str) -> None:
        with self._lock:
            self.inspected.append(image)
            throttled = image in self.throttled_once
            self.throttled_once.discard(image)
        # Later images answer first, so log order must come from input order.
        time.sleep(0.05 if image.endswith("app0:2") else 0.0)
        if throttled:
            raise _command_error(image, "toomanyrequests: slow down")


def test_updater_tag_check_logs_in_update_order_and_retries_throttled_tags() -> None:
    updates = [
        TagUpdate(f"repo/app{index}:1", "2", f"repo/app{index}:2", ("app",))
        for index in range(4)
    ]
    runner = _TagCheckRunner(updates, throttled_once={"repo/app2:2"})

    # A WebUI update job runs off the main thread; only then do checks overlap.
    with ThreadPoolExecutor(max_workers=1) as executor:
        assert executor.submit(validate_tag_manifests, runner, ()).result() is True

    assert runner.messages == [
        "Validated remote tag: repo/app0:1 -> repo/app0:2",
        "Validated remote tag: repo/app1:1 -> repo/app1:2",
        "Validated remote tag: repo/app3:1 -> repo/app3:2",
        (
            "The image registry is rate-limiting tag checks (too many requests) "
            "for 1 image(s). Waiting 0s before retry 1 of 1."
        ),
        "Validated remote tag: repo/app2:1 -> repo/app2:2",
    ]
    assert sorted(runner.inspected) == sorted(
        [update.new_image for update in updates] + ["repo/app2:2"]
    )
