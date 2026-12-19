#!/usr/bin/env bash
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
TEST_TMP="$(mktemp -d "${TMPDIR:-/tmp}/wud-image-scan-policy-test.XXXXXX")"
trap 'rm -rf "$TEST_TMP"' EXIT

# The fake scanner writes FAKE_REPORT, unless it is empty, and exits with FAKE_EXIT.
cat > "$TEST_TMP/docker" <<'FAKE_DOCKER'
#!/usr/bin/env bash
set -euo pipefail
for arg in "$@"; do
  [[ "$arg" != *:/scan || -z "$FAKE_REPORT" ]] || printf '%s\n' "$FAKE_REPORT" > "${arg%:/scan}/report.json"
done
exit "${FAKE_EXIT:-0}"
FAKE_DOCKER
chmod +x "$TEST_TMP/docker"
export PATH="$TEST_TMP:$PATH"
export GITHUB_STEP_SUMMARY="$TEST_TMP/summary.md"
export FAKE_REPORT

cd "$REPO_ROOT"
# shellcheck source=.github/scripts/image-scan-policy.sh
source .github/scripts/image-scan-policy.sh

ALPINE="/scan/image.tar (alpine 3.24.4)"
COMPOSE="usr/local/libexec/docker/cli-plugins/docker-compose"

# report TARGET SEVERITY FIXED_VERSION
report() {
  jq -cn --arg target "$1" --arg severity "$2" --arg fixed "$3" '{
    SchemaVersion: 2,
    Results: [{Target: "Python"}, {Target: $target, Vulnerabilities: [
      {VulnerabilityID: "CVE-2026-1", PkgName: "pkg", InstalledVersion: "1.0", FixedVersion: $fixed, Severity: $severity}
    ]}]
  }'
}

# expect passes|fails TEXT DESCRIPTION
expect() {
  local result=passes
  : > "$GITHUB_STEP_SUMMARY"
  scan_image_archive scanner "$TEST_TMP" image.tar linux/amd64 "test image" > "$TEST_TMP/out" 2>&1 || result=fails
  if [[ "$result" != "$1" ]] || ! grep -Fq -- "$2" "$TEST_TMP/out"; then
    printf 'expected that a scan with %s %s and says "%s", but it %s:\n' "$3" "$1" "$2" "$result" >&2
    cat "$TEST_TMP/out" >&2
    exit 1
  fi
}

FAKE_REPORT="$(report "$ALPINE" HIGH 1.1)"
expect fails "blocks: HIGH CVE-2026-1 in $ALPINE: pkg 1.0 (fixed in 1.1)" "a fixable HIGH finding in Alpine"
grep -Fq "### Vulnerabilities in test image" "$GITHUB_STEP_SUMMARY"
grep -Fq "blocks: HIGH CVE-2026-1" "$GITHUB_STEP_SUMMARY"
FAKE_REPORT="$(report Python HIGH 1.1)"
expect fails "blocks: HIGH" "a fixable HIGH finding in Python"
FAKE_REPORT="$(report "$ALPINE" HIGH "")"
expect passes "report only: HIGH CVE-2026-1 in $ALPINE: pkg 1.0 (no fix available)" "an unfixed HIGH finding"
grep -Fq "report only: HIGH CVE-2026-1" "$GITHUB_STEP_SUMMARY"
for program in "$COMPOSE" usr/local/bin/docker usr/local/bin/trivy; do
  FAKE_REPORT="$(report "$program" HIGH 1.1)"
  expect passes "report only: HIGH CVE-2026-1 in $program" "a HIGH finding in $program"
  FAKE_REPORT="$(report "$program" CRITICAL "")"
  expect fails "blocks: CRITICAL CVE-2026-1 in $program" "a CRITICAL finding in $program"
done
FAKE_REPORT="$(report "$COMPOSE-other" HIGH 1.1)"
expect fails "blocks: HIGH" "a HIGH finding in a program with a similar name"

# An entry in .trivyignore.yaml moves the finding out of Trivy's blocking list.
FAKE_REPORT="$(report "$ALPINE" CRITICAL 1.1 | jq -c '.Results[1] |= {
  Target, ExperimentalModifiedFindings: [{Type: "vulnerability", Status: "ignored", Finding: .Vulnerabilities[0]}]
}')"
expect passes "excepted: CRITICAL CVE-2026-1" "an excepted finding"

FAKE_REPORT='{"SchemaVersion":2,"Results":[{"Target":"Python"}]}'
expect passes "no HIGH or CRITICAL findings" "no findings"

# Anything but a complete report fails, even when the scanner reports success.
for FAKE_REPORT in "" "{}" '{"SchemaVersion":2}' '{"SchemaVersion":2,"Results":[]}' '{"SchemaVersion":2,"Results":[{"Target"' \
  '{"SchemaVersion":2,"Results":[{"Target":"Python","Vulnerabilities":"x"}]}'; do
  expect fails "did not produce a complete report" "the report '$FAKE_REPORT'"
done

# Trivy exits non-zero for an end-of-life operating system or a scan error.
FAKE_REPORT='{"SchemaVersion":2,"Results":[{"Target":"Python"}]}'
export FAKE_EXIT=1
expect fails "operating system is no longer supported" "a scanner failure"
FAKE_REPORT="$(report "$ALPINE" HIGH "")"
expect fails "report only: HIGH CVE-2026-1" "an old operating system, whose findings are still listed"
expect fails "operating system is no longer supported" "an old operating system"
FAKE_REPORT=""
expect fails "did not produce a complete report" "a scanner error without a report"

printf 'ok - image scan policy blocks fixable and critical findings and reports the rest\n'
