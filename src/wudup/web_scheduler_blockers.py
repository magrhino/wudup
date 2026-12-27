"""Which stacks stop a scheduled auto-update plan, and why.

One plan covers every stack due at the same time, but one unusable stack makes
the whole plan unusable. This finds the stacks to leave out, always whole, so
services that depend on each other or share a network stay together. It only
picks what to refuse: the scheduler builds and checks a new plan for the rest.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from .plans import DryRunPlan, DryRunPlanIssue, PendingGroupingResult
from .web_models import AutoUpdateSelection, WebSettings
from .web_redaction import sanitize_support_bundle_text
from .web_scheduler_scope import AutoUpdateScope, outside_scope_reason

REVIEW_HINT = "Open Pending updates to review it."
AUTO_UPDATE_HOLD_PLAN_BLOCKED = (
    "The update plan could not be applied automatically; open Pending updates "
    "to review it."
)


def refused_schedule_keys(
    settings: WebSettings,
    plan: DryRunPlan,
    selection: AutoUpdateSelection,
    grouping: PendingGroupingResult,
    scope: AutoUpdateScope,
) -> dict[str, str]:
    """Return the schedule keys to refuse for a blocked plan, with reasons.

    Never empty: when the cause cannot be tied to a selected stack, every slot
    in the plan is refused.
    """
    stack_by_key = {
        key: key.split("|", 1)[0].rpartition("/")[0]
        for key in selection.schedule_keys
    }
    selected_stacks = set(stack_by_key.values())
    outside = _outside_reasons(plan, selection, scope)
    if not outside.keys() <= selected_stacks:
        # The plan reaches a stack that was never selected, so trust none of it.
        reason = outside_scope_reason(
            scope.outside_selection(plan, selection.service_keys)
        )
        return dict.fromkeys(stack_by_key, reason)

    problems, unplaced = _problems_by_stack(plan, selection, grouping)
    reasons = {
        stack: sanitize_support_bundle_text(settings, _joined(stack_problems))
        for stack, stack_problems in problems.items()
        if stack in selected_stacks
    }
    reasons.update(outside)
    if reasons:
        return {
            key: reasons[stack]
            for key, stack in stack_by_key.items()
            if stack in reasons
        }
    reason = (
        sanitize_support_bundle_text(settings, _joined(unplaced))
        if unplaced
        else AUTO_UPDATE_HOLD_PLAN_BLOCKED
    )
    return dict.fromkeys(stack_by_key, reason)


def _outside_reasons(
    plan: DryRunPlan,
    selection: AutoUpdateSelection,
    scope: AutoUpdateScope,
) -> dict[str, str]:
    outside: dict[str, set[str]] = {}
    for stack in plan.stacks:
        services = scope.outside_selection(
            replace(plan, stacks=(stack,)), selection.service_keys
        )
        if services:
            outside.setdefault(stack.name, set()).update(services)
    return {
        stack: outside_scope_reason(services) for stack, services in outside.items()
    }


def _problems_by_stack(
    plan: DryRunPlan,
    selection: AutoUpdateSelection,
    grouping: PendingGroupingResult,
) -> tuple[dict[str, list[str]], list[str]]:
    """Return what blocks each selected stack, and what fits no stack."""
    stacks_by_line = _stacks_by_line(selection, grouping)
    selected_stacks = {name for names in stacks_by_line.values() for name in names}
    skipped_lines = {item.line_no for item in plan.skipped}
    problems: dict[str, list[str]] = {}
    unplaced: list[str] = []
    for issue in plan.issues:
        if issue.severity != "error" and issue.line_no not in skipped_lines:
            continue
        line_stacks = (
            () if issue.line_no is None else stacks_by_line.get(issue.line_no, ())
        )
        if issue.stack in (line_stacks or selected_stacks):
            stacks: Sequence[str] = (issue.stack,)
        else:
            stacks = line_stacks
        for stack in stacks:
            problems.setdefault(stack, []).append(_issue_text(issue, stack))
        if not stacks:
            unplaced.append(_issue_text(issue, issue.stack))
    images = {target.line_no: target.image for target in plan.targets}
    for line_no in plan.selected_line_numbers:
        if plan.metadata_status_for_line(line_no) == "fresh":
            continue
        for stack in stacks_by_line.get(line_no, ()):
            problems.setdefault(stack, []).append(
                f"Stack {stack} could not be updated: WUD's last check of "
                f"{images.get(line_no) or 'its image'} failed, so the update "
                "details may be out of date. Check WUD, then run a new WUD scan."
            )
    return problems, unplaced


def _stacks_by_line(
    selection: AutoUpdateSelection,
    grouping: PendingGroupingResult,
) -> Mapping[int, tuple[str, ...]]:
    # One pending line can match several stacks; only selected ones count.
    selected = {(item.line_no, item.selection_id) for item in selection.update_selections}
    stacks: dict[int, tuple[str, ...]] = {}
    for group in grouping.groups:
        for item in group.items:
            if (item.line_no, item.selection_id) in selected:
                stacks[item.line_no] = (*stacks.get(item.line_no, ()), group.name)
    return stacks


def _issue_text(issue: DryRunPlanIssue, stack: str) -> str:
    result = f"Stack {stack} could not be updated"
    if not stack:
        result = "The scheduled update could not run"
    elif issue.stack == stack and issue.service:
        noun = "Services" if "," in issue.service else "Service"
        result = f"{noun} {issue.service} in stack {stack} could not be updated"
    message = issue.message.strip().rstrip(".")
    return f"{result}: {message}. {issue.hint or REVIEW_HINT}"


def _joined(problems: Sequence[str]) -> str:
    unique = list(dict.fromkeys(problems))
    more = len(unique) - 1
    if not more:
        return unique[0]
    noun = "problem" if more == 1 else "problems"
    return f"{unique[0]} {more} more {noun} also blocked it."
