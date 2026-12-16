"""WebUI static SPA discovery and mounting helpers."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.types import Receive, Scope, Send

from .web_models import WebSettings


class _StaticGZipMiddleware(GZipMiddleware):
    """Compress only when gzip is acceptable; Starlette ignores ``gzip;q=0``."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not _accepts_gzip(Headers(scope=scope)):
            # Without the header Starlette sends the file as is and still sets Vary.
            headers = [
                (name, value)
                for name, value in scope["headers"]
                if name.lower() != b"accept-encoding"
            ]
            scope = {**scope, "headers": headers}
        await super().__call__(scope, receive, send)


def _accepts_gzip(headers: Headers) -> bool:
    for item in ",".join(headers.getlist("accept-encoding")).split(","):
        coding, *parameters = (part.strip().lower() for part in item.split(";"))
        if coding != "gzip":
            continue
        for parameter in parameters:
            name, _, value = parameter.partition("=")
            if name.strip() == "q":
                try:
                    return float(value) > 0
                except ValueError:
                    return False
        return True
    return False


def mount_static_spa_if_present(app: FastAPI, settings: WebSettings) -> None:
    static_dir = settings.static_dir
    if static_dir is None or not static_spa_available(settings):
        return
    # Compress the built files here rather than app-wide: API responses can carry
    # secrets next to request data, and job progress must stream unbuffered.
    files = _StaticGZipMiddleware(
        StaticFiles(directory=static_dir, html=True),
        minimum_size=1024,
        compresslevel=6,
    )
    app.mount("/", files, name="webui")


def static_spa_available(settings: WebSettings) -> bool:
    return (
        settings.static_dir is not None
        and (settings.static_dir / "index.html").is_file()
    )


def resolve_static_dir(configured: str | Path | None) -> Path | None:
    if configured:
        return Path(configured)
    candidates = (
        Path(__file__).resolve().parents[2] / "webui" / "dist",
        Path(__file__).resolve().parent / "web_static",
    )
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None
