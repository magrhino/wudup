#!/usr/bin/env bash
set -euo pipefail

# Keep one GitHub issue with the HIGH findings that the image scan of main only
# reports. GitHub sends no notification when an issue is edited, so a comment is
# added (and a closed issue reopened) only when a vulnerability is new. Closing
# the issue means "seen": the same findings stay quiet. The issue is closed when
# nothing is left. REPORT_ONLY holds one "report only: ..." line per finding.
: "${GITHUB_REPOSITORY:?}" "${GITHUB_REPOSITORY_OWNER:?}" "${RUN_URL:?}"
marker='<!-- image-scan-report-only -->'
api="repos/$GITHUB_REPOSITORY/issues"

stop() {
  printf 'Could not %s the scan findings issue, so you may not have been notified about new findings. See the summary of %s, then re-run this job.\n' \
    "$1" "$RUN_URL" >&2
  exit 1
}

# send METHOD PATH JSON
send() {
  gh api --method "$1" "$2" --input - <<<"$3"
}

findings="$(sed -n 's/^report only: //p' <<<"${REPORT_ONLY:-}" | sort -u)"

if ! issues="$(gh api "$api?state=all&creator=github-actions%5Bbot%5D&sort=updated&per_page=100")" ||
  ! issue="$(jq -ce --arg marker "$marker" '
    [.[] | select(.pull_request == null and ((.body // "") | contains($marker)))]
    | .[0] // {} | {number, state, body: (.body // "")}' <<<"$issues")"; then
  stop "find"
fi
number="$(jq -r '.number // empty' <<<"$issue")"
state="$(jq -r '.state // empty' <<<"$issue")"
known="$(jq -r '.body' <<<"$issue")"

if [[ -z "$findings" ]]; then
  if [[ -n "$number" ]]; then
    # shellcheck disable=SC2016 # Markdown backticks, not command substitution.
    body="$(printf '%s\n\nThe latest image scan of `main` has no report-only findings.' "$marker")"
    if [[ "$state" == open || "$known" != "$body" ]]; then
      send PATCH "$api/$number" "$(jq -cn --arg body "$body" '{body: $body, state: "closed"}')" > /dev/null || stop "close"
    fi
  fi
  printf 'No report-only findings.\n'
  exit 0
fi

# A finding is new when its vulnerability ID is not in the issue yet, so a new
# package version with the same vulnerability does not notify again.
new=""
while IFS= read -r finding; do
  read -r _ id _ <<<"$finding"
  [[ " ${known//$'\n'/ } " == *" $id "* ]] || new+="$finding"$'\n'
done <<<"$findings"

body="$(
  # shellcheck disable=SC2016 # Markdown backticks, not command substitution.
  printf '%s\n\nThe image scan of `main` found these HIGH vulnerabilities. They do not block edge or releases, because no fix is available yet or they are in the bundled `docker`, `docker-compose`, or `trivy` program. Review them before a release; the policy is in `SECURITY.md`.\n\n~~~text\n%s\n~~~\n\nEach scan updates this list. You get a comment only for a new vulnerability. Close the issue to mark the list as seen. Latest change: [scan](%s).' \
    "$marker" "$findings" "$RUN_URL"
)"

if [[ -z "$number" ]]; then
  send POST "$api" "$(jq -cn --arg body "$body" --arg owner "$GITHUB_REPOSITORY_OWNER" \
    '{title: "Image scan: vulnerabilities to review", body: $body, assignees: [$owner]}')" > /dev/null || stop "open"
  printf 'Opened an issue for the report-only findings.\n'
elif [[ -n "$new" ]]; then
  # Comment first: if it fails, the body still lacks the new IDs and the next
  # scan tries again.
  comment="$(printf 'New since the last scan:\n\n~~~text\n%s~~~\n\n[Scan](%s)' "$new" "$RUN_URL")"
  send POST "$api/$number/comments" "$(jq -cn --arg body "$comment" '{body: $body}')" > /dev/null || stop "comment on"
  send PATCH "$api/$number" "$(jq -cn --arg body "$body" '{body: $body, state: "open"}')" > /dev/null || stop "update"
  printf 'Commented on issue %s about new findings.\n' "$number"
else
  listed="$(sed -n '/^~~~text$/,/^~~~$/p' <<<"${known//$'\r'/}" | sed '1d;$d')"
  if [[ "$listed" != "$findings" ]]; then
    send PATCH "$api/$number" "$(jq -cn --arg body "$body" '{body: $body}')" > /dev/null || stop "update"
  fi
  printf 'No new report-only findings; issue %s already lists them.\n' "$number"
fi
