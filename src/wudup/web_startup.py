"""WebUI listeners and startup summary helpers."""

from __future__ import annotations

import errno
import logging
import socket
import sqlite3
import sys
from contextlib import ExitStack
from typing import Any

import uvicorn
from fastapi import FastAPI

from .db_backup import RESTORE_STEPS, is_damaged_database_error, newest_backup
from .db_errors import DatabaseError, DatabaseUpgradeError
from .db_schema import validate_schema_version
from .web_auth import _setup_url, weak_auth_token_warning
from .web_models import WebSettings

DOCTOR_COMMAND = "docker compose run --rm wudup doctor"


def run_web_server(app: FastAPI, *, host: str, port: int) -> None:
    """Serve the container wildcard on both families; keep specific binds exact."""
    addresses: list[tuple[socket.AddressFamily, tuple[Any, ...]]]
    if host == "0.0.0.0":
        addresses = [(socket.AF_INET, (host, port)), (socket.AF_INET6, ("::", port))]
    else:
        addresses = list(dict.fromkeys(
            (family, address)
            for family, _kind, _protocol, _name, address in socket.getaddrinfo(
                host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE,
            )
        ))

    # Separate sockets preserve native IPv4 client addresses for auth/readiness.
    with ExitStack() as stack:
        listeners: list[socket.socket] = []
        for family, address in addresses:
            if listeners:
                address = (address[0], listeners[0].getsockname()[1], *address[2:])
            try:
                listener = socket.create_server(address, family=family)
            except OSError as exc:
                if (
                    (host == "0.0.0.0" and family == socket.AF_INET)
                    or len(addresses) == 1
                    or exc.errno not in {
                        errno.EAFNOSUPPORT,
                        errno.EPROTONOSUPPORT,
                        errno.EADDRNOTAVAIL,
                    }
                ):
                    raise
                logging.getLogger(__name__).warning(
                    "A WebUI listening address is unavailable; continuing with other "
                    "available addresses. Check the host/container network if both "
                    "IPv4 and IPv6 connections are needed."
                )
            else:
                listeners.append(stack.enter_context(listener))
        if not listeners:
            raise OSError(errno.EADDRNOTAVAIL, "No WebUI bind address is available")
        uvicorn.Server(uvicorn.Config(app, host=host, port=port)).run(
            sockets=listeners,
        )


def startup_failure_message(settings: WebSettings, exc: Exception) -> str:
    """Explain why the WebUI could not start and what the operator can do."""

    if not isinstance(exc, (sqlite3.Error, DatabaseError)):
        return (
            "WUDup could not start because it could not prepare its files. "
            "Check that the WUDup folders exist and are writable. "
            f"(Reason: {exc})"
        )
    db_path = settings.config.db_path
    if isinstance(exc, DatabaseUpgradeError):
        return f"WUDup could not start. {exc}\nDatabase file: {db_path}"
    damaged = is_damaged_database_error(exc)
    if damaged or isinstance(exc, DatabaseError):
        backup = newest_backup(db_path, check_schema=validate_schema_version)
        restore = (
            f"restore the backup {backup.name} from the same folder"
            if backup
            else "restore your own copy of the database"
        )
        if not damaged:
            return (
                "WUDup could not start because its database does not have the "
                "tables this version expects. Another program or an unreleased "
                f"WUDup version may have changed it. You can {restore}. "
                f"{RESTORE_STEPS} (Reason: {exc})\nDatabase file: {db_path}"
            )
        return (
            "WUDup could not start because its database is damaged or is not a "
            f"WUDup database. You can {restore}. {RESTORE_STEPS} Without a backup, "
            "move those files away and start WUDup again to begin with an empty "
            f"database; the login, settings, and history are lost. (Reason: {exc})\nDatabase file: {db_path}"
        )
    return (
        "WUDup could not start because it could not open its database. Check that "
        "the database folder is writable, its disk has free space, and no other "
        f"program is using the database, then start WUDup again. (Reason: {exc})\n"
        f"Database file: {db_path}"
    )


def print_web_startup_summary(
    settings: WebSettings,
    *,
    host: str,
    port: int,
    setup_claim: str,
) -> None:
    """Print the concise web-mode setup summary."""

    url_label = "Setup link" if setup_claim else "Web URL"
    url = (
        _setup_url(settings, host=host, port=port, claim=setup_claim)
        if setup_claim
        else _web_url(settings, host=host, port=port)
    )
    lines = [
        "WUDup WebUI startup summary",
        f"  {url_label}: {url}",
        f"  Docker base: {settings.config.docker_base}",
        f"  WUD output: {settings.config.wud_out_file}",
        f"  Doctor: {DOCTOR_COMMAND}",
    ]
    token_warning = weak_auth_token_warning(settings)
    if token_warning:
        lines.append(f"  Warning: {token_warning}")
    print("\n".join(lines), file=sys.stderr)


def _web_url(settings: WebSettings, *, host: str, port: int) -> str:
    origin = settings.public_origin or _fallback_origin(host=host, port=port)
    return f"{origin}/"


def _fallback_origin(*, host: str, port: int) -> str:
    display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    if ":" in display_host and not display_host.startswith("["):
        display_host = f"[{display_host}]"
    return f"http://{display_host}:{port}"
