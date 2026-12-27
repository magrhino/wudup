"""Find update runs that were cut off, close them, and start what they stopped.

A running update records, in its ``update_runs`` metadata, the containers it is
about to stop and the Compose backup it holds. Once the stack is finished, only
containers the run could not bring back stay recorded, so what remains says
exactly what a killed or failed run left behind. Only that record allows a service to be started again; anything else
that is stopped was stopped by the operator and stays that way.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from .command import CommandError
from .compose import ComposeCli, ComposeStack
from .db import SERVICE_UPDATE_RUN_MODES, connect_db, init_db, utc_timestamp
from .docker_cli import ContainerRunState, DockerCli
from .run_lock import RunLock, RunLockUnknown, run_lock_is_dead, take_over_run_lock

RUN_ABANDONED_REASON = "run-abandoned"
_LOCK_KEY = "run_lock"
_STACKS_KEY = "unfinished_stacks"
# A run without a usable lock (recorded by an older WUDup, or on a filesystem
# without locks) is only taken for dead once no update could still be running.
_UNLOCKED_RUN_MAX_AGE = timedelta(hours=24)
# A container that stopped later than this after the record was written was
# stopped by something other than the run.
_STOP_WINDOW = timedelta(minutes=10)
_INSPECT_TIMEOUT_SECONDS = 15.0
_START_TIMEOUT_SECONDS = 60.0


class RecoveryLog(Protocol):
    """The part of the updater and standard loggers used here."""

    def info(self, message: str, /) -> None: ...

    def warning(self, message: str, /) -> None: ...

    def error(self, message: str, /) -> None: ...


def run_metadata(metadata_json: str, lock: RunLock | None) -> str:
    """Return a new run's metadata with its lock recorded."""
    metadata = _json_object(metadata_json)
    metadata[_LOCK_KEY] = "" if lock is None else lock.token
    return json.dumps(metadata, sort_keys=True)


def record_compose_backup(
    conn: sqlite3.Connection, run_id: int, stack: ComposeStack, backup: Path
) -> None:
    """Record the previous Compose file before the run rewrites it."""

    def change(entry: dict[str, Any]) -> None:
        entry["compose_backup"] = backup.name

    _change_stack(conn, run_id, stack, change)


def record_running_containers(
    conn: sqlite3.Connection,
    run_id: int,
    stack: ComposeStack,
    services: Iterable[str],
    docker: DockerCli,
    *,
    pausing: bool = False,
) -> None:
    """Record the running containers the run is about to stop, pause or replace.

    Raises when Docker or the database fails; the caller must then not stop
    anything.
    """
    wanted = set(services)
    containers = [
        {
            "service": state.service,
            "id": state.id,
            "started_at": state.started_at,
            # Docker also calls a paused container running. Recreating it stops
            # it, but a container the operator paused must not be unpaused.
            "paused": state.status == "paused",
        }
        for state in docker.compose_project_run_states(stack.project_name, wanted)
        if state.running
    ]

    def change(entry: dict[str, Any]) -> None:
        recorded = {container["service"] for container in containers}
        # An earlier step of this run may have failed to bring others back.
        kept = [
            container
            for container in entry.get("containers", ())
            if container["service"] not in recorded
        ]
        entry["recorded_at"] = utc_timestamp()
        entry["containers"] = [*kept, *containers]
        entry["pausing"] = pausing

    if containers:
        _change_stack(conn, run_id, stack, change)


def clear_stack(conn: sqlite3.Connection, run_id: int, stack: ComposeStack) -> None:
    """Forget a stack the run finished with."""
    _change_stack(conn, run_id, stack, None)


def finish_stack(
    conn: sqlite3.Connection, run_id: int, stack: ComposeStack, docker: DockerCli
) -> tuple[str, ...]:
    """Forget a finished stack, except containers the run left down.

    Returns the services that stay recorded, so a later run starts them. Raises
    when Docker cannot be asked; the whole record is then kept.
    """
    run = _load_run(conn, run_id)
    stacks = [] if run is None else run.stacks
    entry = next((item for item in stacks if _is_entry_for(item, stack)), None)
    if entry is None or not entry.get("containers"):
        clear_stack(conn, run_id, stack)
        return ()
    if "compose_backup" in entry:
        # The run itself has kept, restored or reported the Compose file.
        _change_stack(conn, run_id, stack, lambda item: item.pop("compose_backup"))
    states = docker.compose_project_run_states(
        entry["project_name"],
        {container["service"] for container in entry["containers"]},
        timeout_seconds=_INSPECT_TIMEOUT_SECONDS,
    )
    down = [
        container
        for container in entry["containers"]
        if _container_to_start(container, entry, states) is not None
        or _has_only_stopped_duplicates(container, states)
    ]
    if not down:
        clear_stack(conn, run_id, stack)
        return ()
    _change_stack(conn, run_id, stack, lambda item: item.update(containers=down))
    return tuple(container["service"] for container in down)


def services_awaiting_restart(
    conn: sqlite3.Connection, stack: ComposeStack, services: Iterable[str]
) -> tuple[str, ...]:
    """Return services an update stopped and has not brought back."""
    held = {
        container["service"]
        for run in _load_runs(conn)
        for entry in run.stacks
        if entry["project_name"] == stack.project_name
        for container in entry.get("containers", ())
    }
    return tuple(service for service in services if service in held)


@dataclass
class _Run:
    id: int
    started_at: str
    finished: bool
    metadata: dict[str, Any]
    stored_metadata: str = field(repr=False)
    lock: RunLock | None = field(default=None, repr=False)

    @property
    def stacks(self) -> list[dict[str, Any]]:
        stacks = self.metadata.get(_STACKS_KEY)
        return stacks if isinstance(stacks, list) else []


def report_cut_off_runs(db_path: Path, log: RecoveryLog, *, why: str) -> None:
    """Log runs that need recovery and ``why`` nothing was done about them."""
    if not _database_exists(db_path):
        return
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
        conn.row_factory = sqlite3.Row
        for run in _load_runs(conn):
            if not run.finished and not _is_dead(db_path, run):
                continue
            services = _service_names(run)
            if run.finished and not services:
                continue
            message = (
                f"Update run {run.id} failed."
                if run.finished
                else f"Update run {run.id} was cut off before it finished."
            )
            if services:
                message += (
                    f" It may have left these services stopped: {', '.join(services)}."
                )
            log.warning(f"{message} Nothing was changed, because {why}.")


def recover_cut_off_runs(
    db_path: Path,
    *,
    docker: DockerCli,
    log: RecoveryLog,
    owner_uid: int | None = None,
) -> None:
    """Close runs no live process owns and start the services they stopped."""
    if not _database_exists(db_path):
        return
    with closing(connect_db(db_path, owner_uid=owner_uid)) as conn:
        init_db(conn)
        for run_id in [run.id for run in _load_runs(conn)]:
            _recover_run(conn, db_path, run_id, docker, log)


def _recover_run(
    conn: sqlite3.Connection,
    db_path: Path,
    run_id: int,
    docker: DockerCli,
    log: RecoveryLog,
) -> None:
    # Recovering earlier runs can take minutes, so read each run only now.
    run = _load_run(conn, run_id)
    if run is None:
        return
    if run.finished:
        _start_stopped_services(conn, run, docker, log)
        return
    if not _take_over(db_path, run):
        return
    lock = run.lock
    try:
        # The run may have written its record just before it was killed. Now
        # that its lock is taken, nothing else can change it.
        run = _load_run(conn, run_id)
        if run is not None and (run.finished or _close_run(conn, run, log)):
            _start_stopped_services(conn, run, docker, log)
    finally:
        if lock is not None:
            lock.release()


def _database_exists(db_path: Path) -> bool:
    return str(db_path) != ":memory:" and db_path.is_file()


def _load_run(conn: sqlite3.Connection, run_id: int) -> _Run | None:
    return next((run for run in _load_runs(conn) if run.id == run_id), None)


def _load_runs(conn: sqlite3.Connection) -> list[_Run]:
    """Return real update runs that are unfinished or still hold a stack record."""
    placeholders = ", ".join("?" for _ in SERVICE_UPDATE_RUN_MODES)
    rows = conn.execute(
        f"""
        SELECT id, started_at, finished_at, metadata_json
        FROM update_runs
        WHERE dry_run = 0
          AND mode IN ({placeholders})
          AND (finished_at IS NULL OR instr(metadata_json, ?) > 0)
        ORDER BY id
        """,
        (*SERVICE_UPDATE_RUN_MODES, f'"{_STACKS_KEY}"'),
    ).fetchall()
    return [
        _Run(
            id=int(row["id"]),
            started_at=str(row["started_at"]),
            finished=bool(row["finished_at"]),
            metadata=_json_object(str(row["metadata_json"])),
            stored_metadata=str(row["metadata_json"]),
        )
        for row in rows
    ]


def _is_dead(db_path: Path, run: _Run) -> bool:
    try:
        return run_lock_is_dead(db_path, str(run.metadata.get(_LOCK_KEY, "")))
    except RunLockUnknown:
        return _older_than_any_update(run)


def _take_over(db_path: Path, run: _Run) -> bool:
    try:
        run.lock = take_over_run_lock(db_path, str(run.metadata.get(_LOCK_KEY, "")))
    except RunLockUnknown:
        return _older_than_any_update(run)
    return run.lock is not None


def _older_than_any_update(run: _Run) -> bool:
    started_at = _parse_time(run.started_at)
    return (
        started_at is not None
        and datetime.now(UTC) - started_at > _UNLOCKED_RUN_MAX_AGE
    )


def _close_run(conn: sqlite3.Connection, run: _Run, log: RecoveryLog) -> bool:
    """Mark a dead run failed; return False if it changed in the meantime."""
    reason = _close_reason(run)
    now = utc_timestamp()
    run.metadata["error"] = reason
    run.metadata.pop(_LOCK_KEY, None)
    metadata_json = json.dumps(run.metadata, sort_keys=True)
    with conn:
        closed = conn.execute(
            """
            UPDATE update_runs
            SET status = 'failure', finished_at = ?, metadata_json = ?
            WHERE id = ? AND finished_at IS NULL AND metadata_json = ?
            """,
            (now, metadata_json, run.id, run.stored_metadata),
        )
        if closed.rowcount == 0:
            return False
        conn.execute(
            """
            UPDATE pending_updates
            SET status = 'failed', status_reason = ?, updated_at = ?
            WHERE run_id = ? AND status = 'in_progress'
            """,
            (RUN_ABANDONED_REASON, now, run.id),
        )
    run.stored_metadata = metadata_json
    log.warning(f"Update run {run.id} was marked as failed. {reason}")
    return True


def _close_reason(run: _Run) -> str:
    reason = (
        "WUDup stopped before this update finished, for example because its "
        "container was stopped or the host lost power."
    )
    services = _service_names(run)
    if services:
        reason += f" It may have left these services stopped: {', '.join(services)}."
    for entry in run.stacks:
        backup_name = entry.get("compose_backup")
        if not backup_name:
            continue
        backup = Path(entry["directory"]) / backup_name
        if _same_content(backup, Path(entry["directory"]) / entry["file"]):
            continue
        reason += (
            f" {entry['file']} of stack {entry['stack']} was being edited and may "
            "name a version that was never checked. The previous file is saved "
            f"next to it as {backup_name}: compare the two, and put the old one "
            "back if the new version is not wanted."
        )
    if _LOCK_KEY not in run.metadata:
        reason += (
            " This run did not record its steps. If it was changing an image "
            "tag, check that the Compose file names the version you want; a "
            "hidden .backup file next to it holds the previous one."
        )
    return reason


def _same_content(backup: Path, compose_file: Path) -> bool:
    try:
        return backup.read_bytes() == compose_file.read_bytes()
    except OSError:
        return False


def _start_stopped_services(
    conn: sqlite3.Connection,
    run: _Run,
    docker: DockerCli,
    log: RecoveryLog,
) -> None:
    """Start what the run stopped, and keep a record of what could not be started."""
    remaining: list[dict[str, Any]] = []
    notes: list[str] = []
    for entry in run.stacks:
        if not entry.get("containers"):
            continue
        result = _start_stack(conn, run, entry, docker)
        label = entry["stack"]
        if result.started:
            notes.append(
                f"Started again after an update left it stopped: "
                f"{_label(label, result.started)}."
            )
            log.warning(f"[{label}] {notes[-1]}")
        if result.leftover:
            notes.append(
                f"The update also left an unused new container for "
                f"{_label(label, result.leftover)}. Remove it, or run docker compose up "
                "in that stack, before updating it again."
            )
            log.warning(f"[{label}] {notes[-1]}")
        if result.waiting:
            services = [item["service"] for item in result.waiting]
            command = _start_command(entry, services, result.action)
            message = (
                f"{_label(label, services)} may still be stopped by an earlier "
                f"update, and WUDup could not start it: {result.error}. Fix that, "
                f"then start it with: {command}. WUDup also "
                "tries again at its next start or update."
            )
            log.error(f"[{label}] {message}")
        if result.held:
            names = _label(label, [item["service"] for item in result.held])
            log.warning(
                f"[{label}] Another update is still working on {names}, so it was "
                "left alone. WUDup checks it again at its next start or update."
            )
        if result.waiting or result.held:
            remaining.append({**entry, "containers": [*result.waiting, *result.held]})
    if remaining:
        run.metadata[_STACKS_KEY] = remaining
    elif run.metadata.pop(_STACKS_KEY, None) is None:
        return
    error = str(run.metadata.get("error", ""))
    # A container that keeps failing to start is retried on every run.
    new_notes = [note for note in notes if note not in error]
    if new_notes:
        run.metadata["error"] = " ".join(filter(None, (error, *new_notes)))
    with conn:
        # Another process may have recovered the same run at the same time. The
        # one that saved first already recorded what is left to start.
        conn.execute(
            "UPDATE update_runs SET metadata_json = ? WHERE id = ? AND metadata_json = ?",
            (json.dumps(run.metadata, sort_keys=True), run.id, run.stored_metadata),
        )


@dataclass
class _StackResult:
    """What became of a stack's recorded containers.

    ``waiting`` could not be started: ``error`` says why and ``action`` is the
    Compose command that would. ``held`` belongs to another unfinished run.
    """

    waiting: list[dict[str, Any]] = field(default_factory=list)
    held: list[dict[str, Any]] = field(default_factory=list)
    started: list[str] = field(default_factory=list)
    leftover: list[str] = field(default_factory=list)
    error: str = ""
    action: str = "start"


def _start_stack(
    conn: sqlite3.Connection, run: _Run, entry: Mapping[str, Any], docker: DockerCli
) -> _StackResult:
    recorded: list[dict[str, Any]] = entry["containers"]
    try:
        states = docker.compose_project_run_states(
            entry["project_name"],
            {container["service"] for container in recorded},
            timeout_seconds=_INSPECT_TIMEOUT_SECONDS,
        )
    except (CommandError, ValueError, TypeError) as exc:
        return _StackResult(
            waiting=recorded, error=f"Docker could not be asked about it ({exc})"
        )

    # Read after the container states: a run saves its record before it stops
    # anything, so a container seen stopped by another run is always listed.
    held = _held_by_unfinished_runs(conn, run.id, entry["project_name"])
    result = _StackResult()
    to_start: list[tuple[dict[str, Any], ContainerRunState]] = []
    for container in recorded:
        if container["service"] in held:
            # The other run may have recorded an older container, so keep this
            # record and look again once that run has ended.
            result.held.append(container)
            continue
        state = _container_to_start(container, entry, states)
        if state is not None:
            to_start.append((container, state))
            if state.id == container["id"] and any(
                s.status == "created" for s in states if s.service == state.service
            ):
                result.leftover.append(state.service)
        elif _has_only_stopped_duplicates(container, states):
            result.waiting.append(container)
            result.error = "it has several containers and none of them is running"

    # A service can need another one's network, so retry while any one starts.
    progress = True
    while to_start and progress:
        progress = False
        for item in tuple(to_start):
            container, state = item
            paused = state.status == "paused"
            start = docker.unpause_container if paused else docker.start_container
            try:
                start(state.id, timeout_seconds=_START_TIMEOUT_SECONDS)
            except CommandError as exc:
                result.error = (exc.result.stderr or "").strip() or str(exc)
                result.action = "unpause" if paused else "start"
                continue
            to_start.remove(item)
            result.started.append(container["service"])
            progress = True
    result.waiting.extend(container for container, _state in to_start)
    return result


def _held_by_unfinished_runs(
    conn: sqlite3.Connection, run_id: int, project_name: str
) -> set[str]:
    """Return services another unfinished run recorded and still answers for."""
    return {
        container["service"]
        for run in _load_runs(conn)
        if run.id != run_id and not run.finished
        for entry in run.stacks
        if entry["project_name"] == project_name
        for container in entry.get("containers", ())
    }


def _container_to_start(
    container: Mapping[str, Any],
    entry: Mapping[str, Any],
    states: Sequence[ContainerRunState],
) -> ContainerRunState | None:
    """Return the container that brings a service back, if the run left it down."""
    current = [s for s in states if s.service == container["service"]]
    same = next((s for s in current if s.id == container["id"]), None)
    if same is not None:
        return same if _stopped_by_run(same, container, entry) else None
    if len(current) == 1 and current[0].status == "created":
        # Compose had replaced the container but not started the new one.
        return current[0]
    return None


def _has_only_stopped_duplicates(
    container: Mapping[str, Any], states: Sequence[ContainerRunState]
) -> bool:
    """Return whether several containers replaced the recorded one and none runs."""
    current = [s for s in states if s.service == container["service"]]
    return (
        len(current) > 1
        and all(s.id != container["id"] for s in current)
        and not any(s.running for s in current)
    )


def _stopped_by_run(
    state: ContainerRunState, container: Mapping[str, Any], entry: Mapping[str, Any]
) -> bool:
    """Return whether the recorded container is still as the run stopped it.

    A different start time means something started it again since, and a late
    stop means something else stopped it. Neither is this run's doing.
    """
    if state.started_at != container["started_at"]:
        return False
    if state.status == "paused":
        return bool(entry.get("pausing")) and not container.get("paused")
    if state.running or state.status not in {"exited", "dead"}:
        return False
    recorded_at = _parse_time(str(entry.get("recorded_at", "")))
    finished_at = _parse_time(state.finished_at)
    return (
        recorded_at is None
        or finished_at is None
        or finished_at - recorded_at <= _STOP_WINDOW
    )


def _change_stack(
    conn: sqlite3.Connection,
    run_id: int,
    stack: ComposeStack,
    change: Callable[[dict[str, Any]], None] | None,
) -> None:
    """Edit one stack's record in a run's metadata, or remove it."""
    with conn:
        row = conn.execute(
            "SELECT metadata_json FROM update_runs WHERE id = ?", (run_id,)
        ).fetchone()
        metadata = _json_object(str(row["metadata_json"]))
        stacks: list[dict[str, Any]] = metadata.get(_STACKS_KEY, [])
        entry = next((item for item in stacks if _is_entry_for(item, stack)), None)
        if change is None:
            if entry is None:
                return
            stacks.remove(entry)
        else:
            if entry is None:
                entry = {
                    "stack": stack.name,
                    "directory": str(stack.directory),
                    "file": stack.file,
                    "project_name": stack.project_name,
                    "project_directory": (
                        ""
                        if stack.project_directory is None
                        else str(stack.project_directory)
                    ),
                }
                stacks.append(entry)
            change(entry)
        if stacks:
            metadata[_STACKS_KEY] = stacks
        else:
            metadata.pop(_STACKS_KEY, None)
        conn.execute(
            "UPDATE update_runs SET metadata_json = ? WHERE id = ?",
            (json.dumps(metadata, sort_keys=True), run_id),
        )


def _is_entry_for(entry: Mapping[str, Any], stack: ComposeStack) -> bool:
    return entry["directory"] == str(stack.directory) and entry["file"] == stack.file


def _service_names(run: _Run) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            f"{entry['stack']}/{container['service']}"
            for entry in run.stacks
            for container in entry.get("containers", ())
        )
    )


def _label(stack_name: str, services: Sequence[str]) -> str:
    return ", ".join(f"{stack_name}/{service}" for service in dict.fromkeys(services))


def _start_command(
    entry: Mapping[str, Any], services: Sequence[str], action: str
) -> str:
    return ComposeCli().display_command(
        entry["directory"],
        entry["file"],
        tuple(dict.fromkeys(services)),
        action,
        project_directory=entry["project_directory"] or None,
    )


def _parse_time(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _json_object(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}
