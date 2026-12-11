"""Stack update state records for updater lifecycle execution."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .command import CommandError
from .compose import ComposeStack
from .updater_models import (
    AppliedDigestPinUpdate,
    AppliedDigestUnpinUpdate,
    AppliedTagUpdate,
    DigestPinUpdate,
    DigestUnpinUpdate,
    ImageState,
    Match,
    TagStreamUpdate,
    TagUpdate,
    UpdateScope,
)


class _RunnerDelegatingMixin:
    """Base for StackLifecycleExecutor mixins, which read runner state through it."""

    if TYPE_CHECKING:
        # StackLifecycleExecutor forwards other attributes to the updater runner.
        def __getattr__(self, name: str) -> Any: ...


@dataclass
class _StackUpdateState:
    stack: ComposeStack
    matches: Sequence[Match]
    scope: UpdateScope
    current_stack: ComposeStack
    images: tuple[str, ...]
    before: dict[str, ImageState]
    after: dict[str, ImageState]
    digest_pin_updates: tuple[DigestPinUpdate, ...]
    digest_unpin_updates: tuple[DigestUnpinUpdate, ...]
    compose_tag_updates: tuple[TagUpdate, ...]
    tag_stream_updates: tuple[TagStreamUpdate, ...] = ()
    applied_tags: tuple[AppliedTagUpdate, ...] = ()
    applied_digest_pins: tuple[AppliedDigestPinUpdate, ...] = ()
    applied_digest_unpins: tuple[AppliedDigestUnpinUpdate, ...] = ()
    compose_backup: Path | None = None
    compose_written_hashes: list[str] = field(default_factory=list)
    compose_restored: bool = False
    previous_container_images: dict[str, frozenset[str]] = field(default_factory=dict)
    """Image IDs each service's containers ran before the recreate, where known."""
    recreate_started: bool = False
    """Containers may have changed, so a rollback has to bring services back."""
    health_verified: bool = False
    """The rewritten Compose file passed the health gate and must be kept."""
    running_services: tuple[str, ...] = ()
    stopped_services: tuple[str, ...] = ()
    start_failed_services: tuple[str, ...] = ()
    """Running services whose created container failed to start before."""

    @property
    def services(self) -> tuple[str, ...] | None:
        return self.scope.services

    @property
    def pull_services(self) -> tuple[str, ...] | None:
        return self.scope.pull_services

    @property
    def stop_services(self) -> tuple[str, ...] | None:
        return (
            self.scope.stop_services
            if self.scope.stop_services is not None
            else self.scope.services
        )

    @property
    def service_scoped(self) -> bool:
        return self.services is not None

    @property
    def services_label(self) -> str:
        return " ".join(self.services or ())

    @property
    def running_stop_services(self) -> tuple[str, ...]:
        running = set(self.running_services)
        return tuple(
            service for service in (self.stop_services or ()) if service in running
        )

    @property
    def compose_rewrite_applied(self) -> bool:
        # A recorded write counts even when the rewrite call then raised, for
        # example when the directory sync failed after the file was replaced.
        return bool(
            self.compose_written_hashes
            or self.applied_tags
            or self.applied_digest_pins
            or self.applied_digest_unpins
        )


@dataclass(frozen=True)
class _StopResult:
    failed: bool = False
    error: CommandError | None = None
    phase: str = "stop"
