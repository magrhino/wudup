"""GitHub side of the image scan fix workflow: find duplicates, open PR or issue.

The only writes are one new branch with one commit, one pull request, and one
issue. There is deliberately no merge or approve call in this module.
See scripts/image_scan_fix.py for how fixes are chosen.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from image_scan_fix import (
    ScanFixError,
    check_changes,
    set_output,
    summarize,
    updates_text,
)

BRANCH_PREFIX = "automation/image-scan-fix-"
ISSUE_AUTHOR = "github-actions%5Bbot%5D"  # URL-encoded github-actions[bot]
ISSUE_TITLE = "Image scan needs a maintainer decision"
MARKER = "<!-- image-scan-fix:{} -->"
# Workflow errors share one key, because a run that broke has no findings.
WORKFLOW_KEY = "workflow"
# Closing an issue means "handled"; do not raise the same findings again right
# away. Workflow errors are always raised, since two of them can differ.
ISSUE_QUIET = timedelta(days=7)
FILES = ("Dockerfile", ".trivyignore.yaml")
PIN_CHANGE = re.compile(r"^\+FROM (?:docker|aquasec/trivy):", re.MULTILINE)


def gh_api(path: str, body: dict[str, Any] | None = None, method: str = "", paginate: bool = False) -> Any:
    command = ["gh", "api", path]
    if method:
        command += ["--method", method]
    if paginate:
        command += ["--paginate", "--slurp"]
    if body is not None:
        command += ["--input", "-"]
    result = subprocess.run(
        command, input=json.dumps(body) if body is not None else None, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise ScanFixError(f"GitHub refused a request to {path.split('?')[0]}: {result.stderr.strip()[:300]}")
    data = json.loads(result.stdout) if result.stdout.strip() else None
    if paginate:
        return [item for page in data or [] for item in page]
    return data


def repository() -> str:
    return os.environ["GITHUB_REPOSITORY"]


def existing_fix() -> str:
    """Describe an open pull request that already handles the scan, if any."""
    repo = repository()
    for pull in gh_api(f"repos/{repo}/pulls?state=open&per_page=100", paginate=True):
        # Anyone can open a fork PR, so a fork must not be able to block fixes.
        if ((pull["head"].get("repo") or {}).get("full_name")) != repo:
            continue
        number = pull["number"]
        if pull["head"]["ref"].startswith(BRANCH_PREFIX):
            return f"Pull request {number} from this workflow is still open."
        for file in gh_api(f"repos/{repo}/pulls/{number}/files?per_page=100", paginate=True):
            if file["filename"] == ".trivyignore.yaml" or (
                file["filename"] == "Dockerfile" and PIN_CHANGE.search(file.get("patch") or "")
            ):
                return f"Open pull request {number} already changes {file['filename']} for the image scan."
    return ""


def earlier_pull(key: str) -> str:
    repo = repository()
    owner = repo.split("/")[0]
    pulls = gh_api(f"repos/{repo}/pulls?state=all&head={owner}:{BRANCH_PREFIX}{key}")
    return f"Pull request {pulls[0]['number']} already proposed exactly this fix." if pulls else ""


def command_guard(args: argparse.Namespace) -> None:
    reason = existing_fix() or earlier_pull(args.key)
    set_output("proceed", "false" if reason else "true")
    if reason:
        summarize(f"## Image scan fix: nothing to open\n\n{reason}")


def _file_at(commit: str, name: str) -> str:
    data = gh_api(f"repos/{repository()}/contents/{name}?ref={commit}")
    return base64.b64decode(data["content"]).decode("utf-8")


def command_publish(args: argparse.Namespace) -> None:
    proposal = json.loads(Path(args.proposal).read_text(encoding="utf-8"))
    if not re.fullmatch(r"[0-9a-f]{12}", proposal["key"]) or not re.fullmatch(r"[0-9a-f]{40}", proposal["commit"]):
        raise ScanFixError("The proposed fix is incomplete, so no pull request was opened.")
    if set(proposal["files"]) != set(FILES):
        raise ScanFixError("The proposed fix changes unexpected files, so no pull request was opened.")
    if reason := existing_fix() or earlier_pull(proposal["key"]):
        summarize(f"No pull request was opened. {reason}")
        return

    repo = repository()
    head = gh_api(f"repos/{repo}/git/ref/heads/main")["object"]["sha"]
    current = {name: _file_at(head, name) for name in FILES}
    if current != {name: _file_at(proposal["commit"], name) for name in FILES}:
        summarize("No pull request was opened. `main` changed the scanned files meanwhile; the next failed scan starts over.")
        return
    check_changes(current, proposal["files"], datetime.now(UTC).date())

    branch = f"{BRANCH_PREFIX}{proposal['key']}"
    if gh_api(f"repos/{repo}/git/matching-refs/heads/{branch}"):
        # Left over from an earlier run that stopped before opening its PR.
        gh_api(f"repos/{repo}/git/refs/heads/{branch}", method="DELETE")
    gh_api(f"repos/{repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": head})
    result = gh_api(
        "graphql",
        {
            "query": "mutation($input: CreateCommitOnBranchInput!) { createCommitOnBranch(input: $input) { commit { oid } } }",
            "variables": {
                "input": {
                    "branch": {"repositoryNameWithOwner": repo, "branchName": branch},
                    "expectedHeadOid": head,
                    "message": {"headline": proposal["title"]},
                    "fileChanges": {
                        "additions": [
                            {"path": name, "contents": base64.b64encode(text.encode()).decode()}
                            for name, text in proposal["files"].items()
                            if text != current[name]
                        ]
                    },
                }
            },
        },
    )
    if result.get("errors"):
        raise ScanFixError("GitHub did not accept the commit, so no pull request was opened.")
    pull = gh_api(
        f"repos/{repo}/pulls",
        {"title": proposal["title"], "head": branch, "base": "main", "body": proposal["body"]},
    )
    summarize(f"Opened pull request {pull['number']} for review: {pull['html_url']}")


def issue_body(reasons: list[str], updates: str, findings: list[str], run_url: str, key: str) -> str:
    if key == WORKFLOW_KEY:
        text = "An edge or scheduled image scan run of `main` failed, and the image scan fix workflow could not finish."
    else:
        text = (
            "The image security scan of `main` fails, which can block edge and release publishing. "
            "The image scan fix workflow did not open a pull request, because this needs a maintainer."
        )
    text += "\n\n**Why**\n\n" + "".join(f"- {reason}\n" for reason in reasons)
    if updates:
        text += f"\n**Updates checked**\n\n{updates}"
    if findings:
        text += "\n**Findings left after checking for updates**\n\n" + "".join(f"- {item}\n" for item in findings)
    if key == WORKFLOW_KEY:
        step = "fix the error it shows. For a missing or expired token, see Automated Scan Fixes in `docs/DEVELOPMENT.md`."
    else:
        step = "update the affected dependency or add a dated entry to `.trivyignore.yaml` as described in `SECURITY.md`."
    return f"{text}\n**What to do:** review the [workflow run]({run_url}), then {step}\n\n{MARKER.format(key)}"


def command_report(args: argparse.Namespace) -> None:
    plan: dict[str, Any] = {}
    reasons: list[str] = []
    for path in (args.plan, args.answers):
        if path and Path(path).is_file():
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            plan = data if path == args.plan else plan
            reasons += data.get("reasons") or []
    key = plan.get("key") or WORKFLOW_KEY
    if args.failed or not reasons:
        key = WORKFLOW_KEY
        reasons.append("The workflow itself stopped with an error or ran out of time. Its log says what failed.")
    updates = updates_text(plan, proposed=False) if plan.get("key") else ""
    body = issue_body(reasons, updates, plan.get("findings") or [], args.run_url, key)
    summarize(f"## Needs a maintainer\n\n{body}")
    if not args.open:
        print("Dry run: no issue was opened.")
        return

    repo = repository()
    issues = [
        issue
        for issue in gh_api(f"repos/{repo}/issues?state=all&creator={ISSUE_AUTHOR}&sort=updated&per_page=100")
        if "pull_request" not in issue and "<!-- image-scan-fix:" in (issue.get("body") or "")
    ]
    for issue in issues:
        if issue["state"] == "open":
            gh_api(f"repos/{repo}/issues/{issue['number']}", {"body": body}, method="PATCH")
            print(f"Updated open issue {issue['number']}.")
            return
    recent = datetime.now(UTC) - ISSUE_QUIET
    for issue in issues if key != WORKFLOW_KEY else []:
        if MARKER.format(key) in issue["body"] and datetime.fromisoformat(issue["closed_at"]) > recent:
            print(f"Issue {issue['number']} for the same problem was closed less than {ISSUE_QUIET.days} days ago.")
            return
    issue = gh_api(f"repos/{repo}/issues", {"title": ISSUE_TITLE, "body": body, "labels": ["needs-triage"]})
    print(f"Opened issue {issue['number']}.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(required=True)
    guard = commands.add_parser("guard")
    guard.add_argument("--key", required=True)
    guard.set_defaults(handler=command_guard)
    publish = commands.add_parser("publish")
    publish.add_argument("--proposal", required=True)
    publish.set_defaults(handler=command_publish)
    report = commands.add_parser("report")
    report.add_argument("--plan", default="")
    report.add_argument("--answers", default="")
    report.add_argument("--run-url", required=True)
    report.add_argument("--failed", action="store_true")
    report.add_argument("--open", action="store_true")
    report.set_defaults(handler=command_report)
    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except ScanFixError as exc:
        print(f"::error title=Image scan fix stopped::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
