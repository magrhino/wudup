"""Release risk settings from the environment, SQLite, and the saved key file.

Each environment variable that is set wins over its Settings value and locks it.
The API key is write-only: no response, audit record, or error contains it.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path

from .config import ConfigError, parse_bool_env
from .credential_env import WUD_ANTHROPIC_API_KEY_ENV, WUD_ANTHROPIC_API_KEY_FILE_ENV
from .release_risk import (
    DEFAULT_RELEASE_RISK_MODEL,
    DEFAULT_RELEASE_RISK_MONTHLY_CALLS,
    ReleaseRiskConfig,
    ReleaseRiskEnvironment,
)
from .release_risk_key_file import delete_saved_key, read_saved_key, write_saved_key
from .web_auth import WebConfigError
from .web_database import (
    ReadOnlyDatabaseMissing,
    connect_readonly_db,
    delete_web_setting,
    set_web_setting,
)
from .web_models import ManagedSettingEntry, WebSettings
from .web_wud_transport import _configured_secret_value

RELEASE_RISK_ENABLED_ENV = "WUD_RELEASE_RISK_ENABLED"
RELEASE_RISK_MODEL_ENV = "WUD_RELEASE_RISK_MODEL"
RELEASE_RISK_MONTHLY_CALLS_ENV = "WUD_RELEASE_RISK_MONTHLY_CALLS"

ENABLED_KEY = "release_risk_enabled"
MODEL_KEY = "release_risk_model"
MONTHLY_CALLS_KEY = "release_risk_monthly_calls"
API_KEY_KEY = "release_risk_api_key"
_DB_KEYS = {
    ENABLED_KEY: "release_risk.enabled",
    MODEL_KEY: "release_risk.model",
    MONTHLY_CALLS_KEY: "release_risk.monthly_calls",
    # Only that a key was saved, so a lost key file can be explained.
    API_KEY_KEY: "release_risk.api_key_saved",
}
RISK_SETTING_KEYS = frozenset(_DB_KEYS)
RISK_SETTING_DB_KEYS = tuple(_DB_KEYS.values())
_ENV_NAMES = {
    ENABLED_KEY: RELEASE_RISK_ENABLED_ENV,
    MODEL_KEY: RELEASE_RISK_MODEL_ENV,
    MONTHLY_CALLS_KEY: RELEASE_RISK_MONTHLY_CALLS_ENV,
    API_KEY_KEY: f"{WUD_ANTHROPIC_API_KEY_FILE_ENV} or {WUD_ANTHROPIC_API_KEY_ENV}",
}
_BOOL_VALUES = ("false", "true")
_MODEL_RE = re.compile(r"claude-[a-z0-9.-]{1,80}")
_API_KEY_RE = re.compile(r"[\x21-\x7e]{20,500}")
MONTHLY_CALLS_MAX = 1_000_000

KEY_NEEDED_NOTICE = "Enter a Claude API key to start release risk checks."
KEY_MISSING_NOTICE = (
    "The saved Claude API key is missing, for example because only the database was "
    "restored. Enter the key again."
)
KEY_UNUSED_NOTICE = (
    "A key saved here earlier is still stored but not used. Clear it if you no longer "
    "need it."
)
KEY_UNREADABLE_NOTICE = "WUDup could not read the saved Claude API key. Enter the key again."


def configured_release_risk(environ: Mapping[str, str]) -> ReleaseRiskEnvironment:
    """Read the variables that are set. A blank variable counts as not set.

    A mistake stops startup only when the environment turns checks on. Otherwise they
    may never have been wanted, so it is reported in Settings instead.
    """

    enabled = environ.get(RELEASE_RISK_ENABLED_ENV, "").strip()
    if enabled and not parse_bool_env(RELEASE_RISK_ENABLED_ENV, enabled):
        # Checks stay off, so a problem in the other variables cannot matter.
        return ReleaseRiskEnvironment(enabled=False)
    api_key = ""
    monthly_calls = None
    problems: dict[str, str] = {}
    try:
        api_key = _environment_api_key(environ)
    except (ConfigError, WebConfigError) as exc:
        if enabled:
            raise
        problems[API_KEY_KEY] = str(exc)
    try:
        if value := environ.get(RELEASE_RISK_MONTHLY_CALLS_ENV, "").strip():
            monthly_calls = _parse_monthly_calls(RELEASE_RISK_MONTHLY_CALLS_ENV, value)
    except ConfigError as exc:
        if enabled:
            raise
        problems[MONTHLY_CALLS_KEY] = str(exc)
    return ReleaseRiskEnvironment(
        enabled=True if enabled else None,
        api_key=api_key,
        model=environ.get(RELEASE_RISK_MODEL_ENV, "").strip() or None,
        monthly_calls=monthly_calls,
        problems=problems,
    )


def _environment_api_key(environ: Mapping[str, str]) -> str:
    try:
        api_key = _configured_secret_value(
            environ,
            direct_name=WUD_ANTHROPIC_API_KEY_ENV,
            file_name=WUD_ANTHROPIC_API_KEY_FILE_ENV,
        )
        if not api_key or re.fullmatch(r"[\x21-\x7e]+", api_key):
            return api_key
    except UnicodeDecodeError:
        pass  # Not text, so not a key; the decoding error would add nothing.
    raise ConfigError(
        f"{_ENV_NAMES[API_KEY_KEY]} must hold only the Claude API key, on one line "
        "and without spaces"
    )


def _parse_monthly_calls(name: str, value: str) -> int:
    whole_number = value.isascii() and value.isdecimal() and len(value) <= 7
    if not whole_number or int(value) > MONTHLY_CALLS_MAX:
        raise ConfigError(
            f"{name} must be a whole number from 0 to {MONTHLY_CALLS_MAX}"
        )
    return int(value)


def effective_release_risk(settings: WebSettings) -> ReleaseRiskConfig:
    """Return the settings in use now. The key file is read only when needed.

    Raises ``ConfigError`` when checks are on but their variables cannot be used.
    """

    environment = settings.release_risk
    if environment.enabled is False:
        return ReleaseRiskConfig()
    try:
        with closing(connect_readonly_db(settings)) as conn:
            values = _stored_values(conn)
    except ReadOnlyDatabaseMissing:
        values = {}
    if not _enabled(environment, values):
        return ReleaseRiskConfig()
    if environment.problems:
        # Falling back to Settings could use another key or allow more calls.
        raise ConfigError(". ".join(environment.problems.values()))
    return ReleaseRiskConfig(
        enabled=True,
        api_key=environment.api_key or read_saved_key(settings.config.db_path),
        model=_model(environment, values),
        monthly_calls=_monthly_calls(environment, values),
    )


def saved_release_risk_secrets(settings: WebSettings) -> tuple[str, ...]:
    """Return the saved key for redaction, or nothing when it cannot be read."""

    try:
        key = read_saved_key(settings.config.db_path)
    except OSError:
        return ()
    return (key,) if key else ()


def risk_setting_entries(
    values: Mapping[str, str],
    settings: WebSettings,
) -> list[ManagedSettingEntry]:
    environment = settings.release_risk
    enabled = _enabled(environment, values)
    return [
        _entry(
            settings,
            values,
            ENABLED_KEY,
            value=str(enabled).lower(),
            default="false",
            allowed_values=list(_BOOL_VALUES),
        ),
        _api_key_entry(settings, values, enabled=enabled),
        _entry(
            settings,
            values,
            MODEL_KEY,
            value=_model(environment, values),
            default=DEFAULT_RELEASE_RISK_MODEL,
        ),
        _entry(
            settings,
            values,
            MONTHLY_CALLS_KEY,
            value=str(_monthly_calls(environment, values)),
            default=str(DEFAULT_RELEASE_RISK_MONTHLY_CALLS),
        ),
    ]


def risk_setting_locked_reason(key: str, settings: WebSettings) -> str:
    environment = settings.release_risk
    locked = {
        ENABLED_KEY: environment.enabled is not None,
        MODEL_KEY: environment.model is not None,
        MONTHLY_CALLS_KEY: environment.monthly_calls is not None,
        API_KEY_KEY: bool(environment.api_key),
    }
    if not locked[key] and key not in environment.problems:
        return ""
    return (
        f"{_ENV_NAMES[key]} is configured in the server environment. "
        "Unset it to manage this setting in the WebUI."
    )


def validated_risk_setting(key: str, raw_value: str) -> str:
    """Return the value to store. Errors never repeat what was entered."""

    value = raw_value.strip()
    if key == ENABLED_KEY:
        if value not in _BOOL_VALUES:
            raise ConfigError(f"{key} must be one of: {', '.join(_BOOL_VALUES)}")
    elif key == MODEL_KEY:
        if value and not _MODEL_RE.fullmatch(value):
            raise ConfigError(
                f"Enter a Claude model ID, such as {DEFAULT_RELEASE_RISK_MODEL}."
            )
    elif key == MONTHLY_CALLS_KEY:
        value = str(_parse_monthly_calls("The monthly check limit", value))
    elif value and not _API_KEY_RE.fullmatch(value):
        raise ConfigError(
            "That does not look like a Claude API key. Copy the whole key from the "
            "Claude Console, without spaces."
        )
    return value


def apply_risk_setting(
    conn: sqlite3.Connection,
    settings: WebSettings,
    key: str,
    value: str,
) -> None:
    db_key = _DB_KEYS[key]
    if key == API_KEY_KEY:
        if value:
            write_saved_key(settings.config.db_path, value)
            value = "true"
        else:
            delete_saved_key(settings.config.db_path)
    if value:
        set_web_setting(conn, db_key, value)
    else:
        delete_web_setting(conn, db_key)


@contextmanager
def saved_key_restored_on_error(
    settings: WebSettings,
    updates: Mapping[str, str],
) -> Iterator[None]:
    """Keep the key file and SQLite in step when saving Settings fails.

    Run it, and commit, inside the transaction that holds the write lock.
    """

    if API_KEY_KEY not in updates:
        yield
        return
    db_path = settings.config.db_path
    previous = _saved_key_or_none(db_path)
    try:
        yield
    except BaseException:
        if previous:
            write_saved_key(db_path, previous)
        # A file that could not be read may still hold a good key, so remove only
        # what this save wrote.
        elif previous == "" or _saved_key_or_none(db_path) == updates[API_KEY_KEY]:
            delete_saved_key(db_path)
        raise


def _saved_key_or_none(db_path: Path) -> str | None:
    """Return the saved key, empty when there is none, or None when unreadable."""

    try:
        return read_saved_key(db_path)
    except OSError:
        return None


def _stored_values(conn: sqlite3.Connection) -> dict[str, str]:
    placeholders = ",".join("?" * len(RISK_SETTING_DB_KEYS))
    return {
        str(row["key"]): str(row["value"])
        for row in conn.execute(
            f"SELECT key, value FROM web_settings WHERE key IN ({placeholders})",
            RISK_SETTING_DB_KEYS,
        )
    }


def _enabled(environment: ReleaseRiskEnvironment, values: Mapping[str, str]) -> bool:
    if environment.enabled is not None:
        return environment.enabled
    return values.get(_DB_KEYS[ENABLED_KEY]) == "true"


def _model(environment: ReleaseRiskEnvironment, values: Mapping[str, str]) -> str:
    return (
        environment.model or values.get(_DB_KEYS[MODEL_KEY]) or DEFAULT_RELEASE_RISK_MODEL
    )


def _monthly_calls(
    environment: ReleaseRiskEnvironment, values: Mapping[str, str]
) -> int:
    if environment.monthly_calls is not None:
        return environment.monthly_calls
    stored = values.get(_DB_KEYS[MONTHLY_CALLS_KEY])
    if stored is None:
        return DEFAULT_RELEASE_RISK_MONTHLY_CALLS
    try:
        return _parse_monthly_calls(MONTHLY_CALLS_KEY, stored)
    except ConfigError:
        # Never spend more than intended because a stored limit is damaged.
        return 0


def _entry(
    settings: WebSettings,
    values: Mapping[str, str],
    key: str,
    *,
    value: str,
    default: str,
    allowed_values: list[str] | None = None,
) -> ManagedSettingEntry:
    reason = risk_setting_locked_reason(key, settings)
    return ManagedSettingEntry(
        key=key,
        value=value,
        default_value=default,
        source="configured" if reason or _DB_KEYS[key] in values else "default",
        editable=not reason,
        allowed_values=allowed_values or [],
        restart_required=False,
        disabled_reason=reason,
    )


def _api_key_entry(
    settings: WebSettings,
    values: Mapping[str, str],
    *,
    enabled: bool,
) -> ManagedSettingEntry:
    reason = risk_setting_locked_reason(API_KEY_KEY, settings)
    try:
        saved = bool(read_saved_key(settings.config.db_path))
        damaged = False
    except OSError:
        saved, damaged = False, True
    notice = ""
    environment = settings.release_risk
    if environment.problems:
        notice = (
            f"{'. '.join(environment.problems.values())}. Risk checks stay off until you "
            "fix or unset this and recreate the WUDup container."
        )
    elif reason:
        notice = KEY_UNUSED_NOTICE if saved or damaged else ""
    elif damaged:
        notice = KEY_UNREADABLE_NOTICE
    elif not saved and _DB_KEYS[API_KEY_KEY] in values:
        notice = KEY_MISSING_NOTICE
    elif not saved and enabled:
        notice = KEY_NEEDED_NOTICE
    configured = bool(environment.api_key) or saved
    return ManagedSettingEntry(
        key=API_KEY_KEY,
        value="",
        default_value="",
        source="configured" if configured else "default",
        editable=not reason,
        restart_required=False,
        disabled_reason=reason,
        configured=configured,
        sensitive=True,
        notice=notice,
        clearable=saved or damaged,
    )
