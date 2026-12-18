from __future__ import annotations

import json
import re
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_trivyignore  # noqa: E402
import image_scan_fix as fix  # noqa: E402

TODAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 18, tzinfo=UTC)
OLD, NEW = "sha256:" + "a" * 64, "sha256:" + "b" * 64
DOCKERFILE = (
    f"FROM docker:29.10.2-cli@{OLD} AS docker-cli\n\n"
    f"FROM aquasec/trivy:0.77.0@{OLD} AS trivy\n\n"
    f"FROM python:3.15.2-alpine3.24@{OLD} AS wudup-runtime\nRUN true\n"
)
IGNORE = "# Policy comment\nvulnerabilities:\n  - id: CVE-2026-78661\n    statement: old\n    expired_at: 2027-01-09\n"
STATEMENT = "An attacker would need to send a crafted hostname to a command the operator runs."
DOS = "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H"
LEAK = "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:L/I:N/A:N"
WRITE = "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:N/VI:H/VA:N/SC:N/SI:N/SA:N"


def finding(cve="CVE-2026-97044", target=fix.COMPOSE_PATH, image="default-linux-amd64", **overrides):
    values = {
        "image": image,
        "target": target,
        "cve": cve,
        "package": "stdlib",
        "installed": "v1.27.4",
        "fixed": "1.27.5",
        "severity": "HIGH",
        "description": "Excessive CPU use.",
    }
    return fix.Finding(**{**values, **overrides})


def candidate(repository="library/docker", label="Docker CLI", version="29.10.3", old_enough=True):
    return {
        "repository": repository,
        "label": label,
        "from_version": "29.10.2",
        "version": version,
        "digest": NEW,
        "old_enough": old_enough,
    }


def record(vector: str | None = DOS, exploitation: str = "none", state: str = "PUBLISHED") -> dict[str, Any]:
    metrics: list[dict[str, Any]] = []
    if exploitation:
        metrics.append({"other": {"content": {"options": [{"Exploitation": exploitation}]}}})
    if vector:
        metrics.append({"cvssV4_0" if ":4" in vector else "cvssV3_1": {"vectorString": vector}})
    return {
        "cveMetadata": {"state": state},
        "containers": {"cna": {"descriptions": [{"value": "Official text."}]}, "adp": [{"metrics": metrics}]},
    }


def with_cna(**fields: Any) -> dict[str, Any]:
    cve_record = record()
    cve_record["containers"]["cna"].update(fields)
    return cve_record


def fetcher(cve_record=None, exploited=(), tags=None):
    listed = [{"cveID": f"CVE-2000-{number:04}"} for number in range(1000)] + [{"cveID": cve} for cve in exploited]

    def fetch(url: str) -> Any:
        if url == fix.KEV_URL:
            return {"vulnerabilities": listed}
        if url.startswith("https://hub.docker.com/"):
            return {"results": (tags or {})["docker" if "library/docker" in url else "trivy"]}
        return cve_record or record()

    return fetch


def plan_for(before, after=None, candidates=(), ignore=IGNORE, fetch=None, end_of_life=()):
    updated = None if after is None else (after, [])
    return fix.make_plan((before, list(end_of_life)), updated, list(candidates), ignore, fetch or fetcher())


# --- Updates come first ------------------------------------------------------


def test_clean_scan_proposes_nothing() -> None:
    assert plan_for([])["outcome"] == "clean"


def test_update_that_clears_everything_needs_no_exception() -> None:
    plan = plan_for([finding()], [], [candidate()])
    assert plan["outcome"] == "update"
    assert [update["version"] for update in plan["updates"]] == ["29.10.3"]
    assert plan["exceptions"] == []


def test_update_that_helps_partly_is_combined_with_exceptions() -> None:
    both = [finding(), finding("CVE-2026-97047")]
    plan = plan_for(both, both[1:], [candidate()])
    assert plan["outcome"] == "exceptions"
    assert len(plan["updates"]) == 1
    assert [item["cve"] for item in plan["exceptions"]] == ["CVE-2026-97047"]


def test_update_that_does_not_help_is_left_out() -> None:
    plan = plan_for([finding()], [finding()], [candidate()])
    assert (plan["outcome"], plan["updates"]) == ("exceptions", [])


def test_each_image_is_judged_by_its_own_binary() -> None:
    before = [finding(), finding(target=fix.TRIVY_PATH, image="trivy-linux-amd64")]
    plan = plan_for(before, before[:1], [candidate(), candidate("aquasec/trivy", "Trivy", "0.78.0")])
    assert [update["label"] for update in plan["updates"]] == ["Trivy"]
    assert plan["exceptions"][0]["paths"] == [fix.COMPOSE_PATH]


def test_helpful_update_younger_than_a_day_waits_instead_of_adding_exceptions() -> None:
    plan = plan_for([finding()], [], [candidate(old_enough=False)])
    assert plan["outcome"] == "wait"
    assert plan["exceptions"] == []


def test_waiting_for_an_update_does_not_hide_what_needs_a_maintainer() -> None:
    urgent = finding("CVE-2026-2222", target="image (alpine)", severity="CRITICAL")
    plan = plan_for([finding(), urgent], [urgent], [candidate(old_enough=False)])
    assert plan["outcome"] == "needs-human"
    assert "only HIGH" in plan["reasons"][0]
    assert [text.split()[0] for text in plan["findings"]] == ["CVE-2026-2222"]
    assert "clears findings, so include it in the fix (published less than a day ago)" in fix.updates_text(plan, False)


def test_update_that_trades_findings_goes_to_a_maintainer() -> None:
    plan = plan_for([finding()], [finding("CVE-2026-1111")], [candidate()])
    assert plan["outcome"] == "needs-human"
    assert "clears some findings but adds others" in fix.updates_text(plan, False)


def test_update_text_never_claims_more_than_was_checked() -> None:
    major = fix.make_plan(([finding()], []), None, [], IGNORE, fetcher(), ["Docker CLI 30.0.0"])
    body = fix.pull_request(major, {"CVE-2026-97044": STATEMENT}, "c" * 40, "https://example.invalid/run", TODAY)["body"]
    assert "Docker CLI 30.0.0 is a newer major version. It was not tried" in body
    assert "newest image of their current major versions" in body
    assert "No update within the current major versions clears these" in body
    assert "effect is unknown" in fix.updates_text(plan_for([finding()], None, [candidate()]), False)
    assert "were not checked" in fix.updates_text(plan_for([], end_of_life=["default-linux-amd64"]), False)


def hub_tag(name: str, digest: str = NEW, age: timedelta = timedelta(days=3)) -> dict[str, str]:
    return {"name": name, "digest": digest, "tag_last_pushed": (NOW - age).isoformat().replace("+00:00", "Z")}


def test_candidates_are_newest_stable_tags_of_the_same_major() -> None:
    tags = {
        "docker": [hub_tag(n) for n in ("30.0.0-cli", "29.9.9-cli", "29.11.0-rc.1-cli", "29.10.10-cli", "29.10.3-cli", "29-cli")],
        "trivy": [hub_tag("canary"), hub_tag("0.77.0", OLD)],
    }
    found, newer_majors = fix.find_candidates(DOCKERFILE, fetcher(tags=tags), NOW)
    assert [(item["version"], item["old_enough"]) for item in found] == [("29.10.10", True)]
    assert newer_majors == ["Docker CLI 30.0.0"]


def test_rebuilt_digest_is_a_candidate_and_its_age_is_checked() -> None:
    tags = {"docker": [hub_tag("29.10.2-cli", age=timedelta(hours=2))], "trivy": [hub_tag("0.77.0", OLD)]}
    found, newer_majors = fix.find_candidates(DOCKERFILE, fetcher(tags=tags), NOW)
    assert [(item["digest"], item["old_enough"]) for item in found] == [(NEW, False)]
    assert newer_majors == []


def test_missing_update_data_stops_instead_of_claiming_no_update_exists() -> None:
    with pytest.raises(fix.ScanFixError, match="could not be checked"):
        fix.find_candidates(DOCKERFILE, fetcher(tags={"docker": [], "trivy": []}), NOW)


def test_repository_dockerfile_matches_both_image_patterns() -> None:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert [len(image.pattern().findall(text)) for image in fix.BASE_IMAGES] == [1, 1]


# --- Exceptions are limited --------------------------------------------------


@pytest.mark.parametrize(
    ("findings", "kwargs", "reason"),
    [
        ([finding(severity="CRITICAL")], {}, "only HIGH"),
        ([finding(target="/scan/image.tar (alpine 3.24.4)")], {}, "not only in the bundled"),
        ([finding(), finding(target="usr/local/bin/docker")], {}, "not only in the bundled"),
        ([finding("GHSA-aaaa-bbbb-cccc")], {}, "no CVE number"),
        ([finding("CVE-2026-78661")], {}, "already has an entry"),
        ([finding()], {"fetch": fetcher(exploited=["CVE-2026-97044"])}, "known to be exploited"),
        ([finding()], {"fetch": fetcher(record(exploitation="active"))}, "exploitation reported"),
        ([finding()], {"fetch": fetcher(record(exploitation="poc"))}, "exploitation reported"),
        ([finding()], {"fetch": fetcher(record(DOS + "/E:P"))}, "exploitation reported"),
        ([finding()], {"fetch": fetcher(with_cna(exploits=[{"value": "Exploited in the wild."}]))}, "exploitation reported"),
        ([finding()], {"fetch": fetcher(with_cna(references=[{"url": "x", "tags": ["exploit"]}]))}, "exploitation reported"),
        ([finding()], {"fetch": fetcher(record(exploitation=""))}, "no exploitation status"),
        ([finding()], {"fetch": fetcher(record(WRITE))}, "change data or run code"),
        ([finding()], {"fetch": fetcher(record(None))}, "no CVSS impact data"),
        ([finding()], {"fetch": fetcher(record(state="REJECTED"))}, "not a published"),
        ([finding()], {"end_of_life": ["default-linux-amd64"]}, "no longer supported"),
        ([finding(f"CVE-2026-{n}") for n in range(10000, 10011)], {}, "at most 10"),
    ],
)
def test_anything_outside_the_limits_goes_to_a_maintainer(findings, kwargs, reason) -> None:
    plan = plan_for(findings, **kwargs)
    assert plan["outcome"] == "needs-human"
    assert any(reason in text for text in plan["reasons"]), plan["reasons"]


def test_one_unsafe_cve_blocks_the_whole_proposal() -> None:
    assert plan_for([finding(), finding("CVE-2026-1", severity="CRITICAL")])["outcome"] == "needs-human"


def test_short_exploited_list_stops_the_run() -> None:
    with pytest.raises(fix.ScanFixError, match="incomplete"):
        plan_for([finding()], fetch=lambda url: {"vulnerabilities": []})


def test_key_depends_on_the_fix_only() -> None:
    first = plan_for([finding()])
    assert first["key"] == plan_for([finding(description="Other text.")])["key"]
    assert first["key"] != plan_for([finding("CVE-2026-97047")])["key"]


# --- Claude's answers are checked --------------------------------------------


def answer(**overrides):
    values = {"cve": "CVE-2026-97044", "impact": "denial_of_service", "safe_to_ship": True, "statement": STATEMENT}
    return {"structured_output": {"answers": [{**values, **overrides}]}}


def test_matching_answer_is_accepted() -> None:
    assert fix.check_answers(plan_for([finding()]), answer()) == ({"CVE-2026-97044": STATEMENT}, [])


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"safe_to_ship": False}, "does not consider"),
        ({"safe_to_ship": "true"}, "does not consider"),
        ({"impact": "information_disclosure"}, "disagree"),
        ({"cve": "CVE-2026-1234"}, "exactly once"),
        ({"statement": "Too short."}, "plain text"),
        ({"statement": STATEMENT + " See https://example.com/x"}, "plain text"),
        ({"statement": STATEMENT + " Thanks @someone"}, "plain text"),
        ({"statement": STATEMENT + " [click](x) <b>"}, "plain text"),
        ({"statement": STATEMENT * 10}, "plain text"),
    ],
)
def test_doubtful_answers_go_to_a_maintainer(changes, reason) -> None:
    statements, reasons = fix.check_answers(plan_for([finding()]), answer(**changes))
    assert statements == {}
    assert reason in reasons[0]


@pytest.mark.parametrize("output", [None, [], {}, {"is_error": True, "result": "login expired"}])
def test_missing_answer_is_an_error(output) -> None:
    with pytest.raises(fix.ScanFixError, match="did not return"):
        fix.check_answers(plan_for([finding()]), output)


def test_claude_errors_are_shown_and_never_accepted() -> None:
    failed = {"is_error": True, "result": "API Error: 401\n::error::Invalid bearer token"}
    with pytest.raises(fix.ScanFixError, match="assessment: API Error: 401 ::error::Invalid bearer token. Fix the cause"):
        fix.check_answers(plan_for([finding()]), failed)
    with pytest.raises(fix.ScanFixError, match="error_max_budget_usd"):
        fix.check_answers(plan_for([finding()]), {**answer(), "is_error": True, "subtype": "error_max_budget_usd"})


def test_leak_must_be_called_a_leak() -> None:
    plan = plan_for([finding()], fetch=fetcher(record(LEAK)))
    assert "disagree" in fix.check_answers(plan, answer())[1][0]
    assert fix.check_answers(plan, answer(impact="information_disclosure"))[1] == []


def test_prompt_carries_findings_but_not_the_expected_impact() -> None:
    prompt = fix.build_prompt(plan_for([finding()]))
    assert "Official text." in prompt
    assert "denial_of_service" not in prompt
    assert DOS not in prompt


# --- File changes ------------------------------------------------------------


def changes(plan, statements=None, ignore=IGNORE):
    old = {"Dockerfile": DOCKERFILE, ".trivyignore.yaml": ignore}
    new = {
        "Dockerfile": fix.apply_updates(DOCKERFILE, plan["updates"]),
        ".trivyignore.yaml": fix.add_exceptions(ignore, plan, statements or {}, TODAY),
    }
    return old, new


@pytest.mark.parametrize("ignore", [IGNORE, "# Policy comment\nvulnerabilities: []\n"])
def test_exceptions_follow_the_repository_policy(ignore) -> None:
    plan = plan_for([finding(), finding(target=fix.TRIVY_PATH, package="golang.org/x/net", fixed="0.64.0")], ignore=ignore)
    old, new = changes(plan, {"CVE-2026-97044": STATEMENT}, ignore)
    fix.check_changes(old, new, TODAY)
    data = YAML(typ="safe").load(new[".trivyignore.yaml"])
    assert check_trivyignore.validate(data, TODAY) == ([], [])
    entry = data["vulnerabilities"][-1]
    assert entry["paths"] == [fix.COMPOSE_PATH, fix.TRIVY_PATH]
    assert entry["expired_at"] == TODAY + timedelta(days=30)
    assert entry["statement"].startswith("Denial of service only. An attacker")
    assert "Fixed in golang.org/x/net 0.64.0 and stdlib 1.27.5; remove once" in entry["statement"]


def test_update_changes_only_its_pin() -> None:
    old, new = changes(plan_for([finding()], [], [candidate()]))
    fix.check_changes(old, new, TODAY)
    assert new[".trivyignore.yaml"] == IGNORE
    assert new["Dockerfile"] == DOCKERFILE.replace(f"29.10.2-cli@{OLD}", f"29.10.3-cli@{NEW}")


@pytest.mark.parametrize(
    ("name", "edit"),
    [
        ("Dockerfile", lambda text: text + "RUN curl example.com\n"),
        ("Dockerfile", lambda text: text.replace("0.77.0", "0.76.0")),
        ("Dockerfile", lambda text: text.replace(f"@{OLD} AS trivy", " AS trivy")),
        (".trivyignore.yaml", lambda text: text.replace("statement: old", "statement: new")),
        (".trivyignore.yaml", lambda text: text.replace(fix.COMPOSE_PATH, "usr/bin/other")),
        (".trivyignore.yaml", lambda text: text.replace("2027-01-15", "2027-01-16")),
        (".trivyignore.yaml", lambda text: text + "  - id: CVE-2026-5\n    statement: no paths\n    expired_at: 2027-01-01\n"),
        (".trivyignore.yaml", lambda text: text + "other: true\n"),
    ],
)
def test_publisher_refuses_any_other_change(name, edit) -> None:
    old, new = changes(plan_for([finding()]), {"CVE-2026-97044": STATEMENT})
    fix.check_changes(old, new, TODAY)
    with pytest.raises(fix.ScanFixError):
        fix.check_changes(old, {**new, name: edit(new[name])}, TODAY)


def test_leaks_are_flagged_before_anything_else() -> None:
    plan = plan_for([finding()], fetch=fetcher(record(LEAK)))
    pull = fix.pull_request(plan, {"CVE-2026-97044": STATEMENT}, "c" * 40, "https://example.invalid/run", TODAY)
    assert pull["body"].index("Needs your decision") < pull["body"].index("Updates checked first")
    assert pull["title"] == "fix(security): unblock image scans for CVE-2026-97044"
    safe = fix.pull_request(plan_for([finding()]), {"CVE-2026-97044": STATEMENT}, "c" * 40, "https://example.invalid/run", TODAY)
    assert "Needs your decision" not in safe["body"]


# --- Reports and the command line ---------------------------------------------


def write_reports(directory: Path, findings=()) -> None:
    directory.mkdir()
    for name in fix.REPORT_NAMES:
        results = [
            {
                "Target": item.target,
                "Vulnerabilities": [
                    {
                        "VulnerabilityID": item.cve,
                        "PkgName": item.package,
                        "InstalledVersion": item.installed,
                        "FixedVersion": item.fixed,
                        "Severity": item.severity,
                    }
                ],
            }
            for item in findings
            if item.image == name
        ]
        (directory / f"{name}.json").write_text(json.dumps({"SchemaVersion": 2, "Results": results}), encoding="utf-8")


def test_incomplete_scan_is_never_treated_as_clean(tmp_path) -> None:
    write_reports(tmp_path / "scan")
    assert fix.load_reports(tmp_path / "scan") == ([], [])
    (tmp_path / "scan" / "trivy-linux-arm64.json").unlink()
    with pytest.raises(fix.ScanFixError, match="no complete scan report"):
        fix.load_reports(tmp_path / "scan")


def test_commands_go_from_failed_scan_to_proposal(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    tags = {"docker": [hub_tag("29.10.3-cli")], "trivy": [hub_tag("0.77.0", OLD)]}
    monkeypatch.setattr(fix, "fetch_json", fetcher(tags=tags))
    Path("Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    Path(".trivyignore.yaml").write_text(IGNORE, encoding="utf-8")
    write_reports(tmp_path / "baseline", [finding()])
    write_reports(tmp_path / "updated", [finding()])

    assert fix.main(["updates", "--baseline", "baseline", "--out", "candidates.json"]) == 0
    assert "29.10.3-cli" in Path("Dockerfile").read_text(encoding="utf-8")
    Path("Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    plan = ["plan", "--baseline", "baseline", "--updated", "updated", "--candidates", "candidates.json", "--out", "plan.json"]
    assert fix.main(plan) == 0
    assert fix.main(["prompt", "--plan", "plan.json", "--schema", "schema.json", "--out", "prompt.txt"]) == 0
    Path("claude.json").write_text(json.dumps(answer()), encoding="utf-8")
    assert fix.main(["check-answers", "--plan", "plan.json", "--claude-output", "claude.json", "--out", "answers.json"]) == 0
    apply = ["apply", "--plan", "plan.json", "--commit", "c" * 40, "--run-url", "https://example.invalid/run", "--out", "proposal.json"]
    assert fix.main(apply) == 1  # exceptions are never applied without checked answers
    assert Path(".trivyignore.yaml").read_text(encoding="utf-8") == IGNORE
    assert fix.main([*apply, "--answers", "answers.json"]) == 0
    proposal = json.loads(Path("proposal.json").read_text(encoding="utf-8"))
    assert proposal["files"]["Dockerfile"] == DOCKERFILE
    assert "CVE-2026-97044" in proposal["files"][".trivyignore.yaml"]
    assert "does not clear any finding" in proposal["body"]

    # Newer images that cannot be scanned are a maintainer's call, not "no update".
    (tmp_path / "updated" / "default-linux-amd64.json").unlink()
    assert fix.main(plan) == 0
    result = json.loads(Path("plan.json").read_text(encoding="utf-8"))
    assert result["outcome"] == "needs-human"
    assert result["checked"][0]["result"] == "not-scanned"


def test_unproven_exploit_rating_is_not_exploitation() -> None:
    assert plan_for([finding()], fetch=fetcher(record(DOS + "/E:U")))["outcome"] == "exceptions"


# --- Workflow permissions ------------------------------------------------------


def workflow() -> tuple[dict[str, Any], str]:
    text = (ROOT / ".github/workflows/image-scan-fix.yml").read_text(encoding="utf-8")
    return YAML(typ="safe").load(text), text


def test_workflow_cannot_merge_and_only_publish_can_write() -> None:
    data, text = workflow()
    jobs = data["jobs"]
    assert data["permissions"] == {}
    assert jobs["assess"]["permissions"] == {"contents": "read", "pull-requests": "read"}
    for name in ("justify", "verify", "publish"):
        assert jobs[name]["permissions"] == {"contents": "read"}
    assert jobs["report"]["permissions"] == {"contents": "read", "issues": "write"}
    users = {name for name, job in jobs.items() if "create-github-app-token" in json.dumps(job)}
    assert users == {"publish"}
    assert "IMAGE_SCAN_FIX_MODE == 'open'" in jobs["publish"]["if"]
    code = text + "".join((ROOT / "scripts" / f"{name}.py").read_text(encoding="utf-8") for name in ("image_scan_fix", "image_scan_fix_github"))
    for forbidden in ("/merge", "pr merge", "enablePullRequestAutoMerge", "pr review", "/reviews", "automerge", "RELEASE_PLEASE_TOKEN"):
        assert forbidden not in code


def test_claude_job_has_no_tools_and_no_github_token() -> None:
    data, _ = workflow()
    job = data["jobs"]["justify"]
    script = next(step["run"] for step in job["steps"] if step["name"] == "Ask Claude for an assessment")
    for flag in ('--tools ""', "--restricted", "--safe-mode", "--strict-mcp-config", "--json-schema", "--max-budget-usd"):
        assert flag in script
    assert "github.token" not in json.dumps(job)
    secrets = {name: set(re.findall(r"secrets\.(\w+)", json.dumps(job))) for name, job in data["jobs"].items()}
    assert secrets.pop("justify") == {"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"}
    assert secrets.pop("publish") == {"IMAGE_SCAN_FIX_APP_PRIVATE_KEY"}
    assert not any(secrets.values())


def test_every_job_runs_only_code_from_main() -> None:
    for name, job in workflow()[0]["jobs"].items():
        refs = [step["with"]["ref"] for step in job["steps"] if "actions/checkout@" in step.get("uses", "")]
        assert refs == ["${{ github.sha }}"], name
        assert "workflow_run.head_repository.full_name == github.repository" in job["if"], name


def test_claude_install_runs_only_its_own_script() -> None:
    steps = {step["name"]: step for step in workflow()[0]["jobs"]["justify"]["steps"]}
    script = steps["Install Claude Code"]["run"]
    assert "npm install --global --ignore-scripts " in script
    assert "@anthropic-ai/claude-code/install.cjs" in script


def test_claude_failure_still_reaches_the_step_that_explains_it() -> None:
    data, _ = workflow()
    steps = {step["name"]: step for step in data["jobs"]["justify"]["steps"]}
    assert "claude.json\" ||\n" in steps["Ask Claude for an assessment"]["run"]
    assert steps["Check the assessment against the CVE records"]["if"] == "${{ steps.ask.outputs.asked == 'true' }}"


def test_runs_with_nothing_to_do_cannot_replace_a_waiting_run() -> None:
    group = workflow()[0]["concurrency"]["group"]
    assert group.startswith("${{ github.workflow }}${{")
    assert "github.event.workflow_run.conclusion != 'failure'" in group
    assert "format('-ignored-{0}', github.run_id) || ''" in group


def test_jobs_that_fail_or_run_out_of_time_are_reported() -> None:
    data, _ = workflow()
    job = data["jobs"]["report"]
    assert set(job["needs"]) == set(data["jobs"]) - {"report"}
    flag = next(step["env"]["FAILED"] for step in job["steps"] if "FAILED" in step.get("env", {}))
    for result in ("failure", "cancelled"):
        assert f"contains(needs.*.result, '{result}')" in job["if"]
        assert f"contains(needs.*.result, '{result}')" in flag


def test_workflow_only_reacts_to_failed_runs_of_main() -> None:
    data, _ = workflow()
    assert data["on"]["workflow_run"]["branches"] == ["main"]
    names = {
        YAML(typ="safe").load((ROOT / ".github/workflows" / file).read_text(encoding="utf-8"))["name"]
        for file in ("image-scan.yml", "edge.yml")
    }
    assert set(data["on"]["workflow_run"]["workflows"]) == names
    condition = data["jobs"]["assess"]["if"]
    for part in ("conclusion == 'failure'", "head_branch == 'main'", "head_repository.full_name == github.repository", "!= 'off'"):
        assert part in condition
