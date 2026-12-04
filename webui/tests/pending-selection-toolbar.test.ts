import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import PendingSelectionToolbar from "../src/components/pending/PendingSelectionToolbar.vue";
import { naiveStubs } from "./helpers/mount";

type ToolbarProps = InstanceType<typeof PendingSelectionToolbar>["$props"];

function mountToolbar(overrides: Partial<ToolbarProps> = {}) {
  return mount(PendingSelectionToolbar, {
    props: {
      batchSummaryLabel: "",
      globalRescanDisabledMessage: "",
      groupingReady: true,
      hasSelectedTagUpdates: false,
      loading: false,
      pendingLoaded: true,
      selectableCount: 3,
      selectAllLabel: "Select all stack updates",
      selectedCount: 0,
      selectedHiddenCount: 0,
      selectedMetadataWarning: "",
      selectedRescanDisabled: false,
      selectedRescanDisabledMessage: "",
      selectedRescanVisible: false,
      snoozedCount: 0,
      stackCount: 1,
      stoppedCount: 0,
      searchActive: false,
      unmatchedReviewCountLabel: "",
      updateSelectedDisabled: false,
      updateSelectedButtonLabel: "Review selected (0)",
      ...overrides,
    },
    global: { stubs: naiveStubs },
  });
}

describe("PendingSelectionToolbar queue counts", () => {
  it("hides zero stopped and snoozed counts", () => {
    const wrapper = mountToolbar();

    expect(wrapper.find(".queue-counts").text()).toBe("1 stack · 3 selectable");
  });

  it("lists every non-zero count in order", () => {
    const wrapper = mountToolbar({
      stackCount: 3,
      stoppedCount: 1,
      snoozedCount: 2,
      unmatchedReviewCountLabel: "3 items need review",
    });

    expect(wrapper.find(".queue-counts").text()).toBe(
      "3 stacks · 3 selectable · 1 stopped/unverified · 2 snoozed · 3 items need review",
    );
  });

  it("keeps the selectable count when it is zero", () => {
    const wrapper = mountToolbar({ selectableCount: 0 });

    expect(wrapper.find(".queue-counts").text()).toBe("1 stack · 0 selectable");
  });

  it("marks counts that reflect an active search", () => {
    const wrapper = mountToolbar({ searchActive: true });

    expect(wrapper.find(".queue-counts").text()).toBe("Matching search: 1 stack · 3 selectable");
  });

  it("shows the source-order fallback when Compose grouping is unavailable", () => {
    const wrapper = mountToolbar({ groupingReady: false, stoppedCount: 2, snoozedCount: 1 });

    const counts = wrapper.findAll(".queue-counts");
    expect(counts).toHaveLength(1);
    expect(counts[0].text()).toBe("Compose grouping unavailable · entries in source order");
  });
});
