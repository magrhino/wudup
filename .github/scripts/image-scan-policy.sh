#!/usr/bin/env bash
# Shared image security policy for the release/edge publisher and the scheduled
# image scan. Source this file from the repository root; it only defines
# functions. See SECURITY.md#release-image-policy.

# Print the digest-pinned Trivy scanner image from Dockerfile, so scans never
# use the binaries inside the image being scanned.
image_scanner_ref() {
  local scanner
  scanner="$(sed -n 's/^FROM \(aquasec\/trivy:[^ ]*\) AS trivy$/\1/p' Dockerfile)"
  if [[ ! "$scanner" =~ ^aquasec/trivy:[^@]+@sha256:[0-9a-f]{64}$ ]]; then
    printf 'Image scan needs a digest-pinned Trivy image in Dockerfile.\n' >&2
    return 1
  fi
  printf '%s\n' "$scanner"
}

# Programs copied unchanged from the Docker CLI and Trivy images. WUDup cannot
# patch them, only pin a newer image, so their HIGH findings do not block.
BUNDLED_PROGRAMS='[
  "usr/local/bin/docker",
  "usr/local/bin/trivy",
  "usr/local/libexec/docker/cli-plugins/docker-compose"
]'

# image_scan_findings REPORT
# Print one line per finding in a Trivy JSON report, starting with "blocks",
# "report only", or "excepted" (matched by .trivyignore.yaml). CRITICAL always
# blocks. HIGH blocks when a fix is available, except in a bundled program.
# Fails when REPORT is not a complete Trivy image report.
image_scan_findings() {
  jq -er --argjson bundled "$BUNDLED_PROGRAMS" '
    def line($result; $target):
      "\($result): \(.Severity) \(.VulnerabilityID) in \($target): \(.PkgName) \(.InstalledVersion)" +
      (if (.FixedVersion // "") == "" then " (no fix available)" else " (fixed in \(.FixedVersion))" end);
    if .SchemaVersion != 2 or ((.Results | type) != "array") or (.Results | length) == 0 then
      error("not a complete Trivy image report")
    else . end
    | [
        .Results[]
        | .Target as $target
        | ((.Vulnerabilities // [])[] |
            if .Severity == "HIGH" and
              ((.FixedVersion // "") == "" or ($bundled | index($target)) != null)
            then line("report only"; $target)
            else line("blocks"; $target) end),
          ((.ExperimentalModifiedFindings // [])[] | select(.Type == "vulnerability") | .Finding |
            line("excepted"; $target))
      ]
    | sort | if length == 0 then "no HIGH or CRITICAL findings" else .[] end
  ' "$1"
}

# scan_image_archive SCANNER SCAN_DIR ARCHIVE PLATFORM NAME
# Scan SCAN_DIR/ARCHIVE (a docker image archive) for PLATFORM. Only SCAN_DIR is
# mounted, with no registry credentials or Docker socket; SCAN_DIR/cache keeps
# the vulnerability database between scans. Every HIGH and CRITICAL finding goes
# to the log, the run summary under NAME, and SCAN_DIR/findings.txt. Fails on a finding that blocks (see
# image_scan_findings), an end-of-life OS, or any scanner or report error.
# .trivyignore.yaml is validated by scripts/check_trivyignore.py.
scan_image_archive() {
  local scanner="$1" scan_dir="$2" archive="$3" platform="$4" name="$5" findings scan_failed=0
  rm -f "$scan_dir/report.json" "$scan_dir/findings.txt"
  if ! cp .trivyignore.yaml "$scan_dir/trivyignore.yaml"; then
    printf 'Image scan needs .trivyignore.yaml in the repository root (use "vulnerabilities: []" when nothing is ignored).\n' >&2
    return 1
  fi
  docker run --rm --user "$(id -u):$(id -g)" --volume "$scan_dir:/scan" "$scanner" image \
    --input "/scan/$archive" --platform "$platform" --cache-dir /scan/cache \
    --scanners vuln --pkg-types os,library --severity HIGH,CRITICAL \
    --ignore-unfixed=false --ignorefile /scan/trivyignore.yaml --show-suppressed \
    --format json --output /scan/report.json \
    --exit-code 0 --exit-on-eol 1 --timeout 10m --no-progress || scan_failed=1
  # An old operating system fails the scan but still leaves a report to show.
  if ! findings="$(image_scan_findings "$scan_dir/report.json")"; then
    printf 'The scan of %s did not produce a complete report, so the image cannot be approved. Re-run the scan.\n' "$name" >&2
    return 1
  fi
  printf '%s\n' "$findings" | tee "$scan_dir/findings.txt"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    printf '### Vulnerabilities in %s\n\n~~~text\n%s\n~~~\n\n' "$name" "$findings" >> "$GITHUB_STEP_SUMMARY"
  fi
  if (( scan_failed )); then
    printf 'The scan of %s failed, or its operating system is no longer supported. The scanner output above says which; for an old operating system, update the base image in Dockerfile.\n' "$name" >&2
    return 1
  fi
  if [[ $'\n'"$findings" == *$'\nblocks: '* ]]; then
    printf 'Findings marked "blocks" must be fixed before %s can be published. See the release image policy in SECURITY.md.\n' "$name" >&2
    return 1
  fi
}
