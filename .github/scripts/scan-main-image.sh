#!/usr/bin/env bash
set -euo pipefail

# Build both image variants for amd64 and arm64 from the checked-out commit and
# scan each with the release image policy, without pushing anything. Running
# this on a schedule reports new vulnerability data (for example a CVE in a
# bundled Go binary) before it blocks the next edge or release publish.
# Every image is scanned even after a failure so one run lists all of them.
# With SCAN_REPORT_DIR set, findings go to one JSON file per image there (read
# by scripts/image_scan_fix.py) instead of the log; the policy stays the same.

# shellcheck source=.github/scripts/image-scan-policy.sh
source "$(dirname "${BASH_SOURCE[0]}")/image-scan-policy.sh"
scanner_image="$(image_scanner_ref)"

scan_dir="$(mktemp -d)"
trap 'rm -rf "$scan_dir"' EXIT

cache_args=()
if [[ -n "${BUILDX_CACHE_FROM:-}" ]]; then
  cache_args=(--cache-from "$BUILDX_CACHE_FROM")
fi

report_args=()
if [[ -n "${SCAN_REPORT_DIR:-}" ]]; then
  mkdir -p "$SCAN_REPORT_DIR"
  report_args=(--format json --output /scan/report.json)
fi

passed=()
failed=()
for variant in default trivy; do
  target_args=()
  [[ "$variant" == default ]] || target_args=(--target wudup-trivy)
  for platform in linux/amd64 linux/arm64; do
    name="$variant ($platform)"
    rm -f "$scan_dir/image.tar"
    printf 'Building %s\n' "$name"
    if ! docker buildx build --platform "$platform" \
      ${target_args[@]+"${target_args[@]}"} \
      --build-arg "APT_REFRESH=${APT_REFRESH:-scheduled-scan}" \
      ${cache_args[@]+"${cache_args[@]}"} \
      --output "type=docker,dest=$scan_dir/image.tar" \
      .; then
      printf 'Could not build %s, so it was not scanned. Fix the build error above and re-run the scan.\n' "$name" >&2
      failed+=("$name: build failed")
      continue
    fi
    printf 'Scanning %s\n' "$name"
    rm -f "$scan_dir/report.json"
    if scan_image_archive "$scanner_image" "$scan_dir" image.tar "$platform" \
      ${report_args[@]+"${report_args[@]}"}; then
      passed+=("$name")
    else
      failed+=("$name: failed the image security policy or could not be scanned")
    fi
    if [[ -n "${SCAN_REPORT_DIR:-}" && -f "$scan_dir/report.json" ]]; then
      mv "$scan_dir/report.json" "$SCAN_REPORT_DIR/$variant-${platform/\//-}.json"
    fi
  done
done

if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  {
    printf '## Scheduled image scan\n\n'
    for name in ${passed[@]+"${passed[@]}"}; do
      printf -- '- %s: passed\n' "$name"
    done
    for name in ${failed[@]+"${failed[@]}"}; do
      printf -- '- %s\n' "$name"
    done
  } >> "$GITHUB_STEP_SUMMARY"
fi

if (( ${#failed[@]} )); then
  printf '\nScheduled image scan found problems that will block the next edge or release publish:\n' >&2
  printf '  - %s\n' ${failed[@]+"${failed[@]}"} >&2
  printf 'Review the scan output above and update the affected dependency (often a Dockerfile base image), then re-run this workflow.\n' >&2
  exit 1
fi
printf 'All %s images passed the image security policy.\n' "${#passed[@]}"
