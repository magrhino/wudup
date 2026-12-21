#!/usr/bin/env bash
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
TEST_TMP="$(mktemp -d "${TMPDIR:-/tmp}/wud-notify-scan-findings-test.XXXXXX")"
trap 'rm -rf "$TEST_TMP"' EXIT

# The fake keeps issues in a JSON file, so the script runs against its own output.
cat > "$TEST_TMP/gh" <<'FAKE_GH'
#!/usr/bin/env bash
set -euo pipefail
[[ "$1" == api ]]
if [[ "$2" != --method ]]; then
  [[ "${FAKE_FAIL:-}" != GET ]] || exit 1
  cat "$FAKE_ISSUES"
  exit 0
fi
method="$3" path="$4" input="$(cat)"
[[ "${FAKE_FAIL:-}" != "$method" ]] || exit 1
printf '%s %s %s\n' "$method" "$path" "$(jq -c . <<<"$input")" >> "$FAKE_LOG"
case "$method $path" in
  "POST repos/owner/repo/issues")
    jq --argjson new "$input" '. + [$new + {number: 7, state: "open"}]' "$FAKE_ISSUES" > "$FAKE_ISSUES.new" ;;
  "PATCH repos/owner/repo/issues/7")
    jq --argjson new "$input" 'map(if .number == 7 then . + $new else . end)' "$FAKE_ISSUES" > "$FAKE_ISSUES.new" ;;
  "POST repos/owner/repo/issues/7/comments") exit 0 ;;
  *) exit 9 ;;
esac
mv "$FAKE_ISSUES.new" "$FAKE_ISSUES"
FAKE_GH
chmod +x "$TEST_TMP/gh"

export PATH="$TEST_TMP:$PATH"
export FAKE_ISSUES="$TEST_TMP/issues.json"
export FAKE_LOG="$TEST_TMP/log"
export GITHUB_REPOSITORY=owner/repo
export GITHUB_REPOSITORY_OWNER=owner
export RUN_URL=https://example.invalid/run

cd "$REPO_ROOT"
# Other bot issues, pull requests, and people's issues must be left alone.
printf '[{"number":1,"state":"open","body":"unrelated"},{"number":2,"state":"open","body":null},{"number":3,"state":"open","pull_request":{},"body":"<!-- image-scan-report-only -->"}]\n' > "$FAKE_ISSUES"

notify() {
  : > "$FAKE_LOG"
  REPORT_ONLY="$1" bash .github/scripts/notify-scan-findings.sh > "$TEST_TMP/out" 2>&1
}

# expect_writes TEXT...: the requests sent, in order, each starting with TEXT.
expect_writes() {
  local expected actual
  expected="$(printf '%s\n' "$@")"
  actual="$(cut -d' ' -f1,2 "$FAKE_LOG")"
  if [[ "$actual" != "$expected" ]]; then
    printf 'expected requests:\n%s\nbut got:\n%s\n' "$expected" "$actual" >&2
    exit 1
  fi
}

state() {
  jq -r '.[] | select(.number == 7) | .state' "$FAKE_ISSUES"
}

A="report only: HIGH CVE-2026-1 in usr/local/bin/trivy: stdlib v1.27.4 (fixed in 1.27.5)"
A_NEWER="${A/v1.27.4/v1.27.6}"
B="report only: HIGH CVE-2026-10 in image (alpine): zlib 1.4 (no fix available)"
ISSUES="repos/owner/repo/issues"

notify ""
expect_writes ""

notify "$A"
expect_writes "POST $ISSUES"
grep -Fq '"assignees":["owner"]' "$FAKE_LOG"
grep -Fq 'HIGH CVE-2026-1 in usr/local/bin/trivy' "$FAKE_LOG"

# The same vulnerabilities never notify again, even with another version.
notify "$A"
expect_writes ""
notify "$A_NEWER"
expect_writes "PATCH $ISSUES/7"

# A new one is announced in a comment that names only what is new. Its ID starts
# with the known ID, which must not hide it.
notify "$A"$'\n'"$B"
expect_writes "POST $ISSUES/7/comments" "PATCH $ISSUES/7"
comment="$(grep '/comments ' "$FAKE_LOG")"
[[ "$comment" == *'CVE-2026-10 '* ]]
if [[ "$comment" == *'CVE-2026-1 '* ]]; then
  printf 'the comment repeats a known finding\n' >&2
  exit 1
fi

# A closed issue stays closed for known findings and reopens for a new one.
jq 'map(if .number == 7 then .state = "closed" else . end)' "$FAKE_ISSUES" > "$TEST_TMP/closed" && mv "$TEST_TMP/closed" "$FAKE_ISSUES"
notify "$A"
expect_writes "PATCH $ISSUES/7"
[[ "$(state)" == closed ]]
notify "$A"$'\n'"$B"
expect_writes "POST $ISSUES/7/comments" "PATCH $ISSUES/7"
[[ "$(state)" == open ]]

# When nothing is left the issue closes once; a finding that returns is new.
notify ""
expect_writes "PATCH $ISSUES/7"
[[ "$(state)" == closed ]]
notify ""
expect_writes ""
notify "$A"
expect_writes "POST $ISSUES/7/comments" "PATCH $ISSUES/7"

# Failures are reported, and a failed comment is tried again by the next scan.
for method in GET POST; do
  if FAKE_FAIL="$method" notify "$A"$'\n'"$B"; then
    printf 'a failed %s request was not reported\n' "$method" >&2
    exit 1
  fi
  grep -Fq 'you may not have been notified' "$TEST_TMP/out"
done
notify "$A"$'\n'"$B"
expect_writes "POST $ISSUES/7/comments" "PATCH $ISSUES/7"

printf 'ok - scan findings issue notifies only about new vulnerabilities\n'
