# Release-Note Notifications

WUDup can post release information to Discord from the WebUI after WUD API
polling sees pending updates, after you preview selected pending updates, or
after a successful apply run. GitHub token values must come from the
WUDup/WebUI runtime environment or another host-local secret store. Discord
webhooks can come from those same places or from the WebUI-managed webhook
field.

## WebUI Workflow

Release-note notifications default disabled. Enable them from Settings, or set
`WUD_RELEASE_NOTES_ENABLED=true` in the WebUI runtime environment to force the
value and make the Settings toggle read-only. Sending notifications is a WebUI
mutation, so the server must also run with `WUD_WEB_MUTATIONS_ENABLED=true`.

Configure a Discord webhook from Settings, or set `DISCORD_WEBHOOK` in the
WUDup runtime environment. Environment webhooks override and disable the
WebUI-managed webhook field.

The Settings test-webhook action sends a representative summary notification
through the same formatter used for real notifications. Use a private Discord
test channel to verify the rendered message before enabling automatic delivery.
Confirm that the resolved release appears beside mutable `latest`, the Jellyfin
row is identified as an LSIO image update, Markdown links remain clickable
without expanding into separate link-preview cards, and the rows remain readable
in both desktop and narrow/mobile Discord clients.

WUDup polls WUD's API for pending updates and builds Discord payloads in Python
from the shared pending-line representation. It previews the notification
without the webhook URL, posts a categorized summary, and splits it only when
it reaches Discord's message limit. Send history ensures duplicates follow
WUDup's resend policy. The summary's categories and reason labels come from WUD
and release-note metadata; WUDup does not generate or summarize prose with AI.
Optional [AI risk checks](release-risk-checks.md) appear only in the WebUI.
Use the delivery mode setting to choose API polling on detection or on-demand
sends from preview/apply flows.

If a scheduled send fails, WUDup keeps the notifications pending and waits
before trying again: 2 minutes at first, doubling up to 1 hour, or longer when
Discord asks for it. Repeated failures share one History entry that shows the
reason, the number of failed attempts, and the next attempt. A failure that
continues for more than a day starts a new entry and a new round of waits, so it
stays visible in History. After you fix the
webhook, send a test notification from Settings to resume scheduled sends on the
next check. Manual sends and tests never wait.

Release-note prioritization starts only after WUD reports an actionable update.
It does not discover candidates independently or change WUD's watch behavior.
Existing Docker Hub deployments should set
`WUD_REGISTRY_HUB_PUBLIC_WATCHDIGEST=true`, as the current Compose examples do,
so WUD can report same-tag digest changes.

Example summary notification:

```text
🧾 WUDup batch — 4 updates found

🛡️ Critical/High security
• home/home-assistant `2026.5.1` → `2026.5.3` — High security update (GHSA-AAAA-BBBB-CCCC) — [GHSA-AAAA-BBBB-CCCC](https://example.invalid/advisory)

⚠️ Needs review
• media/qbittorrent `5.1.4` → `5.2.2` — release notes unavailable

🟡 Worth noting
• media/radarr `5.21.1` → `5.22.0` — minor update with release notes — [release](https://example.invalid/release)

🟢 Routine
• home/home-assistant `2026.5.1` → `2026.5.3` — patch update with release notes — [release](https://example.invalid/release)

Open WUDup for full notes, digests, and apply plan.
```

`Critical/High security`, `Needs review`, `Worth noting`, and `Routine` are
assigned by priority-ordered rules. Security evidence takes priority over
breaking and SemVer cues, which remain visible as secondary context.
Available release, upstream, changelog, or project links use compact labels.
Raw digests and full release bodies remain in WUDup details instead of the
summary notification.

Some projects publish a GitHub release whose body only links to a Markdown
changelog, for example `[changelog](https://github.com/owner/app/blob/main/CHANGELOG.md)`.
When the release body has little text of its own, WUDup fetches that file from
`raw.githubusercontent.com` (HTTPS only, at most 512 KiB, 6-second timeout, no
GitHub token) and appends the section whose heading names the release version.
Breaking-change and security detection then read those changes, the summary
gains a `changelog` link, and full-verbosity notifications include the section.
If the file cannot be loaded or has no heading for the version, the release
notes keep the GitHub release text and WUDup logs why. Changelog text WUDup
already loaded for the same release is kept, with its warnings, even if the file
is later removed or the release is edited. An outdated warning can therefore stay
until the next release or until the changelog section loads again.

## Updates That Cover Several Releases

When an update jumps versions, such as `v1.7.8` to `v1.8.1`, WUDup also reads the
GitHub releases in between. The release-notes panel says how many releases the
update covers and lists the earlier ones, newest first. Breaking-change and
security checks read all of them and name the release that raised a warning.
Discord summaries show the count, name a flagged release, and link the project's
releases page.

Drafts are left out, and prereleases count only when the update itself is one.
WUDup shows at most 25 releases per update, from the 100 most recent, and says
`at least` when there may be more. A release that already raised a warning stays
listed even when newer ones fill the list. WUDup reads at most five linked changelog files for
the releases in between, and keeps changelog text it already read. A changelog
over the size limit counts as unchecked. Very long notes are checked but only linked. If GitHub cannot list the releases, WUDup shows the
offered release and tries again after 15 minutes. While a release in between is
unchecked, the WebUI and Discord say so and Discord never lists the update as
routine. Tags that name no version, such as `latest`, and
LinuxServer.io images show one release as before.

## Security Evidence

WUDup scans the resolved release title and body for bounded urgency signals,
including `UPDATE ASAP`, `critical`, `security`, GHSA IDs, CVE IDs, a bare
`CVE` mention, GitHub advisory links, and common vulnerability wording such as
`vulnerability`, `exploit`, `authentication bypass`, `SMTP injection`, `remote
code execution`, `XSS`, `SSRF`, `path traversal`, and `privilege escalation`. A
keyword is only a reason to review or fetch structured
advisory data; it never proves that the running image is affected.

A LinuxServer.io rebuild keeps the upstream version and repeats the upstream
notes you already run under `Remote Changes`. For those rebuilds WUDup scans
only the rest of the release, such as `LinuxServer Changes`, so a rebuild is
flagged when LinuxServer's own changes mention a security fix and not because
of an upstream fix that is already installed.

Each release has one of three outcomes:

- **Verified Critical/High**: a published, non-withdrawn GitHub advisory has
  Critical or High structured severity; its repository or package exactly
  matches the resolved image/upstream; the current version is in the structured
  vulnerable range; and the exact pending target is at or beyond a structured
  patched version and outside the vulnerable range.
- **Needs review**: release notes signal urgency, but severity, identity,
  current/target version evidence, or advisory lookup is missing or ambiguous.
  Mutable tags such as `latest` and digest-only evidence remain here even when
  the linked advisory is Critical.
- **Ordinary**: the release has no security urgency signal. No advisory request
  is made.

Version proof deliberately accepts only `v?MAJOR.MINOR[.PATCH]`, exact-version
lists, and comma-separated `<`, `<=`, `>`, `>=`, or `=` comparisons.
Prereleases, wildcards, branches, suffixes, malformed values, and compound
ranges are not treated as verified exposure. WUDup extracts at most eight
advisory IDs and resolves at most four advisories per update, starting with the
offered release. If no fetched
advisory independently proves exposure, capped, rate-limited, timed-out, or
failed lookups become `Needs review`. `advisory_lookup_failed`,
`advisory_unresolved`, and `security_backfill_failed` use the 15-minute cache
interval; capped `advisory_lookup_truncated` results retain the normal six-hour
successful-release interval. LinuxServer notes whose upstream release could not
be looked up also use the 15-minute interval, and stay in place while GitHub
cannot be reached. If one advisory does prove exposure, the result
remains verified and notes that additional lookup was incomplete.

Verified Critical/High items are sent through the configured Discord webhook
on the next scheduler cycle (unless scheduled sends are waiting after a failure)
even when delivery mode is `on_demand`, and they
are ordered before ordinary release notifications in `on_detection` mode.
Their stable history key includes the update identity, release, severity,
advisory IDs, current version/digest, and target version/digest. A successful
key does not resend after a cooldown; a materially changed exposure can notify
again, and failed or stale in-progress attempts remain retryable through the
existing notification history.

Snoozing an update affects Pending selection, not verified security delivery.
Release-note notification code never plans, applies, pulls, restarts, or
otherwise installs an update. Review and apply remain explicit manual actions
with the existing confirmation and safety checks.

Message grouping defaults to **Summary**, which sends one categorized batch and
is unrelated to container image digests. WUDup retains the stored value
`digest` for compatibility with existing WebUI settings, so no migration is
required.

Choose **Per container** for one detailed notification per update. Its stored
value remains `per_container`; full verbosity appends the release body and
truncates it to Discord's embed limits.

## Removed Shell Notifier

The WUD shell callbacks and notifier scripts (`on-update.sh`,
`release-notes-to-discord.sh`, `github-release-embed.sh`, `tag-manager.sh`)
were removed; the `legacy-file-mode` git tag keeps them for reference. Set
`DISCORD_WEBHOOK` on the WUDup container or in WebUI Settings instead, remove
WUD command triggers that call `/wud/*.sh`, and recreate the stack.

## LinuxServer.io Mapping

The WebUI maps LinuxServer.io image repositories (`linuxserver/docker-xyz`) to
an upstream `Owner/Repo` entry in `upstreams.txt`. Images without an entry are
reported as unsupported with a missing-mapping error.

For containers without a separate upstream release source, map the image
repository to itself to use only its GitHub image releases. Socket-proxy is
configured this way, including when pulled from GHCR:

```text
# Image-only releases; preserve this manual override during map refreshes.
linuxserver/docker-socket-proxy: linuxserver/docker-socket-proxy
```

To enable another container, add a sorted entry in `wud/upstreams.txt` with the
same `linuxserver/docker-<name>` repository on both sides. Keep an explanatory
comment immediately above it so the refresh script preserves the override.
The WebUI skips upstream enrichment for these entries.

The LinuxServer.io release is authoritative for LSIO image updates. LSIO-only
image updates and rebuilds stop after that release is resolved and do not
require an upstream release match. Confirmed upstream application updates can
include an upstream release as optional enrichment; a missing match does not
downgrade the LSIO release-note status.

The WebUI also treats LinuxServer.io `version-*` tags, including branch-specific
tags such as `libtorrentv1-version-*`, as upstream-tracking aliases that still
receive LinuxServer.io image rebuilds.

## Packaging Repo And Official Image Mapping

Some images name a packaging repo as their source, and that repo publishes stub
release notes or none. Docker Official Images such as `caddy` or `postgres`
usually have no source label at all. `wud/release-note-upstreams.txt` points
these at the upstream that publishes the notes:

```text
github.com/curl/curl-container: curl/curl
caddy: caddyserver/caddy
postgres: https://www.postgresql.org/docs/release/
```

WUDup applies the map after it has found a source: the image's
`org.opencontainers.image.source` label, a GitHub WUD link, or the repo behind a
`ghcr.io/<owner>/<image>` image. A `github.com/<owner>/<repo>` key applies when
the found repo is that packaging repo, so map a GHCR image by its
`github.com/` key. An image key, such as `caddy` or `quay.io/<owner>/<image>`,
applies when WUDup found no GitHub repo for the image. It also wins over a mapped
packaging repo, because an image can inherit its base image's source label
(`openspeedtest/latest` carries nginx-unprivileged's), and then no `Packaging
repo` link is added. A found repo that the map does not list, such as one from a
WUD link, is always kept. The value is either
the GitHub repo to read releases from, or an `https://` link for an upstream
that does not publish GitHub releases.
WUDup shows the upstream as the source and adds a `Packaging repo` link. A
link-only entry is shown as an `Upstream release notes` link without a GitHub
lookup.

WUDup looks for a GitHub release whose tag matches the image tag (`2.11.9` or
`v2.11.9`). When none does, it matches the upstream's recent releases by
version, so `nginx/nginx` (`release-1.29.4`) and `curl/curl` (`curl-8_23_0`)
still resolve. If no release matches, WUDup shows the project link.

To change the map, add a sorted entry and run
`tests/test-release-note-upstreams-map.sh`. LinuxServer.io images use
`upstreams.txt` instead.

### Per-Container Override With `wud.link.template`

For an image that has no GitHub source label, you can set WUD's
`wud.link.template` label on the container to a GitHub URL. WUD renders that
template into the container's `link` field in its API, and WUDup takes the
`owner/repo` from it as the release-note source:

```yaml
labels:
  - wud.link.template=https://github.com/redis/redis/releases
```

WUDup uses the link only when the image's `org.opencontainers.image.source`
label is missing or is not a GitHub URL. It does not replace a GitHub source
label; add a `github.com/<owner>/<repo>` map entry for that case. A link to a
site other than GitHub is ignored for release notes. Template variables such as
`${major}` need `$$` escaping in Compose files.

## WebUI Release Links

The WebUI uses a separate Python service for structured release-note metadata.
It does not parse Discord embeds. The WebUI cache uses
the same `GITHUB_TOKEN` for rate limits and can use `WUD_WEB_UPSTREAM_MAP` to
point at a custom LinuxServer.io upstream map. WebUI-sent Discord notifications
use `DISCORD_WEBHOOK` first. When it is not set, the Settings page can save a
Discord webhook URL in SQLite. Settings responses only report whether that
stored webhook is configured; the raw URL is not returned to the browser.

When a refresh fails, WUDup keeps the last good notes for the same update,
including the breaking and security flags, and marks them `May be out of date`
with the reason, in the WebUI and in Discord. It tries again after 15 minutes. An update whose notes were
never loaded shows the error instead. Incomplete notes caused by transient linked
changelog, advisory, or installed-release lookup failures also retry after 15
minutes, even on the first fetch. Complete results keep the six-hour interval.

## Secrets And Logs

Do not commit webhook URLs, GitHub tokens, or private service URLs. Use
environment variables, Compose secrets, host-local config, or
the WebUI-managed webhook field. Treat the WebUI SQLite database as
secret-bearing if you store a webhook there.

WebUI Settings responses, audit
records, support bundles, and send errors also redact webhook values. Avoid
copying raw environment dumps or SQLite rows into issues or pull requests.
