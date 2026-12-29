"""Release risk checks set up from Settings, and the private Claude key file."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.web_test_helpers import _client, _csrf_headers

from wudup import release_risk_key_file, web_settings
from wudup.release_risk_key_file import (
    delete_saved_key,
    read_saved_key,
    saved_key_path,
    write_saved_key,
)

API_KEY = "sk-ant-settings-0123456789abcdef"
OTHER_KEY = "sk-ant-replaced-0123456789abcdef"


def _app(tmp_path: Path, **env: str) -> TestClient:
    pending = tmp_path / "state" / "images.todo"
    pending.parent.mkdir(exist_ok=True)
    # Monthly usage is reported only with a pending list.
    pending.write_text("ghcr.io/acme/app:1.0.0 tag=2.0.0\n", encoding="utf-8")
    return _client(
        tmp_path,
        {"WUD_WEB_DEV_NO_AUTH": "true", "WUD_WEB_MUTATIONS_ENABLED": "true", **env},
    )


def _db_path(tmp_path: Path) -> Path:
    return tmp_path / "state" / "wud.sqlite"


def _save(client: TestClient, **values: str) -> Any:
    return client.post(
        "/api/v1/settings/managed",
        headers=_csrf_headers(client),
        json={"values": {f"release_risk_{key}": value for key, value in values.items()}},
    )


def _entries(client: TestClient) -> dict[str, dict[str, Any]]:
    managed = client.get("/api/v1/settings").json()["managed"]
    prefix = "release_risk_"
    return {
        entry["key"].removeprefix(prefix): entry
        for entry in managed
        if entry["key"].startswith(prefix)
    }


def _usage(client: TestClient) -> Any:
    return client.get("/api/v1/release-notes").json()["risk_usage"]


def test_checks_can_be_set_up_in_settings_without_a_restart(tmp_path: Path) -> None:
    client = _app(tmp_path)
    assert _entries(client)["enabled"]["value"] == "false"
    assert _usage(client) is None

    response = _save(
        client,
        enabled="true",
        api_key=f"  {API_KEY}\n",
        model="claude-sonnet-5-6",
        monthly_calls="25",
    )

    assert response.status_code == 200, response.text
    assert read_saved_key(_db_path(tmp_path)) == API_KEY
    assert _entries(client)["api_key"]["configured"] is True
    usage = _usage(client)
    assert (usage["model"], usage["monthly_calls"]) == ("claude-sonnet-5-6", 25)

    assert _save(client, enabled="false").status_code == 200
    assert _usage(client) is None


def test_the_key_is_never_returned_stored_in_sqlite_or_audited(tmp_path: Path) -> None:
    client = _app(tmp_path)
    saved = _save(client, api_key=API_KEY, enabled="true")

    answers = [
        saved.text,
        client.get("/api/v1/settings").text,
        client.get("/api/v1/release-notes").text,
        client.get("/api/v1/runs").text,
    ]
    assert not [text for text in answers if API_KEY in text]
    with sqlite3.connect(_db_path(tmp_path)) as conn:
        dump = "\n".join(conn.iterdump())
    assert API_KEY not in dump
    entry = _entries(client)["api_key"]
    assert (entry["value"], entry["sensitive"]) == ("", True)


def test_a_bad_key_is_refused_without_repeating_it(tmp_path: Path) -> None:
    client = _app(tmp_path)
    for value in ("short", "sk-ant-with a space-0123456789", "sk-ant-ünicode-0123456789abc"):
        response = _save(client, api_key=value)

        assert response.status_code == 422
        assert "does not look like a Claude API key" in response.json()["detail"]
        assert value not in response.text
    assert read_saved_key(_db_path(tmp_path)) == ""


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"enabled": "maybe"}, "must be one of"),
        ({"model": "gpt-5"}, "Claude model ID"),
        ({"model": "claude-x y"}, "Claude model ID"),
        ({"monthly_calls": "-1"}, "whole number"),
        ({"monthly_calls": "99999999"}, "whole number"),
    ],
)
def test_invalid_values_change_nothing(
    tmp_path: Path, values: dict[str, str], message: str
) -> None:
    client = _app(tmp_path)

    response = _save(client, api_key=API_KEY, **values)

    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert read_saved_key(_db_path(tmp_path)) == ""


@pytest.mark.parametrize(
    ("name", "env_name", "env_value", "shown", "new_value"),
    [
        ("enabled", "WUD_RELEASE_RISK_ENABLED", "true", "true", "false"),
        ("model", "WUD_RELEASE_RISK_MODEL", "claude-opus-5-6", "claude-opus-5-6", ""),
        ("monthly_calls", "WUD_RELEASE_RISK_MONTHLY_CALLS", "7", "7", "9"),
        ("api_key", "WUD_ANTHROPIC_API_KEY", OTHER_KEY, "", API_KEY),
    ],
)
def test_the_environment_wins_and_locks_its_setting(
    tmp_path: Path, name: str, env_name: str, env_value: str, shown: str, new_value: str
) -> None:
    client = _app(tmp_path, **{env_name: env_value})
    entry = _entries(client)[name]

    assert (entry["value"], entry["editable"]) == (shown, False)
    assert env_name in entry["disabled_reason"]
    response = _save(client, **{name: new_value})
    assert response.status_code == 422
    assert OTHER_KEY not in response.text
    others = [other for key, other in _entries(client).items() if key != name]
    assert all(other["editable"] for other in others)


def test_a_key_file_from_the_environment_works_with_settings(tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text(f"{API_KEY}\n", encoding="utf-8")
    client = _app(tmp_path, WUD_ANTHROPIC_API_KEY_FILE=str(secret))

    assert _save(client, enabled="true").status_code == 200

    assert _usage(client)["monthly_calls"] == 200
    assert not saved_key_path(_db_path(tmp_path)).exists()


def test_an_environment_that_turns_checks_off_beats_settings(tmp_path: Path) -> None:
    assert _save(_app(tmp_path), enabled="true", api_key=API_KEY).status_code == 200

    assert _usage(_app(tmp_path, WUD_RELEASE_RISK_ENABLED="false")) is None


def test_missing_and_damaged_keys_ask_for_the_key_again(tmp_path: Path) -> None:
    client = _app(tmp_path)
    _save(client, enabled="true")
    assert "Enter a Claude API key" in _entries(client)["api_key"]["notice"]
    _save(client, api_key=API_KEY)
    assert _entries(client)["api_key"]["notice"] == ""
    path = saved_key_path(_db_path(tmp_path))

    path.unlink()
    lost = _entries(client)["api_key"]
    assert lost["configured"] is False
    assert "only the database was restored" in lost["notice"]
    assert _usage(client) is None

    path.write_bytes(b"\xff\xfe")
    assert "could not read" in _entries(client)["api_key"]["notice"]
    assert client.get("/api/v1/release-notes").status_code == 200

    assert _save(client, api_key=OTHER_KEY).status_code == 200
    assert read_saved_key(_db_path(tmp_path)) == OTHER_KEY


def test_clearing_the_key_removes_the_file(tmp_path: Path) -> None:
    client = _app(tmp_path)
    _save(client, api_key=API_KEY)

    assert _save(client, api_key="").status_code == 200

    assert not saved_key_path(_db_path(tmp_path)).exists()
    entry = _entries(client)["api_key"]
    assert (entry["configured"], entry["notice"]) == (False, "")


@pytest.mark.parametrize("before", ["", API_KEY])
def test_a_failed_save_keeps_the_earlier_key(
    tmp_path: Path, before: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _app(tmp_path)
    if before:
        _save(client, api_key=before)

    def fail(*_args: object, **_kwargs: object) -> int:
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(web_settings, "_insert_managed_settings_audit", fail)
    response = _save(client, api_key=OTHER_KEY)

    assert response.status_code == 500
    assert OTHER_KEY not in response.text
    assert read_saved_key(_db_path(tmp_path)) == before


def test_a_failed_save_leaves_an_unreadable_key_file_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _app(tmp_path)
    path = saved_key_path(_db_path(tmp_path))
    path.write_bytes(b"\xff\xfe")

    def full(*_args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("wudup.web_release_risk_settings.write_saved_key", full)

    assert _save(client, api_key=OTHER_KEY).status_code == 500
    assert path.read_bytes() == b"\xff\xfe"


def test_saving_needs_mutations_and_csrf(tmp_path: Path) -> None:
    read_only = _app(tmp_path, WUD_WEB_MUTATIONS_ENABLED="false")
    assert _save(read_only, api_key=API_KEY).status_code == 403
    client = _app(tmp_path)
    without_csrf = client.post(
        "/api/v1/settings/managed", json={"values": {"release_risk_api_key": API_KEY}}
    )
    assert without_csrf.status_code == 403
    assert read_saved_key(_db_path(tmp_path)) == ""


def test_support_bundles_redact_the_saved_key(tmp_path: Path) -> None:
    from wudup.web_release_risk_settings import saved_release_risk_secrets

    client = _app(tmp_path)
    _save(client, api_key=API_KEY)

    bundle = client.get("/api/v1/diagnostics/support-bundle")

    assert bundle.status_code == 200, bundle.text
    assert API_KEY not in json.dumps(bundle.json())
    settings = client.app.state.web_settings  # type: ignore[attr-defined]
    assert saved_release_risk_secrets(settings) == (API_KEY,)


def test_the_key_file_is_private_and_replaced_in_one_step(tmp_path: Path) -> None:
    db_path = tmp_path / "wud.sqlite"
    db_path.touch()
    previous_mask = os.umask(0)
    try:
        write_saved_key(db_path, API_KEY)
        write_saved_key(db_path, OTHER_KEY)
    finally:
        os.umask(previous_mask)

    path = saved_key_path(db_path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert read_saved_key(db_path) == OTHER_KEY
    assert sorted(item.name for item in tmp_path.iterdir()) == ["wud.sqlite", path.name]
    delete_saved_key(db_path)
    delete_saved_key(db_path)
    assert read_saved_key(db_path) == ""


def test_the_key_file_is_never_read_or_written_through_a_link(tmp_path: Path) -> None:
    db_path = tmp_path / "wud.sqlite"
    db_path.touch()
    target = tmp_path / "other-file"
    target.write_text(f"{API_KEY}\n", encoding="ascii")
    saved_key_path(db_path).symlink_to(target)

    with pytest.raises(OSError):
        read_saved_key(db_path)
    write_saved_key(db_path, OTHER_KEY)

    assert target.read_text(encoding="ascii") == f"{API_KEY}\n"
    assert not saved_key_path(db_path).is_symlink()
    assert read_saved_key(db_path) == OTHER_KEY


def test_overlapping_saves_cannot_undo_each_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _app(tmp_path)
    _save(client, api_key=API_KEY)
    first_is_inside = threading.Event()
    second_is_waiting = threading.Event()
    real_audit = web_settings._insert_managed_settings_audit
    calls: list[int] = []

    def slow_then_fail(*args: Any, **kwargs: Any) -> int:
        calls.append(1)
        if len(calls) > 1:
            return real_audit(*args, **kwargs)
        first_is_inside.set()
        second_is_waiting.wait(5)
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(web_settings, "_insert_managed_settings_audit", slow_then_fail)
    results: dict[str, int] = {}
    headers = _csrf_headers(client)

    def save(name: str, key: str) -> None:
        results[name] = client.post(
            "/api/v1/settings/managed",
            headers=headers,
            json={"values": {"release_risk_api_key": key}},
        ).status_code

    failing = threading.Thread(target=save, args=("failing", "sk-ant-failing-0123456789abc"))
    failing.start()
    assert first_is_inside.wait(5)
    good = threading.Thread(target=save, args=("good", OTHER_KEY))
    good.start()
    good.join(0.3)
    # The second save waits for the first instead of writing the file under it.
    assert good.is_alive()
    second_is_waiting.set()
    failing.join(10)
    good.join(10)

    assert results == {"failing": 500, "good": 200}
    assert read_saved_key(_db_path(tmp_path)) == OTHER_KEY
    assert _entries(client)["api_key"]["notice"] == ""


def test_an_unused_saved_key_stays_visible_and_removable(tmp_path: Path) -> None:
    assert _save(_app(tmp_path), api_key=API_KEY).status_code == 200
    client = _app(tmp_path, WUD_ANTHROPIC_API_KEY=OTHER_KEY)
    entry = _entries(client)["api_key"]
    assert (entry["editable"], entry["clearable"]) == (False, True)
    assert "still stored but not used" in entry["notice"]

    assert _save(client, api_key=API_KEY).status_code == 422
    assert _save(client, api_key="").status_code == 200

    assert read_saved_key(_db_path(tmp_path)) == ""
    entry = _entries(client)["api_key"]
    assert (entry["configured"], entry["clearable"], entry["notice"]) == (True, False, "")


def test_checks_turned_off_by_the_environment_ignore_other_mistakes(tmp_path: Path) -> None:
    client = _app(
        tmp_path,
        WUD_RELEASE_RISK_ENABLED="false",
        WUD_ANTHROPIC_API_KEY_FILE=str(tmp_path / "missing"),
        WUD_RELEASE_RISK_MONTHLY_CALLS="many",
    )

    assert client.get("/api/v1/settings").status_code == 200


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("WUD_ANTHROPIC_API_KEY_FILE", "missing"),
        ("WUD_ANTHROPIC_API_KEY_FILE", "empty"),
        ("WUD_ANTHROPIC_API_KEY_FILE", "binary"),
        ("WUD_ANTHROPIC_API_KEY", "two words"),
        ("WUD_RELEASE_RISK_MONTHLY_CALLS", "many"),
    ],
)
def test_mistakes_in_optional_variables_do_not_stop_wudup(
    tmp_path: Path, name: str, value: str
) -> None:
    (tmp_path / "empty").touch()
    (tmp_path / "binary").write_bytes(b"\xff\xfe")
    client = _app(
        tmp_path, **{name: str(tmp_path / value) if name.endswith("_FILE") else value}
    )

    notice = _entries(client)["api_key"]["notice"]
    assert name in notice
    assert str(tmp_path) not in notice
    assert "two words" not in notice
    # Turned on in Settings, checks stay off instead of using other values.
    assert _save(client, enabled="true").status_code == 200
    notes = client.get("/api/v1/release-notes")
    assert (notes.status_code, notes.json()["risk_usage"]) == (200, None)
    check = client.post(
        "/api/v1/release-notes/risk", headers=_csrf_headers(client), json={"key": "0" * 64}
    )
    assert check.status_code == 403
    assert name in check.json()["detail"]


def test_one_mistake_does_not_unlock_the_other_variables(tmp_path: Path) -> None:
    client = _app(
        tmp_path,
        WUD_ANTHROPIC_API_KEY=API_KEY,
        WUD_RELEASE_RISK_MODEL="claude-sonnet-5-6",
        WUD_RELEASE_RISK_MONTHLY_CALLS="many",
    )

    entries = _entries(client)
    assert {key: entry["editable"] for key, entry in entries.items()} == {
        "enabled": True, "api_key": False, "model": False, "monthly_calls": False,
    }  # fmt: skip
    assert entries["model"]["value"] == "claude-sonnet-5-6"
    assert _save(client, model="claude-opus-5-6").status_code >= 400


def test_a_missing_key_file_is_not_shown_as_configured(tmp_path: Path) -> None:
    client = _app(tmp_path, WUD_ANTHROPIC_API_KEY_FILE=str(tmp_path / "missing"))

    entry = _entries(client)["api_key"]
    assert (entry["configured"], entry["editable"]) == (False, False)


def test_a_damaged_stored_limit_allows_no_checks(tmp_path: Path) -> None:
    client = _app(tmp_path)
    _save(client, enabled="true", api_key=API_KEY, monthly_calls="5")
    with sqlite3.connect(_db_path(tmp_path)) as conn:
        conn.execute(
            "UPDATE web_settings SET value = 'x' WHERE key = 'release_risk.monthly_calls'"
        )

    assert _usage(client)["monthly_calls"] == 0


def test_a_copy_left_by_a_crash_is_replaced_and_removed(tmp_path: Path) -> None:
    db_path = tmp_path / "wud.sqlite"
    db_path.touch()
    leftover = tmp_path / ".wudup-claude-api-key.partial"

    leftover.write_text(API_KEY, encoding="ascii")
    write_saved_key(db_path, OTHER_KEY)
    assert not leftover.exists()

    leftover.write_text(API_KEY, encoding="ascii")
    delete_saved_key(db_path)
    assert [item.name for item in tmp_path.iterdir()] == ["wud.sqlite"]


def test_root_gives_the_key_file_to_the_database_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "wud.sqlite"
    db_path.touch()
    owner = db_path.stat()
    given: list[tuple[int, int, int]] = []

    def fake_fchown(fd: int, uid: int, gid: int) -> None:
        given.append((uid, gid, os.fstat(fd).st_size))

    monkeypatch.setattr(release_risk_key_file.os, "geteuid", lambda: 0)
    monkeypatch.setattr(release_risk_key_file.os, "fchown", fake_fchown)
    write_saved_key(db_path, API_KEY)

    # Before anything is written to it.
    assert given == [(owner.st_uid, owner.st_gid, 0)]
