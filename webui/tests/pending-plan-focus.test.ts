import { createPinia, setActivePinia } from "pinia";
import { flushPromises } from "@vue/test-utils";
import { computed, effectScope, ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { PlanSelectionRequest } from "../src/api/types";
import { useReturnFocus } from "../src/composables/useReturnFocus";
import { useUpdatesStore } from "../src/stores/updates";
import type { PendingUpdateIntent } from "../src/views/pending/usePendingPlanReviewState";
import { usePendingPlanActions } from "../src/views/pending/usePendingPlanActions";
import {
  pendingGroupedItem,
  pendingGrouping,
  pendingResponse,
  planResponse,
} from "./helpers/fixtures";

function button(id: string): HTMLButtonElement {
  return document.getElementById(id) as HTMLButtonElement;
}

// Browsers drop focus from a control that becomes disabled; jsdom does not.
function dropFocus(): void {
  (document.activeElement as HTMLElement | null)?.blur();
}

function setup() {
  const updates = useUpdatesStore();
  const [stack] = planResponse().stacks;
  const items = [pendingGroupedItem({ services: [stack.lines[0].service] })];
  updates.pending = { ...pendingResponse(items), grouping: pendingGrouping(items) };
  const groups = computed(() => [
    {
      ...pendingGrouping(items).groups[0],
      name: stack.name,
      directory: stack.directory,
      compose_file: stack.compose_file,
      items,
    },
  ]);
  const updateIntent = ref<PendingUpdateIntent | null>(null);
  const actions = usePendingPlanActions({
    allStackGroups: groups,
    applyDisabled: computed(() => false),
    applyJobSnapshot: ref(null),
    applyPlanPayload: vi.fn(),
    clearUpdateIntent: () => {
      updateIntent.value = null;
    },
    createApplyJobSnapshot: vi.fn(),
    focusApplyJobPanel: vi.fn(),
    lineNumbersHaveTagUpdates: () => false,
    markApplyRefused: vi.fn(),
    selectedSelections: ref<PlanSelectionRequest[]>([]),
    selectedUpdateContext: computed(() => ""),
    setUpdateIntent: (intent) => {
      updateIntent.value = intent;
    },
    stackGroups: groups,
    subscribeApplyJob: vi.fn(),
    tagOverrideErrorForLines: () => "",
    tagOverridesForLines: () => [],
    updateIntent,
  });
  const createPlan = vi.spyOn(updates, "createPlan").mockImplementation(async () => {
    dropFocus();
    updates.plan = planResponse();
  });
  const loadPending = vi.spyOn(updates, "loadPending").mockResolvedValue();

  async function review(): Promise<void> {
    button("review").focus();
    await actions.startStackUpdate(groups.value[0]);
    await flushPromises();
  }

  async function rebuild(): Promise<void> {
    button("rebuild").focus();
    await actions.rebuildRefusedPlan();
    await flushPromises();
  }

  return { actions, createPlan, items, loadPending, rebuild, review, updates };
}

describe("focus around a plan review", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    document.body.innerHTML = `
      <main><h1 tabindex="-1">Pending updates</h1><button id="review"></button></main>
      <div id="dialog"><button id="rebuild"></button></div>`;
  });

  afterEach(() => {
    document.body.replaceChildren();
  });

  it("returns to the review button after a rebuilt plan is closed", async () => {
    const { actions, createPlan, rebuild, review } = setup();
    await review();
    await rebuild();
    expect(createPlan).toHaveBeenCalledTimes(2);
    expect(actions.showPreflightModal.value).toBe(true);

    document.getElementById("dialog")?.remove();
    actions.closePreflightModal();
    await flushPromises();

    expect(document.activeElement).toBe(button("review"));
  });

  it("returns to the review button when the plan request fails", async () => {
    const { actions, createPlan, review } = setup();
    createPlan.mockImplementation(async () => {
      dropFocus();
      throw new Error("plan failed");
    });

    await review();

    expect(actions.showPreflightModal.value).toBe(false);
    expect(document.activeElement).toBe(button("review"));
  });

  it("returns to the review button when no plan comes back", async () => {
    const { createPlan, review } = setup();
    createPlan.mockImplementation(async () => dropFocus());

    await review();

    expect(document.activeElement).toBe(button("review"));
  });

  it("returns to the review button when a rebuild cannot load updates", async () => {
    const { actions, loadPending, rebuild, review } = setup();
    await review();
    loadPending.mockImplementation(async () => {
      dropFocus();
      throw new Error("WUD unavailable");
    });

    await rebuild();

    expect(actions.showPreflightModal.value).toBe(false);
    expect(document.activeElement).toBe(button("review"));
  });

  it("closes the review and returns focus when the rebuilt plan fails", async () => {
    const { actions, createPlan, rebuild, review, updates } = setup();
    await review();
    createPlan.mockImplementation(async () => {
      dropFocus();
      updates.plan = null;
      throw new Error("plan failed");
    });

    await rebuild();

    expect(actions.showPreflightModal.value).toBe(false);
    expect(document.activeElement).toBe(button("review"));
  });

  it("moves to the page heading when the rebuild removes the review button", async () => {
    const { actions, items, loadPending, rebuild, review } = setup();
    await review();
    loadPending.mockImplementation(async () => {
      dropFocus();
      items.splice(0);
      button("review").remove();
    });

    await rebuild();

    expect(actions.showPreflightModal.value).toBe(false);
    expect(document.activeElement).toBe(document.querySelector("h1"));
  });

  it("moves to the page heading when the review button stays disabled", async () => {
    const { actions, review } = setup();
    await review();
    button("review").disabled = true;

    actions.closePreflightModal();
    await flushPromises();

    expect(document.activeElement).toBe(document.querySelector("h1"));
  });

  it("leaves focus alone when the plan fails after the operator left the page", async () => {
    const scope = effectScope();
    const { createPlan, review } = scope.run(setup)!;
    createPlan.mockImplementation(async () => {
      scope.stop();
      button("review").remove();
      button("rebuild").focus();
      throw new Error("plan failed");
    });

    await review();

    expect(document.activeElement).toBe(button("rebuild"));
  });

  it("leaves focus alone when the page closes while focus is returning", async () => {
    const scope = effectScope();
    const { rememberFocus, returnFocus } = scope.run(useReturnFocus)!;
    button("review").focus();
    rememberFocus();
    button("rebuild").focus();

    const returning = returnFocus();
    scope.stop();
    await returning;

    expect(document.activeElement).toBe(button("rebuild"));
  });

  it("leaves focus alone when nothing was remembered", async () => {
    const { returnFocus } = useReturnFocus();
    button("rebuild").focus();

    await returnFocus();

    expect(document.activeElement).toBe(button("rebuild"));
  });
});
