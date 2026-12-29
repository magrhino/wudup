# AI Release Risk Checks

WUDup can ask Claude to read a pending update's release notes and say how risky
the update looks. The answer is a risk level, a short reason, and anything the
notes say you must do before updating.

Checks are off by default and run only when you ask for one. Answers are advice:
they never apply, block, select, or snooze an update, and they never replace the
**Possible breaking** or security warnings, which WUDup works out without AI.

## Turn Checks On

1. Create a Claude API key in the Claude Console. API use is billed to that
   account, so a separate key for WUDup with a low spending limit is safest.
2. Set `WUD_WEB_MUTATIONS_ENABLED=true` on the WUDup container. This also allows
   updates from the WebUI. See
   [Read-only and mutations](webui-container.md#read-only-and-mutations).
3. Open **Settings > AI risk checks**, turn checks on, paste the key, and save.

No restart is needed. The model and the number of checks per month are in the same
place. The Docker image already includes the Claude client.

### Use Environment Variables Instead

You can also set any of these on the container and recreate it:

```yaml
environment:
  WUD_RELEASE_RISK_ENABLED: "true"
  WUD_ANTHROPIC_API_KEY_FILE: /run/secrets/anthropic_api_key
```

Mount the key as a Compose secret at that path, as described in
[Secrets](../CONFIGURATION.md#secrets). A variable that is set wins over its
Settings value and makes that field read-only; the other fields stay editable.
With `WUD_RELEASE_RISK_ENABLED=false`, checks stay off and the other variables are
ignored. See
[Release Risk Checks](../CONFIGURATION.md#release-risk-checks) for every variable
and its default.

## WebUI Workflow

Pending shows a **Check risk** button on each update whose notes say enough to
judge. The button above the list checks every unchecked update shown there, one
at a time. It stops when the monthly limit is reached or two checks in a row
fail.

| Answer | Meaning |
|---|---|
| `high` | Likely to break the service or lose data unless you act first. |
| `medium` | Affects only some setups, cannot be undone, or needs a step before updating. |
| `low` | The notes describe the changes and none needs attention. |
| `unknown` | The notes do not say enough to judge. |

A required step appears as **Before updating**. Open the release notes panel for
the reason, the model, and which releases it read. Always read the notes yourself
for a service you depend on.

## What Is Sent To Anthropic

Each check sends the project name, and the tag, title, and cleaned notes of each
release the update brings. It does not send container names, Compose files,
hostnames, your installed version, or settings.

Requests go only to `https://api.anthropic.com`. Loading a page, refreshing
release notes, and scheduled jobs never call Claude.

## Skipped Versions

When an update jumps versions, the check reads the releases in between as well as
the newest one. A setting removed in `v3.0.0` therefore still counts when you
update from `v2.39.0` to `v3.0.1`. See
[Updates That Cover Several Releases](release-note-notifications.md#updates-that-cover-several-releases)
for how WUDup finds them.

WUDup cannot collect skipped releases for LinuxServer.io images or for tags that
name no version, such as `latest`. Those checks read the offered release only,
and the panel says so.

## Note Cleanup

Generated release notes repeat a lot of text that says nothing about risk. Before
sending them, WUDup removes:

- links back to pull requests and commits, with the author credits beside them;
- images, HTML tags, and comments;
- sections LinuxServer.io repeats from the app's own notes;
- minor dependency and translation updates, replaced by a count.

A line is dropped only when all of it is known noise. Security, database, and
major version updates stay, as do settings, code blocks, and anything uncertain.
Cleanup affects only what Claude reads; the WebUI and Discord show the original
notes.

## When A Check Cannot Say Low

A missing warning must not look like a safe update. WUDup changes a `low` answer
to `unknown` when:

- the notes were longer than 60,000 characters and were cut;
- a skipped release could not be read;
- a release only links to a changelog file on GitHub, and it could not be read;
- LinuxServer.io notes describe only the image and not the app.

A `low` answer that still names a step to take becomes `medium`. The first three
cases are marked `partial notes`. When notes are cut, releases WUDup already
flagged are read before the other skipped ones.

WUDup skips the check, without calling Claude, when the notes only name a new
version or link a changelog, and when an image was rebuilt with the app version
you already run.

## Limits And Cost

**Checks per month** limits requests per calendar month in UTC.
Pending shows the checks and tokens used. A failed request counts when it may have
reached Claude, because it may have been billed. WUDup does not retry on its own,
so each update you check is at most one request.

Answers are saved in the WUDup database and shared by containers whose update
brings the same releases. A saved answer costs nothing to show again. When the
notes, the model, or WUDup's question change, the old answer is no longer shown
and you can check again.

## Trust And Safety

Release notes are written by other people and could try to mislead the check.
WUDup marks them as untrusted text, gives Claude no tools, accepts only a short
answer in a fixed format, and shows that answer as plain text. This lowers the
risk but does not remove it: text hidden in the notes can still reach Claude in
some layouts, and Claude can be wrong or miss a change.

Treat `low` as "nothing found in the notes", not as "safe". Keep backups and use
the normal plan-first apply flow.

## Secrets And Logs

A key saved in Settings goes into `wudup-claude-api-key`, a file next to the WUDup
database that only the WUDup account can read. It is not in the database, so
database copies and backups never contain it. It is not encrypted: anyone who can
copy the whole WUDup data folder, or get into the container, can read it. For
stronger separation, use `WUD_ANTHROPIC_API_KEY_FILE` with a secret kept outside
that folder.

Settings is write-only for the key. It shows whether a key is configured and never
returns it to the browser. **Clear key** deletes the file. If you restore only the
database, Settings asks you to enter the key again. If you later switch to an
environment variable, Settings reminds you that the saved key is still stored, and
you can clear it there.

The key is never written to logs or History, and support bundles redact it. Logs
record only the model and token counts of a finished check, or why one failed.

WUDup ignores the plain `ANTHROPIC_API_KEY` name so that it cannot change a
managed stack that uses it.

## Troubleshooting

| Message or symptom | What to do |
|---|---|
| No **Check risk** button | Turn checks on and enter a key in **Settings > AI risk checks**. |
| Button or Settings field is disabled | Set `WUD_WEB_MUTATIONS_ENABLED=true`. If only one field is locked, a variable sets it. |
| `saved Claude API key is missing` | Only the database was restored. Enter the key again. |
| `too little detail to judge the risk` | The notes name no changes. Open the project's release page. |
| `Claude rejected the API key` | Enter the key again in Settings, or fix the variable or file and recreate the container. |
| `credit has run out` | Add credit in the Claude Console. |
| `limit of 200 risk checks is used up` | Raise **Checks per month** in Settings or wait until next month. |
| `These release notes changed` | Refresh the page and check again. |
