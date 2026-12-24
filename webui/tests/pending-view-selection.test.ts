import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiTimeoutError, type SnoozeKind } from "../src/api/client";
import PendingSnoozeDialog from "../src/components/pending/PendingSnoozeDialog.vue";
import {
  applyJobResponse,
  pendingGroupedItem,
  pendingGrouping,
  pendingItem,
  pendingResponse,
  pendingRescanResponse,
  pendingSnoozedCandidate,
  pendingSourceInfo,
  planResponse,
  securityScanInfo,
  snooze,
  statusResponse,
  wudApiStatus,
  wudContainerMetadata,
} from "./helpers/fixtures";
import { naiveStubs } from "./helpers/mount";
import {
  mockPendingLifecycle,
  mountPendingView,
  pendingWithUnmatched,
  setupStores,
  stalePendingPossibleReasons,
  stalePendingPreflightFindings,
  stalePendingRecommendedActions,
  unmatchedPendingItem,
} from "./helpers/viewSecurity";

async function selectAllAndPreview(
  wrapper: ReturnType<typeof mountPendingView>,
): Promise<void> {
  await wrapper
    .findAll("button")
    .find((button) => button.text().includes("Select all stack updates"))
    ?.trigger("click");
  await wrapper
    .findAll("button")
    .find((button) => button.text().includes("Review selected ("))
    ?.trigger("click");
}

function unmatchedCleanupPlan(item: ReturnType<typeof unmatchedPendingItem>) {
  return planResponse({
    can_apply: false,
    status: "blocked",
    summary: {
      target_count: 1,
      matched_target_count: 0,
      stack_count: 0,
      service_count: 0,
      skipped_count: 1,
      issue_count: 1,
    },
    stacks: [],
    issues: [
      {
        severity: "error",
        code: "unmatched",
        message: "No Compose service matched repo/old:latest.",
        line_no: 1,
        stack: "",
        service: "",
        hint: item.diagnostic?.hint ?? "",
        details: {},
      },
    ],
    skipped: [
      {
        line_no: 1,
        raw: "repo/old:latest",
        image: "repo/old:latest",
        desired_tag: "",
        reason: "unmatched",
      },
    ],
    cleanup: {
      items: [
        {
          line_no: 1,
          raw: "repo/old:latest",
          image: "repo/old:latest",
          desired_tag: "",
          digest: "",
          reason: "unmatched",
          diagnostic: item.diagnostic,
        },
      ],
    },
  });
}

function mountPendingWithSnooze(kind: SnoozeKind) {
  const snoozedItem = pendingGroupedItem({
    line_no: 1,
    image: "repo/app:1.0",
    repo: "repo/app",
    services: ["app"],
  });
  const stackItem = pendingGroupedItem({
    line_no: 2,
    image: "repo/db:1.0",
    repo: "repo/db",
    services: ["db"],
  });
  const { pinia, settings, updates } = setupStores(true);
  settings.snoozes = [
    snooze({
      service_key: "media/app",
      wait_for_service_key: kind === "dependency" ? "media/db" : "",
      snoozed_until: kind === "dependency" ? null : "2026-06-20T18:36:13+00:00",
      kind,
    }),
  ];
  updates.pending = {
    ...pendingResponse([snoozedItem, stackItem]),
    grouping: pendingGrouping([snoozedItem, stackItem]),
  };
  mockPendingLifecycle(settings, updates);
  const createPlan = vi.spyOn(updates, "createPlan").mockResolvedValue();
  return { createPlan, wrapper: mountPendingView(pinia) };
}

describe("pending view selection actions", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("keeps review visible at zero selection and updates its scope without applying", async () => {
    const { pinia, settings, updates } = setupStores(false);
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    const createPlan = vi.spyOn(updates, "createPlan").mockResolvedValue();
    const applyPlan = vi.spyOn(updates, "applyPlan");
    const wrapper = mountPendingView(pinia);
    const review = () => wrapper.findAll("button").find((button) => button.text().startsWith("Review selected ("))!;

    expect(review().text()).toBe("Review selected (0)");
    expect(review().attributes("disabled")).toBeDefined();
    expect(wrapper.find(".batch-action-bar").text()).toContain("Select updates to review");
    await review().trigger("click");
    expect(createPlan).not.toHaveBeenCalled();

    await wrapper.find('input[aria-label="Select stack media"]').setValue(true);
    expect(review().text()).toBe("Review selected (1)");
    expect(wrapper.find(".batch-action-bar").classes()).toContain("has-selection");
    expect(review().attributes("disabled")).toBeUndefined();
    await review().trigger("click");
    expect(createPlan).toHaveBeenCalledTimes(1);
    expect(applyPlan).not.toHaveBeenCalled();

    await wrapper.findAll("button").find((button) => button.text().includes("Clear selection"))!.trigger("click");
    expect(review().text()).toBe("Review selected (0)");
    expect(review().attributes("disabled")).toBeDefined();
    expect(wrapper.find(".queue-counts").text()).toContain("selectable");
    expect(wrapper.find(".queue-counts").text()).not.toContain("Matching search");
  });

  it("keeps updates with stopped effective services out of bulk selection", async () => {
    const running = pendingGroupedItem({
      line_no: 1,
      image: "repo/api:1.0",
      repo: "repo/api",
      services: ["api"],
      running_services: ["api"],
    });
    const stopped = pendingGroupedItem({
      line_no: 2,
      image: "repo/worker:1.0",
      repo: "repo/worker",
      services: ["worker"],
      runtime_state: "mixed",
      running_services: ["worker"],
      stopped_services: ["sidecar"],
    });
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = {
      ...pendingResponse([running, stopped]),
      grouping: pendingGrouping([running, stopped]),
    };
    mockPendingLifecycle(settings, updates);
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    expect(wrapper.text()).toContain("Stopped or unverified containers");
    expect(wrapper.text()).toContain("Excluded from bulk selection");
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Select all stack updates"))
      ?.trigger("click");

    const runningInput = wrapper.find<HTMLInputElement>(
      'input[aria-label="Select update repo/api:1.0"]',
    );
    const stoppedInput = wrapper.find<HTMLInputElement>(
      'input[aria-label="Select update repo/worker:1.0"]',
    );
    expect(runningInput.element.checked).toBe(true);
    expect(stoppedInput.element.checked).toBe(false);

    await stoppedInput.setValue(true);

    expect(stoppedInput.element.checked).toBe(true);
    expect(wrapper.text()).toContain(
      "Stopped before this update: sidecar. Running services: worker.",
    );
  });

  it("keeps updates to WUDup itself out of every selection", async () => {
    const wud = pendingGroupedItem({
      line_no: 1,
      image: "getwud/wud:9.5.0",
      repo: "getwud/wud",
      services: ["wud"],
      running_services: ["wud"],
    });
    const wudup = pendingGroupedItem({
      line_no: 2,
      image: "ghcr.io/magrhino/wudup:edge",
      repo: "ghcr.io/magrhino/wudup",
      services: ["wudup"],
      running_services: ["wudup"],
      self_update_services: ["wudup"],
    });
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = {
      ...pendingResponse([wud, wudup]),
      grouping: pendingGrouping([wud, wudup]),
    };
    mockPendingLifecycle(settings, updates);
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    expect(wrapper.text()).toContain("Updates to WUDup itself");
    expect(wrapper.text()).toContain("WUDup itself");
    expect(wrapper.text()).toContain(
      "Use the self-update action, or update this stack from the host.",
    );
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Select all stack updates"))
      ?.trigger("click");

    const wudInput = wrapper.find<HTMLInputElement>(
      'input[aria-label="Select update getwud/wud:9.5.0"]',
    );
    const wudupInput = wrapper.find<HTMLInputElement>(
      'input[aria-label="Select update ghcr.io/magrhino/wudup:edge"]',
    );
    expect(wudInput.element.checked).toBe(true);
    expect(wudupInput.element.checked).toBe(false);
    expect(wudupInput.element.disabled).toBe(true);
  });

  it("leaves the Docker endpoint WUDup uses out of Select all", async () => {
    const app = pendingGroupedItem({
      line_no: 1,
      image: "repo/app:latest",
      services: ["app"],
      running_services: ["app"],
    });
    const proxy = pendingGroupedItem({
      line_no: 2,
      image: "lscr.io/linuxserver/socket-proxy:latest",
      services: ["socket-proxy"],
      running_services: ["socket-proxy"],
      docker_endpoint_services: ["socket-proxy"],
    });
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = {
      ...pendingResponse([app, proxy]),
      grouping: pendingGrouping([app, proxy]),
    };
    mockPendingLifecycle(settings, updates);
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    expect(wrapper.text()).toContain("WUDup's Docker connection");
    expect(wrapper.text()).toContain("docker compose up -d socket-proxy");
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Select all stack updates"))
      ?.trigger("click");

    const appInput = wrapper.find<HTMLInputElement>(
      'input[aria-label="Select update repo/app:latest"]',
    );
    const proxyInputs = wrapper.findAll<HTMLInputElement>(
      'input[aria-label="Select update lscr.io/linuxserver/socket-proxy:latest"]',
    );
    expect(appInput.element.checked).toBe(true);
    expect(proxyInputs).toHaveLength(1);
    expect(proxyInputs[0]!.element.checked).toBe(false);
    expect(proxyInputs[0]!.element.disabled).toBe(true);
  });

  const pinned = { compose_images: ["repo/proxy:1.0@sha256:old"] };
  it.each([
    [
      "tag update",
      { desired_tag: "2.0", target_image: "repo/proxy:2.0", digest: "sha256:new" },
      "repo/proxy:2.0",
    ],
    [
      "tag update of a pinned image",
      { ...pinned, desired_tag: "2.0", target_image: "repo/proxy:2.0", digest: "sha256:new" },
      "repo/proxy:2.0@sha256:new",
    ],
    [
      "pinned image with pinning off",
      { ...pinned, target_image: "repo/proxy:1.0", digest: "sha256:new" },
      "repo/proxy:1.0@sha256:new",
    ],
    [
      "pinned image with pinning on",
      { ...pinned, target_image: "repo/proxy:1.0@sha256:new", digest: "sha256:new" },
      "repo/proxy:1.0@sha256:new",
    ],
    [
      "planned unpin",
      { ...pinned, action: "digest-unpin", target_image: "repo/proxy:2.0", digest: "sha256:new" },
      "repo/proxy:2.0 (this removes its digest pin)",
    ],
    [
      "pinned image with no known digest",
      { ...pinned, desired_tag: "2.0", target_image: "repo/proxy:2.0", digest: "" },
      "repo/proxy:2.0 (this removes its digest pin)",
    ],
  ])("tells the operator to edit Compose first for a proxy %s", async (_name, overrides, image) => {
    const proxy = pendingGroupedItem({
      line_no: 1,
      image: "repo/proxy:1.0",
      desired_tag: "",
      services: ["proxy"],
      docker_endpoint_services: ["proxy"],
      ...overrides,
    });
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = { ...pendingResponse([proxy]), grouping: pendingGrouping([proxy]) };
    mockPendingLifecycle(settings, updates);
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    expect(wrapper.text()).toContain(
      `set the image in the stack's Compose file to ${image}, then run`,
    );
    expect(wrapper.text().includes("wud.tag.include")).toBe(
      proxy.action === "digest-unpin",
    );
  });

  it("leaves stopped services out of the proxy's host commands", async () => {
    const proxy = pendingGroupedItem({
      line_no: 1,
      image: "repo/proxy:latest",
      desired_tag: "",
      services: ["proxy", "spare"],
      running_services: ["proxy"],
      stopped_services: ["spare"],
      docker_endpoint_services: ["proxy"],
    });
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = { ...pendingResponse([proxy]), grouping: pendingGrouping([proxy]) };
    mockPendingLifecycle(settings, updates);
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    const text = wrapper.text();
    expect(text).toContain("docker compose pull proxy && docker compose up -d proxy");
    expect(text).not.toContain("up -d proxy spare");
  });

  it("shows snooze state and release notes for the proxy, and finds it by search", async () => {
    const proxy = pendingGroupedItem({
      line_no: 1,
      image: "repo/proxy:latest",
      repo: "repo/proxy",
      desired_tag: "",
      services: ["proxy"],
      docker_endpoint_services: ["proxy"],
    });
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [snooze({ service_key: "media/proxy", kind: "time" })];
    updates.pending = { ...pendingResponse([proxy]), grouping: pendingGrouping([proxy]) };
    mockPendingLifecycle(settings, updates);
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    const row = wrapper.findComponent({ name: "PendingUpdateRow" });
    expect(row.props("statusLabel")).toBe("Snoozed");
    expect(row.findComponent({ name: "PendingReleaseNotes" }).exists()).toBe(true);
    expect(wrapper.text()).not.toContain("Snoozed pending entries");

    const search = wrapper.find<HTMLInputElement>('input[aria-label="Search pending updates"]');
    await search.setValue("repo/proxy");
    expect(wrapper.text()).toContain("WUDup's Docker connection");
    await search.setValue("nothing-matches-this");
    expect(wrapper.text()).not.toContain("WUDup's Docker connection");
  });

  it("keeps a snoozed update to WUDup itself out of the snoozed panel", async () => {
    const wudup = pendingGroupedItem({
      line_no: 1,
      image: "ghcr.io/magrhino/wudup:edge",
      repo: "ghcr.io/magrhino/wudup",
      services: ["wudup"],
      running_services: ["wudup"],
      self_update_services: ["wudup"],
    });
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [
      snooze({
        service_key: "media/wudup",
        snoozed_until: "2026-06-20T18:36:13+00:00",
        kind: "time",
      }),
    ];
    updates.pending = {
      ...pendingResponse([wudup]),
      grouping: pendingGrouping([wudup]),
    };
    mockPendingLifecycle(settings, updates);
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    expect(wrapper.text()).toContain("Updates to WUDup itself");
    expect(wrapper.text()).not.toContain("Snoozed pending entries");
    const wudupInputs = wrapper.findAll<HTMLInputElement>(
      'input[aria-label="Select update ghcr.io/magrhino/wudup:edge"]',
    );
    expect(wudupInputs).toHaveLength(1);
    expect(wudupInputs[0]!.element.disabled).toBe(true);
  });

  it("offers only the verified subset of a mixed metadata selection", async () => {
    const fresh = pendingItem({
      line_no: 1,
      metadata_status: "fresh",
    });
    const retained = pendingItem({
      line_no: 2,
      raw: "repo/worker:1.0",
      image: "repo/worker:1.0",
      key: "repo/worker",
      repo: "repo/worker",
      source_id: "docker.local.worker",
      metadata_status: "retained",
    });
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse([fresh, retained]);
    mockPendingLifecycle(settings, updates);
    const createPlan = vi.spyOn(updates, "createPlan").mockImplementation(
      async (_lines, _allow, _tags, _approvals, selections = []) => {
        updates.plan = planResponse({
          selected_line_numbers: [1],
          selected_selections: selections,
        });
      },
    );
    const wrapper = mountPendingView(pinia);

    expect(wrapper.text()).toContain("Fresh metadata");
    expect(wrapper.text()).toContain("Retained metadata");

    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Select all stack updates"))
      ?.trigger("click");
    await wrapper
      .find(`input[aria-label="New tag for ${retained.image}"]`)
      .setValue("bad tag");

    expect(wrapper.text()).toContain(
      "2 updates selected in media · 1 verified update · 1 blocked update",
    );
    expect(wrapper.text()).toContain(
      "1 selected update is blocked because its metadata is stale. Check your WUD configuration.",
    );
    const preview = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review 1 verified update"));
    expect(
      wrapper
        .findAll("button")
        .filter((button) => button.text().includes("Review 1 verified update")),
    ).toHaveLength(2);
    expect(
      wrapper
        .findAll("button")
        .filter((button) => button.text().includes("Review 1 verified update"))
        .every((button) => button.attributes("disabled") === undefined),
    ).toBe(true);
    await preview?.trigger("click");
    await flushPromises();

    expect(createPlan).toHaveBeenCalledWith(
      [1],
      true,
      [],
      [],
      [{ line_no: 1, selection_id: "selection-1" }],
    );
    const dialog = wrapper.find('[role="dialog"]');
    expect(dialog.text()).toContain(
      "It will stay pending and will not be applied.",
    );
    expect(
      dialog
        .findAll("button")
        .some((button) => button.text().includes("Apply 1 verified update")),
    ).toBe(true);
  });

  it("shows unmatched entries in the plan review without a removal action", async () => {
    const item = unmatchedPendingItem();
    const { pinia, settings, updates } = setupStores(false);
    updates.pending = pendingWithUnmatched(item);
    mockPendingLifecycle(settings, updates);
    vi.spyOn(updates, "createPlan").mockImplementation(async () => {
      updates.plan = unmatchedCleanupPlan(item);
    });
    const wrapper = mountPendingView(pinia);

    expect(wrapper.text()).toContain("Stale pending entries");
    expect(wrapper.text()).toContain(
      "1 pending line needs review: Compose file missing.",
    );
    expect(wrapper.text()).toContain("Compose file missing");
    expect(wrapper.text()).toContain(
      "Running container exists, but its Compose file is missing or archived.",
    );
    expect(wrapper.text()).not.toContain("Preflight found");

    await wrapper
      .find('input[aria-label="Select update repo/old:latest"]')
      .setValue(true);
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review selected ("))
      ?.trigger("click");
    await flushPromises();

    const dialog = wrapper.find('[role="dialog"]');
    expect(dialog.text()).toContain("Unmatched pending entries");
    expect(dialog.text()).toContain(
      "1 entry needs review: Compose file missing.",
    );
    expect(dialog.text()).toContain(
      "Running container exists, but its Compose file is missing or archived.",
    );
    const guidance = dialog.find('[aria-label="Unmatched entry guidance"]');
    expect(guidance.exists()).toBe(true);
    for (const entry of [
      ...stalePendingPreflightFindings,
      ...stalePendingPossibleReasons,
      ...stalePendingRecommendedActions,
    ]) {
      expect(guidance.text()).toContain(entry);
    }
    expect(guidance.findAll("li")).toHaveLength(
      stalePendingPreflightFindings.length +
        stalePendingPossibleReasons.length +
        stalePendingRecommendedActions.length,
    );
    expect(dialog.text()).not.toContain("No Compose service matched repo/old:latest.");
    expect(dialog.find(".warning-list").exists()).toBe(false);
    expect(
      dialog.findAll("button").some((button) => button.text().includes("Remove")),
    ).toBe(false);
  });

  it("refreshes pending metadata from status timestamp changes while mounted", async () => {
    vi.useFakeTimers();
    const { pinia, connection, settings, updates } = setupStores(true);
    updates.pending = pendingResponse();
    updates.pendingWudMetadataCheckedAt = "2026-01-02T00:00:00+00:00";
    const lifecycle = mockPendingLifecycle(settings, updates);
    const loadStatus = vi.spyOn(connection, "loadStatus").mockImplementation(async () => {
      connection.status = statusResponse({
        source_hash: updates.pending?.source_hash ?? "",
        wud_api: wudApiStatus({
          last_checked_at: "2026-01-02T00:00:30+00:00",
        }),
      });
    });
    const refreshPendingMetadata = vi
      .spyOn(updates, "refreshPendingMetadata")
      .mockResolvedValue();
    const wrapper = mountPendingView(pinia);
    const selectedInput = () =>
      wrapper.find<HTMLInputElement>('input[aria-label="Select update repo/app:1.0"]');

    try {
      await flushPromises();
      lifecycle.loadPending.mockClear();
      lifecycle.loadReleaseNotes.mockClear();
      lifecycle.loadSecurityScans.mockClear();
      await selectedInput().setValue(true);

      await vi.advanceTimersByTimeAsync(30_000);
      await flushPromises();

      expect(loadStatus).toHaveBeenCalledTimes(1);
      expect(loadStatus).toHaveBeenCalledWith({ silent: true });
      expect(refreshPendingMetadata).toHaveBeenCalledTimes(1);
      expect(refreshPendingMetadata).toHaveBeenCalledWith([1]);
      expect(lifecycle.loadPending).not.toHaveBeenCalled();
      expect(lifecycle.loadReleaseNotes).not.toHaveBeenCalled();
      expect(lifecycle.loadSecurityScans).not.toHaveBeenCalled();
      expect(selectedInput().element.checked).toBe(true);

      wrapper.unmount();
      await vi.advanceTimersByTimeAsync(30_000);
      await flushPromises();

      expect(loadStatus).toHaveBeenCalledTimes(1);
      expect(refreshPendingMetadata).toHaveBeenCalledTimes(1);
      expect(lifecycle.loadPending).not.toHaveBeenCalled();
    } finally {
      wrapper.unmount();
      vi.useRealTimers();
    }
  });

  it("refreshes selected metadata when the status source hash changes", async () => {
    vi.useFakeTimers();
    const { pinia, connection, settings, updates } = setupStores(true);
    updates.pending = pendingResponse();
    const lifecycle = mockPendingLifecycle(settings, updates);
    vi.spyOn(connection, "loadStatus").mockImplementation(async () => {
      connection.status = statusResponse({
        // Compared against updates.pending.source_hash, not the prior poll result.
        source_hash: "changed-source-hash",
        wud_api: wudApiStatus({
          last_checked_at: updates.pendingWudMetadataCheckedAt,
        }),
      });
    });
    const refreshPendingMetadata = vi
      .spyOn(updates, "refreshPendingMetadata")
      .mockResolvedValue();
    const wrapper = mountPendingView(pinia);
    const selectedInput = () =>
      wrapper.find<HTMLInputElement>('input[aria-label="Select update repo/app:1.0"]');

    try {
      await flushPromises();
      lifecycle.loadPending.mockClear();
      lifecycle.loadReleaseNotes.mockClear();
      lifecycle.loadSecurityScans.mockClear();
      await selectedInput().setValue(true);

      await vi.advanceTimersByTimeAsync(30_000);
      await flushPromises();

      expect(refreshPendingMetadata).toHaveBeenCalledWith([1]);
      expect(lifecycle.loadPending).not.toHaveBeenCalled();
      expect(lifecycle.loadReleaseNotes).toHaveBeenCalledTimes(1);
      expect(lifecycle.loadSecurityScans).toHaveBeenCalledTimes(1);
    } finally {
      wrapper.unmount();
      vi.useRealTimers();
    }
  });

  it("disables security scan refresh while an apply job is active", async () => {
    const { pinia, settings, updates } = setupStores(true);
    const pending = pendingResponse();
    updates.pending = pending;
    updates.securityScans = {
      source_file: pending.source_file,
      source: pending.source,
      source_hash: pending.source_hash ?? "",
      scanning_enabled: true,
      scanner: "trivy",
      scan_mode: "registry",
      count: 0,
      items: [],
      warnings: [],
    };
    updates.applyJob = applyJobResponse({ status: "running" });
    mockPendingLifecycle(settings, updates);
    const refreshSecurityScans = vi
      .spyOn(updates, "refreshSecurityScans")
      .mockResolvedValue();
    const wrapper = mountPendingView(pinia);

    const refreshButton = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Scan candidate images"));

    expect(refreshButton?.exists()).toBe(true);
    expect(refreshButton?.attributes("disabled")).toBeDefined();
    expect(refreshButton?.attributes("title")).toBe(
      "Wait for the active WebUI mutation to finish before scanning candidate images.",
    );
    await refreshButton?.trigger("click");
    expect(refreshSecurityScans).not.toHaveBeenCalled();
  });

  function scannedQueue(states: Array<"not_scanned" | "complete">) {
    const { pinia, settings, updates } = setupStores(true);
    const items = states.map((_state, index) =>
      pendingItem({ line_no: index + 1, image: `repo/app${index + 1}:1.0`, repo: `repo/app${index + 1}` }),
    );
    const pending = pendingResponse(items);
    updates.pending = pending;
    updates.securityScans = {
      source_file: pending.source_file,
      source: pending.source,
      source_hash: pending.source_hash ?? "",
      scanning_enabled: true,
      scanner: "trivy",
      scan_mode: "registry",
      count: states.length,
      items: states.map((state, index) =>
        securityScanInfo({
          line_no: index + 1,
          state,
          verdict: state === "complete" ? "none_reported" : "unknown",
        }),
      ),
      warnings: [],
    };
    mockPendingLifecycle(settings, updates);
    return { pinia, updates };
  }

  it("shows the candidate scan action and status once", () => {
    const { pinia } = scannedQueue(["not_scanned", "not_scanned"]);
    const wrapper = mountPendingView(pinia);

    const controls = wrapper.find(".candidate-scan-controls");
    expect(controls.exists()).toBe(true);
    expect(controls.text()).toContain("No candidate scans yet");
    expect(controls.find('[aria-live="polite"]').text()).toBe("No candidate scans yet");
    expect(controls.text()).toContain("Scan candidate images");
    expect(wrapper.text().split("No candidate scans yet")).toHaveLength(2);
    expect(wrapper.text()).not.toContain("Candidate scan: Not scanned");
  });

  it("keeps row scan cues when candidate scan results differ", () => {
    const { pinia } = scannedQueue(["complete", "not_scanned"]);
    const wrapper = mountPendingView(pinia);

    expect(wrapper.find(".stack-change-preview").text()).toContain("Candidate scan: Not scanned");
    expect(wrapper.find(".candidate-scan-controls").text()).toContain("1 candidate scanned");
  });

  it("shows candidate scan progress and failures beside the scan action", async () => {
    const { pinia, updates } = scannedQueue(["not_scanned"]);
    const wrapper = mountPendingView(pinia);

    updates.securityScansLoading = true;
    updates.securityScanJob = {
      job_id: "job-1",
      status: "queued",
      total_count: 0,
      completed_count: 0,
      result: null,
      error: "",
    };
    await flushPromises();
    expect(wrapper.find(".candidate-scan-controls").text()).toContain(
      "Starting candidate image scans…",
    );

    updates.securityScanJob = {
      job_id: "job-1",
      status: "running",
      total_count: 18,
      completed_count: 3,
      result: null,
      error: "",
    };
    await flushPromises();
    expect(wrapper.find(".candidate-scan-controls").text()).toContain(
      "Scanning 3 of 18 candidate images…",
    );

    updates.securityScansLoading = false;
    updates.securityScanJob = { ...updates.securityScanJob, status: "failure", error: "scanner crashed" };
    updates.securityScansError = "scanner crashed";
    await flushPromises();
    const controls = wrapper.find(".candidate-scan-controls");
    expect(controls.text()).not.toContain("Scanning");
    expect(controls.find('[role="alert"]').text()).toBe(
      "Candidate security scan metadata is unavailable: scanner crashed",
    );
  });

  it("shows security scans unavailable after metadata load fails", () => {
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse();
    updates.securityScans = null;
    updates.securityScansError = "scanner unavailable";
    mockPendingLifecycle(settings, updates);

    const wrapper = mountPendingView(pinia);

    expect(wrapper.text()).toContain(
      "Candidate security scan metadata is unavailable: scanner unavailable",
    );
    expect(wrapper.text()).toContain("Security scans unavailable");
    expect(wrapper.text()).not.toContain("Security scans loading");
  });

  it("does not offer pending entry removal for a selection", async () => {
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    const wrapper = mountPendingView(pinia);

    await wrapper
      .find('input[aria-label="Select stack media"]')
      .setValue(true);
    await flushPromises();

    expect(wrapper.text()).toContain("Review selected (");
    expect(
      wrapper.findAll("button").some((button) => button.text().includes("Remove")),
    ).toBe(false);
  });

  it("keeps release-note notifications post-run only", async () => {
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    const previewReleaseNotifications = vi.spyOn(
      updates,
      "previewReleaseNotifications",
    );
    const wrapper = mountPendingView(pinia);

    await wrapper
      .find('input[aria-label="Select stack media"]')
      .setValue(true);
    await flushPromises();

    const previewButton = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Preview release notes"));
    expect(previewButton).toBeUndefined();
    await previewButton?.trigger("click");

    expect(previewReleaseNotifications).not.toHaveBeenCalled();
  });

  it.each(["success", "partial"] as const)("describes a %s full scan without a container count", async (status) => {
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    updates.pendingRescan = pendingRescanResponse({
      scope: "all",
      status,
      requested_count: 1,
      watched_count: 1,
      wud_api: wudApiStatus({ detail: "Update status is unknown for 2 containers." }),
    });
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    expect(wrapper.text()).toContain("Full WUD scan requested.");
    expect(wrapper.text()).not.toContain("WUD rescan requested for 1 container.");
    expect(wrapper.text()).not.toContain("Update status is unknown for 2 containers.");
    expect(wrapper.text()).toContain(status === "partial"
      ? "WUD reported a partial scan result."
      : "Waiting for fresh WUD results.");
  });

  it("disables WUD rescan controls in read-only mode", async () => {
    const { pinia, settings, updates } = setupStores(false);
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    const rescanPending = vi.spyOn(updates, "rescanPending");
    const wrapper = mountPendingView(pinia);

    const rescanButton = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Rescan WUD"));
    expect(rescanButton?.attributes("disabled")).toBeDefined();
    await rescanButton?.trigger("click");

    expect(wrapper.text()).toContain("Read-only");
    expect(wrapper.find(".pending-rescan-note").text()).toBe(
      "Read-only mode is active. To rescan WUD, scan images, or apply updates, set WUD_WEB_MUTATIONS_ENABLED=true in .env and run docker compose up -d.",
    );
    expect(rescanPending).not.toHaveBeenCalled();
  });

  it("keeps WUD rescan available while the auth session is unknown", async () => {
    const { auth, pinia, settings, updates } = setupStores(true);
    auth.session = null;
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    const rescanPending = vi
      .spyOn(updates, "rescanPending")
      .mockResolvedValue(pendingRescanResponse());
    const wrapper = mountPendingView(pinia);

    const rescanButton = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Rescan WUD"));
    expect(wrapper.text()).not.toContain(
      "To rescan WUD, set WUD_WEB_MUTATIONS_ENABLED=true in .env and run docker compose up -d.",
    );
    expect(wrapper.find(".pending-rescan-note").exists()).toBe(false);
    expect(rescanButton?.attributes("disabled")).toBeUndefined();
    await rescanButton?.trigger("click");

    expect(rescanPending).toHaveBeenCalledWith("all");
  });

  it("disables WUD rescan controls when WUD API is degraded", async () => {
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = {
      ...pendingResponse(),
      wud_api: wudApiStatus({
        state: "unavailable",
        available: false,
        metadata_available: false,
        detail: "WUD API is unavailable: connection refused",
      }),
    };
    mockPendingLifecycle(settings, updates);
    const rescanPending = vi.spyOn(updates, "rescanPending");
    const wrapper = mountPendingView(pinia);

    expect(wrapper.find(".pending-rescan-note").text()).toBe(
      "Rescan unavailable: WUD API is unavailable: connection refused",
    );
    const rescanButton = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Rescan WUD"));
    expect(rescanButton?.attributes("disabled")).toBeDefined();
    await rescanButton?.trigger("click");

    expect(rescanPending).not.toHaveBeenCalled();
  });

  it("allows global WUD rescan when only WUD metadata is degraded", async () => {
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = {
      ...pendingResponse(),
      wud_api: wudApiStatus({
        state: "ready",
        available: true,
        metadata_available: false,
        detail: "WUD API container metadata is unavailable: timeout",
      }),
    };
    mockPendingLifecycle(settings, updates);
    const rescanPending = vi
      .spyOn(updates, "rescanPending")
      .mockResolvedValue(pendingRescanResponse());
    const wrapper = mountPendingView(pinia);

    const rescanButton = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Rescan WUD"));
    expect(rescanButton?.attributes("disabled")).toBeUndefined();
    await rescanButton?.trigger("click");

    expect(rescanPending).toHaveBeenCalledWith("all");
  });

  it("disables selected WUD rescan when selected rows lack WUD metadata", async () => {
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    const rescanPending = vi.spyOn(updates, "rescanPending");
    const wrapper = mountPendingView(pinia);

    await wrapper
      .find('input[aria-label="Select stack media"]')
      .setValue(true);
    await flushPromises();

    expect(wrapper.text()).toContain("Selected entries do not have WUD container IDs.");
    const selectedRescan = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Rescan selected"));
    expect(selectedRescan?.attributes("disabled")).toBeDefined();
    await selectedRescan?.trigger("click");

    expect(rescanPending).not.toHaveBeenCalled();
  });

  it("rescans selected WUD metadata rows", async () => {
    const item = pendingItem({
      wud_metadata: wudContainerMetadata(),
    });
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse([item]);
    mockPendingLifecycle(settings, updates);
    const rescanPending = vi
      .spyOn(updates, "rescanPending")
      .mockResolvedValue(pendingRescanResponse({ scope: "selected" }));
    const wrapper = mountPendingView(pinia);

    await wrapper
      .find('input[aria-label="Select stack media"]')
      .setValue(true);
    await flushPromises();
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Rescan selected"))
      ?.trigger("click");

    expect(rescanPending).toHaveBeenCalledWith("selected", [1]);
  });

  it("starts a stack update with the full stack line set", async () => {
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse([
      pendingItem({ line_no: 4, image: "repo/app:1.0", repo: "repo/app" }),
      pendingItem({ line_no: 9, image: "repo/worker:1.0", repo: "repo/worker" }),
    ]);
    mockPendingLifecycle(settings, updates);
    const createPlan = vi.spyOn(updates, "createPlan").mockResolvedValue();
    const wrapper = mountPendingView(pinia);

    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review media plan"))
      ?.trigger("click");

    expect(createPlan).toHaveBeenCalledWith(
      [4, 9],
      true,
      [],
      [],
      [
        { line_no: 4, selection_id: "selection-4" },
        { line_no: 9, selection_id: "selection-9" },
      ],
    );
  });

  it("selects identical shared-line rows independently by stack", async () => {
    const activeItem = pendingGroupedItem({
      line_no: 1,
      selection_id: "selection-active",
      image: "repo/shared:latest",
      repo: "repo/shared",
      services: ["app"],
    });
    const backupItem = pendingGroupedItem({
      line_no: 1,
      selection_id: "selection-backup",
      image: "repo/shared:latest",
      repo: "repo/shared",
      services: ["app"],
    });
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = {
      ...pendingResponse([
        pendingItem({
          line_no: 1,
          image: "repo/shared:latest",
          repo: "repo/shared",
        }),
      ]),
      grouping: {
        status: "ready",
        groups: [
          {
            name: "active",
            directory: "/docker/active",
            compose_file: "docker-compose.yml",
            project_directory: "/docker/active",
            services_label: "app",
            services: ["app"],
            line_numbers: [1],
            items: [activeItem],
          },
          {
            name: "backup",
            directory: "/docker/backup",
            compose_file: "docker-compose.yml",
            project_directory: "/docker/backup",
            services_label: "app",
            services: ["app"],
            line_numbers: [1],
            items: [backupItem],
          },
        ],
        unmatched: [],
        warnings: [],
      },
    };
    mockPendingLifecycle(settings, updates);
    const createPlan = vi.spyOn(updates, "createPlan").mockResolvedValue();
    const wrapper = mountPendingView(pinia);
    const rowCheckboxes = wrapper.findAll(
      'input[aria-label="Select update repo/shared:latest"]',
    );

    expect(rowCheckboxes).toHaveLength(2);
    await rowCheckboxes[0].setValue(true);
    expect((rowCheckboxes[0].element as HTMLInputElement).checked).toBe(true);
    expect((rowCheckboxes[1].element as HTMLInputElement).checked).toBe(false);
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review selected ("))
      ?.trigger("click");

    expect(createPlan).toHaveBeenLastCalledWith(
      [1],
      true,
      [],
      [],
      [{ line_no: 1, selection_id: "selection-active" }],
    );

    await rowCheckboxes[0].setValue(false);
    await rowCheckboxes[1].setValue(true);
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review selected ("))
      ?.trigger("click");

    expect(createPlan).toHaveBeenLastCalledWith(
      [1],
      true,
      [],
      [],
      [{ line_no: 1, selection_id: "selection-backup" }],
    );

    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Select all stack updates"))
      ?.trigger("click");
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review selected ("))
      ?.trigger("click");
    expect(createPlan).toHaveBeenLastCalledWith(
      [1],
      true,
      [],
      [],
      [
        { line_no: 1, selection_id: "selection-active" },
        { line_no: 1, selection_id: "selection-backup" },
      ],
    );
  });

  it("marks a stack indeterminate after one grouped item is deselected", async () => {
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse([
      pendingItem({ line_no: 1, image: "repo/app:1.0", repo: "repo/app" }),
      pendingItem({ line_no: 2, image: "repo/worker:1.0", repo: "repo/worker" }),
    ]);
    mockPendingLifecycle(settings, updates);
    const createPlan = vi.spyOn(updates, "createPlan").mockResolvedValue();
    const wrapper = mountPendingView(pinia);
    const stackCheckbox = wrapper.find('input[aria-label="Select stack media"]');

    await stackCheckbox.setValue(true);
    await wrapper
      .find('input[aria-label="Select update repo/worker:1.0"]')
      .setValue(false);
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review selected ("))
      ?.trigger("click");

    expect(
      wrapper.find('input[aria-label="Select stack media"]').attributes("aria-checked"),
    ).toBe("mixed");
    expect(createPlan).toHaveBeenCalledWith(
      [1],
      true,
      [],
      [],
      [{ line_no: 1, selection_id: "selection-1" }],
    );
  });

  it("excludes unmatched items from select all stack updates", async () => {
    const stackItem = pendingGroupedItem({
      line_no: 1,
      image: "repo/app:1.0",
      repo: "repo/app",
    });
    const unmatchedItem = pendingGroupedItem({
      line_no: 2,
      image: "repo/loose:1.0",
      repo: "repo/loose",
      services: [],
    });
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = {
      ...pendingResponse([stackItem, unmatchedItem]),
      grouping: {
        ...pendingGrouping([stackItem]),
        unmatched: [unmatchedItem],
      },
    };
    mockPendingLifecycle(settings, updates);
    const createPlan = vi.spyOn(updates, "createPlan").mockResolvedValue();
    const wrapper = mountPendingView(pinia);

    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Select all stack updates"))
      ?.trigger("click");
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review selected ("))
      ?.trigger("click");

    expect(wrapper.text()).toContain("No Compose match");
    expect(createPlan).toHaveBeenCalledWith(
      [1],
      true,
      [],
      [],
      [{ line_no: 1, selection_id: "selection-1" }],
    );
  });

  it("excludes time-snoozed items from bulk stack selection but allows direct selection", async () => {
    const { createPlan, wrapper } = mountPendingWithSnooze("time");

    await selectAllAndPreview(wrapper);

    expect(wrapper.text()).toContain("Snoozed pending entries");
    expect(wrapper.text()).toContain("Excluded from bulk selection while snoozed.");
    expect(createPlan).toHaveBeenCalledWith(
      [2],
      true,
      [],
      [],
      [{ line_no: 2, selection_id: "selection-2" }],
    );

    await wrapper
      .find('input[aria-label="Select update repo/app:1.0"]')
      .setValue(true);
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review selected ("))
      ?.trigger("click");

    expect(createPlan).toHaveBeenLastCalledWith(
      [1, 2],
      true,
      [],
      [],
      [
        { line_no: 1, selection_id: "selection-1" },
        { line_no: 2, selection_id: "selection-2" },
      ],
    );
  });

  it("excludes dependency-snoozed items from bulk stack selection", async () => {
    const { createPlan, wrapper } = mountPendingWithSnooze("dependency");

    await selectAllAndPreview(wrapper);

    expect(wrapper.text()).toContain("Snoozed pending entries");
    expect(createPlan).toHaveBeenCalledWith(
      [2],
      true,
      [],
      [],
      [{ line_no: 2, selection_id: "selection-2" }],
    );
  });

  it("excludes future active snooze kinds from bulk stack selection", async () => {
    const { createPlan, wrapper } = mountPendingWithSnooze(
      "maintenance" as SnoozeKind,
    );

    await selectAllAndPreview(wrapper);

    expect(wrapper.text()).toContain("Snoozed pending entries");
    expect(createPlan).toHaveBeenCalledWith(
      [2],
      true,
      [],
      [],
      [{ line_no: 2, selection_id: "selection-2" }],
    );
  });

  it("snoozes one image from the pending queue without leaving the page", async () => {
    const appItem = pendingGroupedItem({
      line_no: 1,
      image: "repo/app:1.0",
      repo: "repo/app",
      services: ["app"],
    });
    const dbItem = pendingGroupedItem({
      line_no: 2,
      image: "repo/db:1.0",
      repo: "repo/db",
      services: ["db"],
    });
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [];
    updates.pending = {
      ...pendingResponse([appItem, dbItem]),
      grouping: pendingGrouping([appItem, dbItem]),
    };
    mockPendingLifecycle(settings, updates);
    const createSnooze = vi
      .spyOn(settings, "createSnooze")
      .mockImplementation(async (serviceKey, snoozedUntil) => {
        settings.snoozes = [
          snooze({ service_key: serviceKey, snoozed_until: snoozedUntil }),
        ];
      });
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    expect(wrapper.text()).not.toContain("Snoozed pending entries");
    await wrapper
      .find('input[aria-label="Select update repo/app:1.0"]')
      .setValue(true);
    expect(wrapper.text()).toContain("Review selected (1)");
    await wrapper.find('button[aria-label="Snooze repo/app:1.0"]').trigger("click");

    const dialog = wrapper.find('[role="dialog"]');
    expect(dialog.text()).toContain("Snooze update");
    expect(dialog.text()).toContain("Holds every update for this service until");
    expect(dialog.text()).toContain("Saved in WUDup only.");
    expect(dialog.text()).toContain("media/app");
    await dialog.find('select[aria-label="Snooze duration"]').setValue("168");
    await dialog.find('input[aria-label="Snooze reason"]').setValue(" waiting on upstream fix ");
    const before = Date.now();
    await dialog
      .findAll("button")
      .find((button) => button.text() === "Snooze")
      ?.trigger("click");
    await flushPromises();

    expect(createSnooze).toHaveBeenCalledTimes(1);
    const [serviceKey, snoozedUntil, reason, state] = createSnooze.mock.calls[0]!;
    expect([serviceKey, reason, state]).toEqual([
      "media/app",
      "waiting on upstream fix",
      "active",
    ]);
    const weekMs = 7 * 24 * 60 * 60 * 1000;
    expect(Date.parse(snoozedUntil) - before).toBeGreaterThanOrEqual(weekMs);
    expect(Date.parse(snoozedUntil) - Date.now()).toBeLessThanOrEqual(weekMs);
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false);
    expect(wrapper.text()).toContain(
      `Snoozed media/app until ${new Date(snoozedUntil).toLocaleString()}.`,
    );
    expect(wrapper.text()).toContain("Snoozed pending entries");
    expect(wrapper.text()).toContain("Review selected (0)");
    expect(wrapper.find('button[aria-label="Snooze repo/app:1.0"]').exists()).toBe(false);
    expect(wrapper.find('button[aria-label="Snooze repo/db:1.0"]').exists()).toBe(true);
  });

  it("keeps the snooze dialog open with the error when the snooze is not saved", async () => {
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [];
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    vi.spyOn(settings, "createSnooze").mockRejectedValue(new Error("CSRF token expired"));
    vi.spyOn(settings, "loadSnoozes").mockResolvedValue();
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    await wrapper.find('button[aria-label^="Snooze "]').trigger("click");
    await wrapper
      .find('[role="dialog"]')
      .findAll("button")
      .find((button) => button.text() === "Snooze")
      ?.trigger("click");
    await flushPromises();

    expect(wrapper.find('[role="dialog"]').text()).toContain(
      "Snooze was not saved: CSRF token expired",
    );
  });

  it("reports a partial multi-service snooze and retries only the unsaved service", async () => {
    const item = pendingGroupedItem({
      line_no: 1,
      image: "repo/app:1.0",
      repo: "repo/app",
      services: ["web", "worker"],
    });
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [];
    updates.pending = {
      ...pendingResponse([item]),
      grouping: pendingGrouping([item]),
    };
    mockPendingLifecycle(settings, updates);
    let failWorker = true;
    const createSnooze = vi
      .spyOn(settings, "createSnooze")
      .mockImplementation(async (serviceKey, snoozedUntil) => {
        if (serviceKey === "media/worker" && failWorker) {
          throw new Error("database is locked");
        }
        settings.snoozes = [
          ...settings.snoozes,
          snooze({ id: settings.snoozes.length + 1, service_key: serviceKey, snoozed_until: snoozedUntil }),
        ];
      });
    const loadSnoozes = vi.spyOn(settings, "loadSnoozes").mockResolvedValue();
    const wrapper = mountPendingView(pinia);
    await flushPromises();
    const confirm = () =>
      wrapper
        .find('[role="dialog"]')
        .findAll("button")
        .find((button) => button.text() === "Snooze")
        ?.trigger("click");

    await wrapper.find('button[aria-label="Snooze repo/app:1.0"]').trigger("click");
    expect(wrapper.find('[role="dialog"]').text()).toContain("media/web, media/worker");
    await confirm();
    await flushPromises();

    expect(loadSnoozes).toHaveBeenCalledWith("active");
    expect(wrapper.find('[role="dialog"]').text()).toContain(
      "Snoozed media/web, but media/worker was not saved: database is locked. Try again to snooze the rest.",
    );

    failWorker = false;
    await confirm();
    await flushPromises();

    expect(createSnooze.mock.calls.map(([serviceKey]) => serviceKey)).toEqual([
      "media/web",
      "media/worker",
      "media/worker",
    ]);
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("Snoozed media/web, media/worker until");
  });

  it("treats a snooze that saved before its refresh failed as saved", async () => {
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [];
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    vi.spyOn(settings, "createSnooze").mockImplementation(async (serviceKey) => {
      settings.snoozes = [snooze({ service_key: serviceKey })];
      throw new Error("snooze list refresh failed");
    });
    vi.spyOn(settings, "loadSnoozes").mockResolvedValue();
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    await wrapper.find('button[aria-label^="Snooze "]').trigger("click");
    await wrapper
      .find('[role="dialog"]')
      .findAll("button")
      .find((button) => button.text() === "Snooze")
      ?.trigger("click");
    await flushPromises();

    expect(wrapper.find('[role="dialog"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("Snoozed media/app until");
  });

  it("says it cannot confirm a snooze when the save timed out", async () => {
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [];
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    vi.spyOn(settings, "createSnooze").mockRejectedValue(new ApiTimeoutError("timed out"));
    vi.spyOn(settings, "loadSnoozes").mockResolvedValue();
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    await wrapper.find('button[aria-label^="Snooze "]').trigger("click");
    await wrapper
      .find('[role="dialog"]')
      .findAll("button")
      .find((button) => button.text() === "Snooze")
      ?.trigger("click");
    await flushPromises();

    expect(wrapper.find('[role="dialog"]').text()).toContain(
      "WUDup could not confirm whether the snooze was saved. Check Snoozes before trying again.",
    );
  });

  it("says it cannot confirm a snooze when the save and the re-read both fail", async () => {
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [];
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    vi.spyOn(settings, "createSnooze").mockRejectedValue(new Error("network down"));
    vi.spyOn(settings, "loadSnoozes").mockRejectedValue(new Error("network down"));
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    await wrapper.find('button[aria-label^="Snooze "]').trigger("click");
    await wrapper
      .find('[role="dialog"]')
      .findAll("button")
      .find((button) => button.text() === "Snooze")
      ?.trigger("click");
    await flushPromises();

    expect(wrapper.find('[role="dialog"]').text()).toContain(
      "WUDup could not confirm whether the snooze was saved: network down. Check Snoozes before trying again.",
    );
  });

  it("counts the snooze end time from each opening of the dialog", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      const opened = new Date(2026, 9, 27, 9, 0, 0);
      vi.setSystemTime(opened);
      const item = pendingGroupedItem({ line_no: 1, image: "repo/app:1.0", repo: "repo/app" });
      const target = { group: pendingGrouping([item]).groups[0]!, item };
      const wrapper = mount(PendingSnoozeDialog, {
        props: { target: null },
        global: { plugins: [createPinia()], stubs: naiveStubs },
      });
      const dayMs = 24 * 60 * 60 * 1000;
      const untilText = (from: Date) =>
        `until ${new Date(from.getTime() + dayMs).toLocaleString()}`;

      await wrapper.setProps({ target });
      expect(wrapper.text()).toContain(untilText(opened));

      await wrapper.setProps({ target: null });
      const reopened = new Date(opened.getTime() + 2 * 60 * 60 * 1000);
      vi.setSystemTime(reopened);
      await wrapper.setProps({ target: { ...target } });
      expect(wrapper.text()).toContain(untilText(reopened));
    } finally {
      vi.useRealTimers();
    }
  });

  it("closes the snooze dialog without saving", async () => {
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [];
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    const createSnooze = vi.spyOn(settings, "createSnooze");
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    await wrapper.find('button[aria-label^="Snooze "]').trigger("click");
    wrapper
      .findComponent(PendingSnoozeDialog)
      .findComponent(naiveStubs.NModal)
      .vm.$emit("update:show", false);
    await flushPromises();

    expect(wrapper.find('[role="dialog"]').exists()).toBe(false);
    expect(createSnooze).not.toHaveBeenCalled();
  });

  it("disables inline snoozing in read-only mode", async () => {
    const { pinia, settings, updates } = setupStores(false);
    settings.snoozes = [];
    updates.pending = pendingResponse();
    mockPendingLifecycle(settings, updates);
    const createSnooze = vi.spyOn(settings, "createSnooze");
    const wrapper = mountPendingView(pinia);
    await flushPromises();

    const button = wrapper.find('button[aria-label^="Snooze "]');
    expect(button.attributes("disabled")).toBeDefined();
    expect(button.attributes("title")).toContain("Read-only mode is active.");
    await button.trigger("click");
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false);
    expect(createSnooze).not.toHaveBeenCalled();
  });

  it("shows matched snoozes before stale entries without selecting them in bulk", async () => {
    const snoozedItem = pendingGroupedItem({
      line_no: 1,
      image: "repo/app:1.0",
      repo: "repo/app",
      services: ["app"],
    });
    const stackItem = pendingGroupedItem({
      line_no: 3,
      image: "repo/db:1.0",
      repo: "repo/db",
      services: ["db"],
    });
    const staleItem = {
      ...unmatchedPendingItem(),
      line_no: 2,
    };
    const candidate = pendingSnoozedCandidate({
      key: "hidden-candidate",
      service_key: "media/tv/hidden",
      stack: "media",
      service: "hidden",
      image: "repo/hidden:1.0",
      target_image: "repo/hidden:1.1",
      source_id: "docker.local.hidden",
    });
    const grouping = pendingGrouping([snoozedItem, stackItem]);
    const { pinia, settings, updates } = setupStores(true);
    settings.snoozes = [
      snooze({
        service_key: "media/app",
        reason: "maintenance window",
      }),
    ];
    updates.pending = {
      ...pendingResponse([snoozedItem, staleItem, stackItem]),
      grouping: {
        ...grouping,
        unmatched: [staleItem],
      },
      snoozed_candidates: [candidate],
    };
    mockPendingLifecycle(settings, updates);
    const createPlan = vi.spyOn(updates, "createPlan").mockResolvedValue();
    const wrapper = mountPendingView(pinia);
    const text = wrapper.text();

    expect(text).toContain("Snoozed pending entries");
    expect(text).toContain("repo/app:1.0");
    expect(text).toContain("media / tv / hidden");
    expect(text).toContain("repo/hidden:1.0 -> repo/hidden:1.1");
    expect(text).toContain("No matching pending update row.");
    expect(text.indexOf("Snoozed pending entries")).toBeLessThan(
      text.indexOf("Stale pending entries"),
    );
    expect(
      wrapper.find('input[aria-label="Select update repo/app:1.0"]').exists(),
    ).toBe(true);
    expect(
      wrapper.find('input[aria-label="Select update repo/hidden:1.0"]').exists(),
    ).toBe(false);

    await selectAllAndPreview(wrapper);

    expect(createPlan).toHaveBeenCalledWith(
      [3],
      true,
      [],
      [],
      [{ line_no: 3, selection_id: "selection-3" }],
    );
  });

  it("selects tag update rows and enables tag rewrites when an override is edited", async () => {
    const item = pendingItem();
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse([item]);
    mockPendingLifecycle(settings, updates);
    const createPlan = vi.spyOn(updates, "createPlan").mockResolvedValue();
    const wrapper = mountPendingView(pinia);

    await wrapper
      .find(`input[aria-label="New tag for ${item.image}"]`)
      .setValue("1.2");
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review selected ("))
      ?.trigger("click");

    expect(
      (wrapper.find(`input[aria-label="Select update ${item.image}"]`).element as HTMLInputElement)
        .checked,
    ).toBe(true);
    expect(createPlan).toHaveBeenCalledWith(
      [1],
      true,
      [{ line_no: 1, tag: "1.2" }],
      [],
      [{ line_no: 1, selection_id: "selection-1" }],
    );
  });

  it("blocks invalid pending tag overrides before planning", async () => {
    const item = pendingItem();
    const { pinia, settings, updates } = setupStores(true);
    updates.pending = pendingResponse([item]);
    mockPendingLifecycle(settings, updates);
    const createPlan = vi.spyOn(updates, "createPlan");
    const wrapper = mountPendingView(pinia);

    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Select all"))
      ?.trigger("click");
    await wrapper
      .find(`input[aria-label="New tag for ${item.image}"]`)
      .setValue("bad tag");

    expect(wrapper.text()).toContain(`${item.image} has an invalid new tag`);
    const updateButton = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Review selected ("));
    expect(updateButton?.attributes("disabled")).toBeDefined();
    await updateButton?.trigger("click");
    expect(createPlan).not.toHaveBeenCalled();
  });
});
