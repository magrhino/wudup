import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, webApi, type ReleaseRiskInfo } from "../src/api/client";
import PendingReleaseNotes from "../src/components/pending/PendingReleaseNotes.vue";
import PendingRiskCheckControls from "../src/components/pending/PendingRiskCheckControls.vue";
import { useAuthStore } from "../src/stores/auth";
import { useReleaseRiskStore } from "../src/stores/releaseRisk";
import { useUpdatesStore } from "../src/stores/updates";
import { authSession, releaseNoteInfo, releaseNotesResponse } from "./helpers/fixtures";
import { naiveStubs } from "./helpers/mount";

const usage = { model: "claude-haiku-5-5", monthly_calls: 200, revision: 6, calls: 3, input_tokens: 4000, output_tokens: 500 };

function risk(overrides: Partial<ReleaseRiskInfo> = {}): ReleaseRiskInfo {
  return {
    key: "key-a", status: "not_checked", level: "unknown", reason: "", required_action: "",
    partial: false, model: "", checked_at: "", ...overrides,
  };
}

function answer(overrides: Partial<ReleaseRiskInfo> = {}): ReleaseRiskInfo {
  return risk({ status: "ready", level: "high", reason: "Drops the old database.", model: usage.model, ...overrides });
}

function note(line_no: number, info: ReleaseRiskInfo | null, overrides = {}) {
  return releaseNoteInfo({ line_no, risk: info, ...overrides });
}

const mountOptions = { global: { stubs: naiveStubs } };

function mountRow(releaseNote: ReturnType<typeof note>) {
  return mount(PendingReleaseNotes, {
    ...mountOptions,
    props: { releaseNote, candidateLabel: "app", candidateTag: "2.0.0" },
  });
}

describe("release risk checks", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    const auth = useAuthStore();
    auth.session = authSession({ mutations_enabled: true });
    vi.spyOn(auth, "ensureCsrf").mockResolvedValue("csrf");
  });
  afterEach(() => vi.restoreAllMocks());

  it("shows nothing when checks are off", () => {
    const updates = useUpdatesStore();
    updates.releaseNotes = releaseNotesResponse([releaseNoteInfo()]);
    expect(mountRow(releaseNoteInfo()).text()).not.toMatch(/risk/i);
    expect(mount(PendingRiskCheckControls, { ...mountOptions, props: { lineNumbers: [1] } }).text()).toBe("");
  });

  it("checks only on click and renders the answer as plain text", async () => {
    const check = vi.spyOn(webApi, "checkReleaseRisk").mockResolvedValue({
      risk: answer({ required_action: "<img src=x> Back up first.", partial: true }), usage,
    });
    const wrapper = mountRow(note(1, risk(), { breaking: true, breaking_reasons: ["Breaking heading"] }));
    expect(check).not.toHaveBeenCalled();
    await wrapper.find('button[aria-label="Check risk for app"]').trigger("click");
    await flushPromises();
    expect(check).toHaveBeenCalledExactlyOnceWith("key-a", "csrf");
    expect(wrapper.text()).toContain("AI risk: high (partial notes)");
    expect(wrapper.text()).toContain("Before updating: <img src=x> Back up first.");
    expect(wrapper.find("img").exists()).toBe(false);
    expect(wrapper.find('button[aria-label="Check risk for app"]').exists()).toBe(false);
    await wrapper.find("button").trigger("click");
    expect(wrapper.find(".release-panel").text()).toContain("Drops the old database.");
    expect(wrapper.find(".release-panel").text()).toContain("Some of this update's notes could not be read.");
  });

  it("says which releases were read", async () => {
    const skipped = {
      release_tag: "1.9.0", title: "", published_at: "", url: "", body: "Fixes.",
      body_omitted: false, breaking: false, security_signal: false,
    };
    const panelText = async (info: ReleaseRiskInfo, included: typeof skipped[]) => {
      const wrapper = mountRow(note(1, info, { included_releases: included }));
      await wrapper.find("button").trigger("click");
      return wrapper.find(".release-panel").text();
    };
    expect(await panelText(answer(), [])).toContain("read this release only, not any you skip.");
    expect(await panelText(answer(), [skipped])).toContain("read all 2 releases.");
    expect(await panelText(answer({ partial: true }), [skipped])).toContain("read what WUDup has from 2 releases.");
  });

  it("keeps the existing breaking warning when the answer is low", async () => {
    const wrapper = mountRow(note(1, answer({ level: "low" }), { breaking: true, breaking_reasons: ["Breaking heading"] }));
    await wrapper.find("button").trigger("click");
    const panel = wrapper.find(".release-panel").text();
    expect(panel).toContain("Possible breaking change");
    expect(panel).toContain("Breaking heading");
    expect(panel).toContain("AI risk: low");
  });

  it("drops an answer when the notes change", async () => {
    vi.spyOn(webApi, "checkReleaseRisk").mockResolvedValue({ risk: answer(), usage });
    const wrapper = mountRow(note(1, risk()));
    await useReleaseRiskStore().check("key-a");
    await flushPromises();
    expect(wrapper.text()).toContain("AI risk: high");
    await wrapper.setProps({ releaseNote: note(1, risk({ key: "key-b" })) });
    expect(wrapper.text()).not.toContain("AI risk");
    expect(wrapper.text()).toContain("Check risk");
  });

  it("shows a failure and lets the operator retry", async () => {
    vi.spyOn(webApi, "checkReleaseRisk").mockRejectedValue(new ApiError(502, "Claude is out of credit."));
    const wrapper = mountRow(note(1, risk()));
    await wrapper.find('button[aria-label="Check risk for app"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[role="alert"]').text()).toContain("Claude is out of credit.");
    expect(wrapper.find('button[aria-label="Check risk for app"]').attributes("disabled")).toBeUndefined();
  });

  it.each([[502, "4 of 200", 1], [429, "4 of 200", 1], [409, "3 of 200", 0]])(
    "shows whether a failed check counted (HTTP %i)", async (status, shown, reloads) => {
      vi.spyOn(webApi, "checkReleaseRisk").mockRejectedValue(new ApiError(status, "No."));
      const reload = vi.spyOn(webApi, "releaseNotes").mockResolvedValue({
        ...releaseNotesResponse([]), risk_usage: { ...usage, calls: 4 },
      });
      useUpdatesStore().releaseNotes = { ...releaseNotesResponse([note(1, risk())]), risk_usage: usage };
      const wrapper = mount(PendingRiskCheckControls, { ...mountOptions, props: { lineNumbers: [1] } });
      await useReleaseRiskStore().check("key-a");
      await flushPromises();
      expect(wrapper.text()).toContain(shown);
      expect(reload).toHaveBeenCalledTimes(reloads);
    },
  );

  it("keeps the newest totals when responses arrive out of order", async () => {
    const at = (calls: number) => ({ ...usage, calls, revision: calls * 2 });
    const finish: Record<string, (calls: number) => void> = {};
    vi.spyOn(webApi, "checkReleaseRisk").mockImplementation((key) => new Promise((resolve) => {
      finish[key] = (calls) => resolve({ risk: answer({ key }), usage: at(calls) });
    }));
    const store = useReleaseRiskStore();
    const updates = useUpdatesStore();
    const checks = [store.check("key-a"), store.check("key-b")];
    await flushPromises();
    finish["key-b"]!(5);
    await flushPromises();
    finish["key-a"]!(4);
    await Promise.all(checks);
    expect(store.usage?.calls).toBe(5);
    updates.releaseNotes = { ...releaseNotesResponse([]), risk_usage: at(3) };
    await flushPromises();
    expect(store.usage?.calls).toBe(5);
    updates.releaseNotes = { ...releaseNotesResponse([]), risk_usage: at(6) };
    await flushPromises();
    expect(store.usage?.calls).toBe(6);
    updates.releaseNotes = { ...releaseNotesResponse([]), risk_usage: null };
    await flushPromises();
    expect(store.usage).toBeNull();
    // Hidden, not forgotten: older totals still cannot come back.
    updates.releaseNotes = { ...releaseNotesResponse([]), risk_usage: at(4) };
    await flushPromises();
    expect(store.usage?.calls).toBe(6);
  });

  it("clears an error once refreshed notes have the answer", async () => {
    vi.spyOn(webApi, "checkReleaseRisk").mockRejectedValue(new ApiError(409, "Already being checked."));
    const store = useReleaseRiskStore();
    await store.check("key-a");
    await store.check("key-b");
    useUpdatesStore().releaseNotes = releaseNotesResponse([note(1, answer()), note(2, risk({ key: "key-b" }))]);
    await flushPromises();
    expect(store.errorFor("key-a")).toBe("");
    expect(store.errorFor("key-b")).toBe("Already being checked.");
  });

  it("announces the answer and keeps keyboard focus on it", async () => {
    vi.spyOn(webApi, "checkReleaseRisk").mockResolvedValue({
      risk: answer({ required_action: "Back up first." }), usage,
    });
    const wrapper = mount(PendingReleaseNotes, {
      ...mountOptions, attachTo: document.body,
      props: { releaseNote: note(1, risk()), candidateLabel: "app", candidateTag: "2.0.0" },
    });
    expect(wrapper.find("output.sr-only").text()).toBe("");
    const button = wrapper.find<HTMLButtonElement>('button[aria-label="Check risk for app"]');
    button.element.focus();
    await button.trigger("click");
    await flushPromises();
    expect(wrapper.find("output.sr-only").text()).toBe("AI risk for app: high. Before updating: Back up first.");
    expect(document.activeElement?.textContent).toContain("AI risk: high");
    wrapper.unmount();
  });

  it("disables checks in read-only mode", () => {
    useAuthStore().session = authSession({ mutations_enabled: false });
    const button = mountRow(note(1, risk())).find('button[aria-label="Check risk for app"]');
    expect(button.attributes("disabled")).toBeDefined();
  });

  it("checks each distinct visible release once and shows usage", async () => {
    const check = vi.spyOn(webApi, "checkReleaseRisk").mockImplementation(async (key) => ({
      risk: answer({ key }), usage: { ...usage, calls: 5 },
    }));
    useUpdatesStore().releaseNotes = {
      ...releaseNotesResponse([
        note(1, risk()), note(2, risk()), note(3, risk({ key: "key-b" })),
        note(4, answer({ key: "key-c" })), note(5, risk({ key: "hidden" })),
      ]),
      risk_usage: usage,
    };
    const wrapper = mount(PendingRiskCheckControls, { ...mountOptions, props: { lineNumbers: [1, 2, 3, 4] } });
    expect(wrapper.text()).toContain("3 of 200 risk checks this month · 4,500 tokens");
    expect(wrapper.find("button").text()).toBe("Check risk (2)");
    await wrapper.find("button").trigger("click");
    await flushPromises();
    expect(check.mock.calls.map(([key]) => key)).toEqual(["key-a", "key-b"]);
    expect(wrapper.text()).toContain("5 of 200");
    expect(wrapper.find("button").exists()).toBe(false);
  });

  it.each([[429, 1], [403, 1], [502, 2]])("stops a bulk check on HTTP %i after %i calls", async (status, calls) => {
    const check = vi.spyOn(webApi, "checkReleaseRisk").mockRejectedValue(new ApiError(status, "No."));
    useUpdatesStore().releaseNotes = releaseNotesResponse(
      ["a", "b", "c", "d"].map((key, index) => note(index + 1, risk({ key }))),
    );
    await useReleaseRiskStore().checkAll([1, 2, 3, 4]);
    expect(check).toHaveBeenCalledTimes(calls);
  });
});
