from __future__ import annotations

import base64
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import image_scan_fix as fix
import image_scan_fix_github as github

REPO = "owner/repo"
KEY, SCANNED, HEAD = "0123456789ab", "a" * 40, "b" * 40
DIGEST = "sha256:" + "a" * 64
FILES = {
    "Dockerfile": f"FROM docker:29.10.2-cli@{DIGEST} AS docker-cli\nFROM aquasec/trivy:0.77.0@{DIGEST} AS trivy\n",
    ".trivyignore.yaml": "vulnerabilities: []\n",
}
UPDATED = {**FILES, "Dockerfile": FILES["Dockerfile"].replace("29.10.2", "29.10.3")}


class FakeGitHub:
    def __init__(self) -> None:
        self.open: list[dict[str, Any]] = []
        self.changed: dict[int, list[dict[str, Any]]] = {}
        self.same_branch: list[dict[str, Any]] = []
        self.refs: list[str] = []
        self.main_files = dict(FILES)
        self.issues: list[dict[str, Any]] = []
        self.writes: list[tuple[str, str, Any]] = []

    def __call__(self, path: str, body=None, method="", paginate=False) -> Any:
        if body is not None or method:
            self.writes.append((method or "POST", path, body))
            return {"number": 7, "html_url": "https://example.invalid/7"}
        path = path.removeprefix(f"repos/{REPO}/")
        if path.startswith("pulls?state=open"):
            return self.open
        if path.startswith("pulls?state=all"):
            return self.same_branch
        if path.startswith("pulls/"):
            return self.changed.get(int(path.split("/")[1]), [])
        if path == "git/ref/heads/main":
            return {"object": {"sha": HEAD}}
        if path.startswith("git/matching-refs/"):
            return self.refs
        if path.startswith("contents/"):
            name, commit = path.removeprefix("contents/").split("?ref=")
            text = (self.main_files if commit == HEAD else FILES)[name]
            return {"content": base64.b64encode(text.encode()).decode()}
        if path.startswith("issues?"):
            return self.issues
        raise AssertionError(path)


@pytest.fixture
def fake(monkeypatch) -> FakeGitHub:
    api = FakeGitHub()
    monkeypatch.setattr(github, "gh_api", api)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return api


def pull(number=5, ref="feature", repo=REPO):
    return {"number": number, "head": {"ref": ref, "repo": {"full_name": repo}}}


def publish(tmp_path, **overrides) -> int:
    proposal = {"title": "fix: x", "body": "text", "key": KEY, "commit": SCANNED, "files": UPDATED, **overrides}
    (tmp_path / "proposal.json").write_text(json.dumps(proposal), encoding="utf-8")
    return github.main(["publish", "--proposal", str(tmp_path / "proposal.json")])


def test_publish_opens_one_branch_commit_and_pull_request(fake, tmp_path) -> None:
    assert publish(tmp_path) == 0
    branch = f"automation/image-scan-fix-{KEY}"
    assert [path for _, path, _ in fake.writes] == [f"repos/{REPO}/git/refs", "graphql", f"repos/{REPO}/pulls"]
    assert fake.writes[0][2] == {"ref": f"refs/heads/{branch}", "sha": HEAD}
    commit = fake.writes[1][2]["variables"]["input"]
    assert (commit["branch"]["branchName"], commit["expectedHeadOid"]) == (branch, HEAD)
    assert [item["path"] for item in commit["fileChanges"]["additions"]] == ["Dockerfile"]
    assert fake.writes[2][2]["base"] == "main"


def test_publish_replaces_a_leftover_branch(fake, tmp_path) -> None:
    fake.refs = ["leftover"]
    assert publish(tmp_path) == 0
    assert fake.writes[0][:2] == ("DELETE", f"repos/{REPO}/git/refs/heads/automation/image-scan-fix-{KEY}")


@pytest.mark.parametrize(
    "files",
    [{**UPDATED, "entrypoint.sh": "x"}, {**UPDATED, "Dockerfile": UPDATED["Dockerfile"] + "RUN x\n"}, FILES],
)
def test_publish_refuses_unexpected_changes(fake, tmp_path, files) -> None:
    assert publish(tmp_path, files=files) == 1
    assert fake.writes == []


def test_publish_stops_when_main_changed_the_files(fake, tmp_path) -> None:
    fake.main_files["Dockerfile"] += "# new\n"
    assert publish(tmp_path) == 0
    assert fake.writes == []


@pytest.mark.parametrize("key", ["../x", "", "0123456789AB"])
def test_publish_refuses_a_bad_key(fake, tmp_path, key) -> None:
    assert publish(tmp_path, key=key) == 1
    assert fake.writes == []


def proceeds(capsys) -> bool:
    assert github.main(["guard", "--key", KEY]) == 0
    return "proceed=true" in capsys.readouterr().out


def test_guard_stops_for_an_open_fix(fake, tmp_path, capsys) -> None:
    assert proceeds(capsys)
    fake.open = [pull(ref="automation/image-scan-fix-ffffffffffff")]
    assert not proceeds(capsys)
    assert publish(tmp_path) == 0
    assert fake.writes == []


@pytest.mark.parametrize(
    ("file", "expected"),
    [
        ({"filename": ".trivyignore.yaml"}, False),
        ({"filename": "Dockerfile", "patch": "@@\n-FROM docker:1-cli\n+FROM docker:2-cli"}, False),
        ({"filename": "Dockerfile", "patch": "@@\n+FROM aquasec/trivy:0.78.0"}, False),
        ({"filename": "Dockerfile", "patch": "@@\n FROM docker:1-cli\n+FROM python:3.16"}, True),
        ({"filename": "README.md"}, True),
    ],
)
def test_guard_stops_for_other_pull_requests_about_the_scan(fake, capsys, file, expected) -> None:
    fake.open = [pull()]
    fake.changed = {5: [file]}
    assert proceeds(capsys) is expected


def test_fork_pull_requests_cannot_block_fixes(fake, capsys) -> None:
    fake.open = [pull(ref="automation/image-scan-fix-ffffffffffff", repo="stranger/repo")]
    fake.changed = {5: [{"filename": ".trivyignore.yaml"}]}
    assert proceeds(capsys)


def test_a_fix_closed_by_the_maintainer_is_not_proposed_again(fake, tmp_path, capsys) -> None:
    assert proceeds(capsys)
    fake.same_branch = [{"number": 3}]
    assert not proceeds(capsys)
    assert publish(tmp_path) == 0
    assert fake.writes == []


def report(tmp_path, *arguments: str) -> int:
    update = {"label": "Docker CLI", "from_version": "29.10.2", "version": "29.10.3", "digest": DIGEST, "old_enough": True}
    plan = {
        "key": KEY,
        "reasons": ["CVE-2026-1234 is rated CRITICAL."],
        "findings": ["CVE-2026-1234 in x"],
        "updates_checked": True,
        "checked": [{**update, "result": "helps"}],
        "newer_majors": ["Trivy 1.0.0"],
    }
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return github.main(["report", "--plan", str(tmp_path / "plan.json"), "--run-url", "https://example.invalid", *arguments])


def issue(state="open", key=KEY, closed_days=0):
    closed = (datetime.now(UTC) - timedelta(days=closed_days)).isoformat()
    return {"number": 9, "state": state, "body": github.MARKER.format(key), "closed_at": closed}


def test_report_is_silent_in_a_dry_run(fake, tmp_path) -> None:
    assert report(tmp_path) == 0
    assert fake.writes == []


def test_report_opens_one_issue_with_the_reasons(fake, tmp_path) -> None:
    assert report(tmp_path, "--open") == 0
    [(method, path, body)] = fake.writes
    assert (method, path) == ("POST", f"repos/{REPO}/issues")
    assert "rated CRITICAL" in body["body"]
    assert "Docker CLI 29.10.3 (from 29.10.2)" in body["body"]
    assert "clears findings, so include it in the fix" in body["body"]
    assert "Trivy 1.0.0 is a newer major version" in body["body"]
    assert github.MARKER.format(KEY) in body["body"]


def test_report_updates_the_open_issue(fake, tmp_path) -> None:
    fake.issues = [issue(key="workflow")]
    assert report(tmp_path, "--open") == 0
    assert [(method, path) for method, path, _ in fake.writes] == [("PATCH", f"repos/{REPO}/issues/9")]


@pytest.mark.parametrize(("days", "writes"), [(1, 0), (8, 1)])
def test_recently_closed_issue_is_not_reopened(fake, tmp_path, days, writes) -> None:
    fake.issues = [issue("closed", closed_days=days)]
    assert report(tmp_path, "--open") == 0
    assert len(fake.writes) == writes


def test_report_explains_a_failed_workflow(fake, tmp_path) -> None:
    fake.issues = [issue("closed", key="workflow", closed_days=1)]  # may have been a different error
    arguments = ["report", "--plan", str(tmp_path / "missing.json"), "--run-url", "https://example.invalid", "--failed", "--open"]
    assert github.main(arguments) == 0
    assert "stopped with an error" in fake.writes[0][2]["body"]


def test_github_errors_are_explained(monkeypatch, capsys) -> None:
    class Result:
        returncode, stdout, stderr = 1, "", "HTTP 403"

    monkeypatch.setattr(github.subprocess, "run", lambda *a, **k: Result())
    with pytest.raises(fix.ScanFixError, match="GitHub refused"):
        github.gh_api("repos/x/y")
