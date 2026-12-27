"""WebUI startup recovery for update runs that were cut off."""

from __future__ import annotations

import logging

from .command import CommandRunner
from .docker_cli import DockerCli
from .run_recovery import recover_cut_off_runs, report_cut_off_runs
from .web_models import WebSettings

LOGGER = logging.getLogger(__name__)


def recover_at_startup(settings: WebSettings) -> None:
    """Recover cut-off runs, or only report them in read-only mode.

    Runs before the schedulers and the first request, so no WebUI job can be
    changing the same services. A failure is logged and never stops startup.
    """
    db_path = settings.config.db_path
    try:
        if not settings.mutations_enabled:
            report_cut_off_runs(db_path, LOGGER, why="the WebUI is read-only")
            return
        recover_cut_off_runs(
            db_path,
            docker=DockerCli(runner=CommandRunner(env=settings.command_env)),
            log=LOGGER,
            owner_uid=settings.config.out_uid,
        )
    except Exception as exc:  # noqa: BLE001 - recovery must not stop startup.
        LOGGER.error(
            "Could not check the update history for updates that were cut off: "
            "%s. Check that services from an earlier update are running.",
            exc,
        )
