"""Discord notification copy, payload limits/batching, and webhook delivery.

The immutable target record and digest reasons live in web_notification_reasons;
mutable scheduler, reservation, delivery history and audit state remain in
web_release_notifications.
"""
from __future__ import annotations

import http.client
import json
import math
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TypedDict

from . import web_wud_api
from .images import image_repo_ref, image_tag
from .release_note_range import covered_releases_text
from .release_note_upstreams import LINK_ONLY_PROVIDER
from .web_effective_settings import effective_release_notification_webhook
from .web_models import (
    ReleaseNoteLink,
    ReleaseNotificationItem,
    ReleaseNotificationTrigger,
    WebSettings,
)
from .web_notification_reasons import (
    NotificationReleaseNote,
    _is_digest_update,
    _NotificationTarget,
)
from .web_redaction import redact_sensitive_text as _redact_sensitive_text
from .wud_file import is_digest_target_line

DISCORD_MESSAGE_CONTENT_LIMIT = 2000


DISCORD_EMBED_DESCRIPTION_LIMIT = 4096


DISCORD_DIGEST_ROW_LIMIT = 1500


DISCORD_DIGEST_SUBJECT_LIMIT = 160


DISCORD_DIGEST_VERSION_LIMIT = 128


DISCORD_DIGEST_REASON_LIMIT = 160


DISCORD_WEBHOOK_TIMEOUT_SECONDS = 10.0


DISCORD_WEBHOOK_USER_AGENT = "wudup-webui-release-notifications/1.0"


DISCORD_WEBHOOK_USERNAME = "WUDup Release Notes"


DISCORD_SUPPRESS_EMBEDS_FLAG = 1 << 2


DISCORD_COLOR = 0x57F287


DISCORD_SECURITY_COLOR = 0xED4245


DISCORD_DIGEST_FOOTER = "Open WUDup for full notes, digests, and apply plan."


DISCORD_DIGEST_CATEGORIES = (
    ("security_urgent", "🛡️ Critical/High security"),
    ("needs_review", "⚠️ Needs review"),
    ("worth_noting", "🟡 Worth noting"),
    ("routine", "🟢 Routine"),
)


def _notification_versions(
    target: _NotificationTarget,
    note: NotificationReleaseNote,
    metadata: web_wud_api.WudApiContainer | None,
) -> tuple[str, str]:
    current_version = str(getattr(metadata, "local_tag", "") or "")
    target_version = str(getattr(metadata, "remote_tag", "") or "")
    digest_update = _is_digest_update(target, metadata)
    if not current_version:
        current_version = image_tag(target.target.first) or target.target.tag_token
    if not target_version:
        target_version = (
            "new digest"
            if digest_update
            else target.target.desired_tag or note.release_tag
        )
    if (
        _should_annotate_latest_release(current_version, target_version)
        and note.release_tag
        and note.release_tag.lower() != "latest"
    ):
        target_version = f"latest (release {note.release_tag})"
    if not current_version:
        current_version = "current image"
    if not target_version:
        target_version = "updated image"
    return current_version, target_version


def _should_annotate_latest_release(
    current_version: str,
    target_version: str,
) -> bool:
    return target_version.lower() == "latest" or (
        current_version.lower() == "latest" and target_version == "new digest"
    )


def _notification_copy(
    settings: WebSettings,
    target: _NotificationTarget,
    note: NotificationReleaseNote,
    triggers: Sequence[ReleaseNotificationTrigger],
    *,
    image_repo: str,
    upstream_repo: str,
    update_kind: str = "",
    verbosity: str = "summary",
) -> tuple[str, str]:
    classification = getattr(note, "classification", None)
    change_type = str(getattr(classification, "change_type", "") or "")
    build_suffix = str(
        getattr(getattr(classification, "target", None), "build_suffix", "") or ""
    )
    image_rebuild = change_type == "image_rebuild"
    upstream_update = change_type == "upstream_update"
    repo = image_repo
    tag = note.release_tag or target.target.desired_tag or target.target.tag_token
    title = _notification_title(
        target,
        repo=repo,
        upstream_repo=upstream_repo,
        tag=tag,
        build_suffix=build_suffix,
        image_rebuild=image_rebuild,
        upstream_update=upstream_update,
        update_kind=update_kind,
    )
    lines = _notification_description_lines(
        settings,
        target,
        note,
        triggers,
        repo=repo,
        upstream_repo=upstream_repo,
        tag=tag,
        build_suffix=build_suffix,
        image_rebuild=image_rebuild,
        upstream_update=upstream_update,
    )
    body = str(getattr(note, "body", "") or "").strip()
    if verbosity == "full" and body:
        lines.extend(("", body))
    return title, "\n".join(lines)[:DISCORD_EMBED_DESCRIPTION_LIMIT]


def _notification_title(
    target: _NotificationTarget,
    *,
    repo: str,
    upstream_repo: str,
    tag: str,
    build_suffix: str,
    image_rebuild: bool,
    upstream_update: bool,
    update_kind: str,
) -> str:
    if image_rebuild:
        return _lsio_image_rebuild_title(repo, tag, build_suffix)
    if upstream_update:
        title = _upstream_application_update_title(repo, upstream_repo, tag)
        if title:
            return title
    return (
        f"{_notification_title_subject(repo, target)} "
        f"{_notification_title_kind(target, update_kind)}"
    )


def _notification_title_subject(repo: str, target: _NotificationTarget) -> str:
    subject = image_repo_ref(repo or target.target.repo or target.target.first)
    return subject.rsplit("/", 1)[-1] or subject or target.target.first


def _notification_title_kind(target: _NotificationTarget, update_kind: str) -> str:
    if update_kind == "digest" or is_digest_target_line(target.target):
        return "Digest Update"
    return "Tag Update"


def _lsio_image_rebuild_title(repo: str, tag: str, build_suffix: str) -> str:
    title = "LSIO image rebuild"
    if repo:
        title = f"{title}: {repo}"
    if tag:
        title = f"{title} {tag}"
    elif build_suffix:
        title = f"{title} {build_suffix}"
    return title


def _upstream_application_update_title(
    repo: str,
    upstream_repo: str,
    tag: str,
) -> str:
    title_repo = upstream_repo or repo
    if not title_repo:
        return ""
    title = f"Upstream application update: {title_repo}"
    if tag:
        title = f"{title} {tag}"
    return title


def _notification_description_lines(
    settings: WebSettings,
    target: _NotificationTarget,
    note: NotificationReleaseNote,
    triggers: Sequence[ReleaseNotificationTrigger],
    *,
    repo: str,
    upstream_repo: str,
    tag: str,
    build_suffix: str,
    image_rebuild: bool,
    upstream_update: bool,
) -> list[str]:
    lines = [f"`{target.target.first}`"]
    if target.service_key:
        lines.append(f"Service: `{target.service_key}`")
    if repo:
        lines.append(f"Repository: `{repo}`")
    if upstream_repo and upstream_repo != repo:
        lines.append(f"Upstream: `{upstream_repo}`")
    if tag:
        lines.append(f"Release: `{tag}`")
    lines.extend(_included_release_lines(note))
    if image_rebuild:
        lines.append("Update type: LinuxServer.io rebuild")
        if build_suffix:
            lines.append(f"LSIO build: `{build_suffix}`")
    elif upstream_update:
        lines.append("Update type: upstream application update")
    if note.security.outcome == "verified_critical_high":
        identifiers = ", ".join(note.security.advisory_ids[:4])
        security_line = f"Security: verified {note.security.severity.title()} advisory"
        if identifiers:
            security_line = f"{security_line} ({identifiers})"
        lines.append(security_line)
        lines.append(note.security.reason)
    elif note.security.outcome == "needs_review":
        lines.append("Security: release needs review")
        lines.append(note.security.reason)
    lines.append(_status_line(settings, note))
    if note.breaking:
        lines.append("Breaking-risk indicators were detected.")
        lines.extend(note.breaking_reasons[:3])
    if triggers:
        label = ", ".join(_trigger_label(trigger) for trigger in triggers[:5])
        lines.append(f"WUD triggers: {label}")
    return lines


def _included_release_lines(note: NotificationReleaseNote) -> list[str]:
    lines: list[str] = []
    covered = covered_releases_text(note)
    if covered:
        if note.included_releases:
            oldest = note.included_releases[-1].release_tag
            covered = f"{covered}: `{oldest}` to `{note.release_tag}`"
        lines.append(f"This update {covered}")
    if note.included_incomplete:
        lines.append(
            "Not every release in between could be checked. See the project's "
            "releases page."
        )
    return lines


def _status_line(settings: WebSettings, note: NotificationReleaseNote) -> str:
    if note.provider == LINK_ONLY_PROVIDER:
        return "Release notes are published on the upstream site; the link is included."
    if note.error and note.status in {"ready", "not_found"}:
        error = _redact_sensitive_text(settings, note.error)
        return f"Release notes may be out of date. {error}"
    if note.status == "ready":
        return "Release metadata is ready in WUDup."
    if note.status == "not_found":
        return "A matching GitHub release was not found; project links are included."
    if note.status == "missing":
        return "Release metadata was not cached before this notification."
    if note.error:
        error = _redact_sensitive_text(settings, note.error)
        return f"Release-note status: {error or note.status}"
    return f"Release-note status: {note.status}"


def _trigger_label(trigger: ReleaseNotificationTrigger) -> str:
    if trigger.type and trigger.name:
        return f"{trigger.type}/{trigger.name}"
    return trigger.name or trigger.type or trigger.id


class _DiscordPayloadBatch(TypedDict):
    index: int
    count: int
    items: list[ReleaseNotificationItem]
    payload: dict[str, object]


def _payload_batches(
    items: Sequence[ReleaseNotificationItem],
    mode: str = "digest",
) -> list[_DiscordPayloadBatch]:
    sendable = [item for item in items if not item.skipped_reason]
    if mode == "digest":
        return _digest_payload_batches(sendable)
    batches: list[_DiscordPayloadBatch] = []
    for item in sendable:
        payload: dict[str, object] = {
            "username": DISCORD_WEBHOOK_USERNAME,
            "allowed_mentions": {"parse": []},
            "embeds": [_discord_embed(item)],
        }
        batches.append(
            {
                "index": len(batches) + 1,
                "count": 1,
                "items": [item],
                "payload": payload,
            }
        )
    return batches


def _digest_payload_batches(
    items: Sequence[ReleaseNotificationItem],
) -> list[_DiscordPayloadBatch]:
    if not items:
        return []
    total_header = f"🧾 WUDup batch — {len(items)} updates found"
    batches: list[_DiscordPayloadBatch] = []
    lines: list[str] = []
    batch_items: list[ReleaseNotificationItem] = []
    current_category = ""

    def finish_batch() -> None:
        header = f"🧾 WUDup batch — {len(batch_items)} updates found"
        content = "\n\n".join((header, "\n".join(lines), DISCORD_DIGEST_FOOTER))
        batches.append(
            {
                "index": len(batches) + 1,
                "count": len(batch_items),
                "items": list(batch_items),
                "payload": {
                    "username": DISCORD_WEBHOOK_USERNAME,
                    "allowed_mentions": {"parse": []},
                    "flags": DISCORD_SUPPRESS_EMBEDS_FLAG,
                    "content": content,
                },
            }
        )

    for category, category_label in DISCORD_DIGEST_CATEGORIES:
        for item in (item for item in items if item.category == category):
            row = _digest_row(item)
            prefix = _digest_category_prefix(
                lines,
                current_category=current_category,
                category=category,
                category_label=category_label,
            )
            candidate_lines = [*lines, *prefix, row]
            candidate = "\n\n".join(
                (total_header, "\n".join(candidate_lines), DISCORD_DIGEST_FOOTER)
            )
            if batch_items and len(candidate) > DISCORD_MESSAGE_CONTENT_LIMIT:
                finish_batch()
                lines = [category_label, row]
                batch_items = [item]
            else:
                lines = candidate_lines
                batch_items.append(item)
            current_category = category
    finish_batch()
    return batches


def _digest_category_prefix(
    lines: Sequence[str],
    *,
    current_category: str,
    category: str,
    category_label: str,
) -> list[str]:
    if current_category == category:
        return []
    return ([""] if lines else []) + [category_label]


def _payload_messages(batches: Sequence[Mapping[str, object]]) -> list[str]:
    messages: list[str] = []
    for batch in batches:
        payload = batch.get("payload")
        if not isinstance(payload, Mapping):
            continue
        content = str(payload.get("content") or "")
        if content:
            messages.append(content)
    return messages


def _digest_row(item: ReleaseNotificationItem) -> str:
    subject = item.service_key or image_repo_ref(
        item.image_repo or item.image
    ).rsplit("/", 1)[-1]
    row = (
        f"• {_discord_inline(subject)[:DISCORD_DIGEST_SUBJECT_LIMIT]} "
        f"{_discord_code(item.current_version[:DISCORD_DIGEST_VERSION_LIMIT])} → "
        f"{_discord_code(item.target_version[:DISCORD_DIGEST_VERSION_LIMIT])} — "
        f"{item.reason_label[:DISCORD_DIGEST_REASON_LIMIT]}"
    )
    selected_links: list[str] = []
    for link in _digest_links(item.links):
        candidate = f"{row} — {' | '.join([*selected_links, link])}"
        if len(candidate) > DISCORD_DIGEST_ROW_LIMIT:
            break
        selected_links.append(link)
    return f"{row} — {' | '.join(selected_links)}" if selected_links else row


def _compact_digest_link_label(link: ReleaseNoteLink) -> str:
    kind = link.kind.lower()
    label = link.label.lower()
    if "advisory" in kind or "ghsa" in label or "cve" in label:
        return link.label
    if kind == "release_list":
        return "all releases"
    if "changelog" in kind or "changelog" in label:
        return "changelog"
    if kind == "lsio_release" or "lsio release" in label:
        return "LSIO release"
    if "upstream" in kind or "upstream" in label:
        return "upstream"
    if "release" in kind or "release" in label:
        return "release"
    if "project" in kind or "project" in label:
        return "project"
    return ""


def _digest_links(links: Sequence[ReleaseNoteLink]) -> list[str]:
    selected: list[str] = []
    seen: set[tuple[str, str]] = set()
    for link in links:
        compact_label = _compact_digest_link_label(link)
        if not compact_label:
            continue
        key = (compact_label, link.url)
        if not link.url or key in seen:
            continue
        seen.add(key)
        selected.append(_discord_link(compact_label, link.url))
    return selected


def _discord_inline(value: str) -> str:
    return value.replace("`", "'").replace("\n", " ").strip()


def _discord_code(value: str) -> str:
    return f"`{_discord_inline(value)}`"


def _discord_embed(item: ReleaseNotificationItem) -> dict[str, object]:
    links = [_discord_link(link.label, link.url) for link in item.links if link.url]
    fields: list[dict[str, object]] = [
        {"name": "Image", "value": f"`{item.image}`", "inline": False},
    ]
    if item.service_key:
        fields.append({"name": "Service", "value": f"`{item.service_key}`", "inline": True})
    if item.image_repo:
        fields.append(
            {"name": "Repository", "value": f"`{item.image_repo}`", "inline": True}
        )
    if item.upstream_repo and item.upstream_repo != item.image_repo:
        fields.append(
            {"name": "Upstream", "value": f"`{item.upstream_repo}`", "inline": True}
        )
    if links:
        fields.append({"name": "Links", "value": " - ".join(links)[:1024], "inline": False})
    if item.security.outcome != "ordinary":
        fields.append(
            {
                "name": "Security",
                "value": item.security.reason[:1024],
                "inline": False,
            }
        )
    if item.triggers:
        fields.append(
            {
                "name": "WUD triggers",
                "value": ", ".join(_trigger_label(trigger) for trigger in item.triggers)[:1024],
                "inline": False,
            }
        )
    embed: dict[str, object] = {
        "title": item.title[:256],
        "description": item.description[:DISCORD_EMBED_DESCRIPTION_LIMIT],
        "color": (
            DISCORD_SECURITY_COLOR
            if item.category == "security_urgent"
            else DISCORD_COLOR
        ),
        "fields": fields[:25],
    }
    first_url = next((link.url for link in item.links if link.url), "")
    if first_url:
        embed["url"] = first_url
    return embed


def _discord_link(label: str, url: str) -> str:
    safe_label = (label or "Release link").replace("[", "").replace("]", "")
    safe_url = url.replace(")", "%29")
    return f"[{safe_label}]({safe_url})"


@dataclass(frozen=True)
class _WebhookConfig:
    value: str
    source: str


def _discord_webhook(settings: WebSettings) -> _WebhookConfig:
    value, source = effective_release_notification_webhook(settings)
    return _WebhookConfig(value=value, source=source)


def _post_discord_payload(webhook_url: str, payload: Mapping[str, object]) -> None:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if urllib.parse.urlsplit(webhook_url).scheme.lower() not in {"http", "https"}:
        raise OSError(_INVALID_WEBHOOK_URL_DETAIL)
    try:
        request = urllib.request.Request(
            webhook_url,
            method="POST",
            data=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": DISCORD_WEBHOOK_USER_AGENT,
            },
        )
        with urllib.request.urlopen(
            request,
            timeout=DISCORD_WEBHOOK_TIMEOUT_SECONDS,
        ) as response:
            if response.status < 200 or response.status >= 300:
                raise urllib.error.HTTPError(
                    webhook_url,
                    response.status,
                    "Discord webhook request failed",
                    response.headers,
                    None,
                )
    # ValueError and InvalidURL messages can contain the webhook URL and token.
    # Report an OSError so callers redact, record history and finish the audit.
    except OSError:
        raise
    except (ValueError, http.client.InvalidURL):
        raise OSError(_INVALID_WEBHOOK_URL_DETAIL) from None
    except http.client.HTTPException as exc:
        raise OSError(
            f"Discord sent an incomplete or malformed response ({type(exc).__name__}). "
            "Try again later"
        ) from None


_INVALID_WEBHOOK_URL_DETAIL = (
    "the Discord webhook URL is not valid. "
    "Check that it is a complete https:// URL without spaces"
)


def _delivery_failure_reason(exc: BaseException) -> str:
    """Say in plain language why a delivery failed and what to do about it."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in {401, 403, 404}:
            return (
                f"Discord does not accept this webhook (HTTP {exc.code}). It was "
                "probably deleted or its URL is wrong. Create a new webhook in "
                "Discord, save its URL in Settings or DISCORD_WEBHOOK, then send a "
                "test notification"
            )
        if exc.code == 429:
            return (
                "Discord is limiting how often this webhook can send (HTTP 429). "
                "Wait before sending again"
            )
        if exc.code >= 500:
            return (
                f"Discord had a server problem (HTTP {exc.code}). Try again later"
            )
        return (
            f"Discord refused the message (HTTP {exc.code}). Send a test "
            "notification from Settings to check the webhook"
        )
    if isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError)):
        cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
        return (
            "WUDup could not reach Discord. Check the WUDup container's internet "
            f"access and DNS ({cause})"
        )
    return str(exc)


def _retry_after_seconds(exc: BaseException) -> float:
    """Return how long Discord asked us to wait, or 0 when it did not say."""
    if not isinstance(exc, urllib.error.HTTPError) or exc.code != 429:
        return 0.0
    retry_after = exc.headers.get("Retry-After") if exc.headers else None
    try:
        seconds = float(retry_after or 0)
    except ValueError:
        return 0.0
    return seconds if math.isfinite(seconds) and seconds > 0 else 0.0


def _test_discord_payload() -> dict[str, object]:
    items = [
        ReleaseNotificationItem(
            line_no=1,
            image="ghcr.io/magrhino/wudup:latest",
            service_key="system/wudup",
            title="WUDup test notification",
            description="Representative mutable-tag digest row.",
            status="ready",
            image_repo="magrhino/wudup",
            upstream_repo="magrhino/wudup",
            current_version="latest",
            target_version="latest (release v1.2.3)",
            category="needs_review",
            reason_code="mutable_latest",
            reason_label="mutable latest tag",
            links=[
                ReleaseNoteLink(
                    label="GitHub release",
                    url="https://github.com/magrhino/wudup/releases",
                    kind="github_release",
                )
            ],
        ),
        ReleaseNotificationItem(
            line_no=2,
            image="lscr.io/linuxserver/jellyfin:latest",
            service_key="media/jellyfin",
            title="Jellyfin test notification",
            description="Representative LSIO digest row.",
            status="ready",
            image_repo="linuxserver/docker-jellyfin",
            upstream_repo="jellyfin/jellyfin",
            current_version="latest",
            target_version="latest (release v10.11.0)",
            category="needs_review",
            reason_code="lsio_latest",
            reason_label="LSIO image update via mutable latest",
            links=[
                ReleaseNoteLink(
                    label="LSIO release",
                    url="https://github.com/linuxserver/docker-jellyfin/releases",
                    kind="lsio_release",
                ),
                ReleaseNoteLink(
                    label="Upstream release",
                    url="https://github.com/jellyfin/jellyfin/releases",
                    kind="github_release",
                ),
            ],
        ),
    ]
    payload = _digest_payload_batches(items)[0]["payload"]
    assert isinstance(payload, dict)
    return payload
