import { flushPromises } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";

import SettingsReleaseRiskSection from "../src/views/settings/SettingsReleaseRiskSection.vue";
import type { ManagedSettingEntry } from "../src/api/types";
import { settingsResponse } from "./helpers/fixtures";
import { mountWithApp } from "./helpers/mount";
import { setupStores } from "./helpers/viewSecurity";

const KEY = "sk-ant-test-0123456789abcdef";

function managed(overrides: Record<string, Partial<ManagedSettingEntry>> = {}) {
  return settingsResponse().managed.map((entry) => ({
    ...entry,
    ...overrides[entry.key.replace("release_risk_", "")],
  }));
}

function mountSection(overrides: Record<string, Partial<ManagedSettingEntry>> = {}, mutations = true) {
  const { pinia, settings } = setupStores(mutations);
  settings.settings = settingsResponse({ managed: managed(overrides) });
  const update = vi.spyOn(settings, "updateManagedSettings");
  const wrapper = mountWithApp(SettingsReleaseRiskSection, { pinia, props: { compact: false } });
  return { settings, update, wrapper };
}

const input = (wrapper: ReturnType<typeof mountSection>["wrapper"], label: string) =>
  wrapper.find(`input[aria-label="${label}"]`);

function buttonByText(wrapper: ReturnType<typeof mountSection>["wrapper"], text: string) {
  const found = wrapper.findAll("button").find((button) => button.text().includes(text));
  if (!found) throw new Error(`No button named ${text}`);
  return found;
}

describe("AI risk check settings", () => {
  it("saves only what changed and empties the key field", async () => {
    const { settings, update, wrapper } = mountSection();
    update.mockImplementation(async () => {
      const after = managed({ api_key: { configured: true, source: "configured" }, monthly_calls: { value: "50" } });
      settings.settings = settingsResponse({ managed: after });
      return { managed: after, audit_run_id: 12 };
    });
    expect(buttonByText(wrapper, "Save AI settings").attributes("disabled")).toBeDefined();

    await input(wrapper, "Claude API key").setValue(` ${KEY} `);
    await input(wrapper, "Risk checks per month").setValue("50");
    await buttonByText(wrapper, "Save AI settings").trigger("click");
    await flushPromises();

    expect(update).toHaveBeenCalledExactlyOnceWith({
      release_risk_api_key: KEY, release_risk_monthly_calls: "50",
    });
    expect((input(wrapper, "Claude API key").element as HTMLInputElement).value).toBe("");
    expect(input(wrapper, "Claude API key").attributes("type")).toBe("password");
    expect(wrapper.text()).toContain("Configured");
    expect(wrapper.text()).toContain("Audit run #12");
    expect(wrapper.html()).not.toContain(KEY);
  });

  it("saves the switch and model, and Reset puts every field back", async () => {
    const { update, wrapper } = mountSection();
    update.mockResolvedValue({ managed: managed(), audit_run_id: 15 });
    const enabled = wrapper.find('input[aria-label="AI risk checks"]');
    const value = (label: string) => (input(wrapper, label).element as HTMLInputElement).value;

    await enabled.setValue(true);
    await input(wrapper, "Claude API key").setValue(KEY);
    await input(wrapper, "Claude model").setValue("claude-sonnet-5-6");
    await input(wrapper, "Risk checks per month").setValue("5");
    await buttonByText(wrapper, "Reset").trigger("click");
    expect((enabled.element as HTMLInputElement).checked).toBe(false);
    expect([value("Claude API key"), value("Claude model"), value("Risk checks per month")])
      .toEqual(["", "claude-haiku-5-5", "200"]);
    expect(wrapper.text()).toContain("No unsaved changes");

    await enabled.setValue(true);
    await input(wrapper, "Claude model").setValue("claude-sonnet-5-6");
    await buttonByText(wrapper, "Save AI settings").trigger("click");
    expect(update).toHaveBeenCalledExactlyOnceWith({
      release_risk_enabled: "true", release_risk_model: "claude-sonnet-5-6",
    });
  });

  it("keeps unsaved edits when another section saves", async () => {
    const { settings, wrapper } = mountSection();
    const value = (label: string) => (input(wrapper, label).element as HTMLInputElement).value;
    await input(wrapper, "Claude API key").setValue(KEY);
    await input(wrapper, "Claude model").setValue("claude-sonnet-5-6");

    settings.settings = settingsResponse({ managed: managed({ monthly_calls: { value: "50" } }) });
    await flushPromises();

    expect([value("Claude API key"), value("Claude model"), value("Risk checks per month")])
      .toEqual([KEY, "claude-sonnet-5-6", "50"]);
  });

  it("fills the fields when settings arrive after the page", async () => {
    const { pinia, settings } = setupStores(true);
    settings.settings = null;
    const wrapper = mountWithApp(SettingsReleaseRiskSection, { pinia, props: { compact: false } });
    settings.settings = settingsResponse({ managed: managed() });
    await flushPromises();

    expect((input(wrapper, "Claude model").element as HTMLInputElement).value).toBe("claude-haiku-5-5");
    expect(wrapper.text()).toContain("No unsaved changes");
  });

  it("clears a saved key only when saved", async () => {
    const { update, wrapper } = mountSection({ api_key: { configured: true, clearable: true } });
    update.mockResolvedValue({ managed: managed(), audit_run_id: 13 });

    await buttonByText(wrapper, "Clear key").trigger("click");
    expect(update).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("will be removed when you save");
    await buttonByText(wrapper, "Save AI settings").trigger("click");

    expect(update).toHaveBeenCalledExactlyOnceWith({ release_risk_api_key: "" });
  });

  it("locks what the environment sets and leaves the rest editable", () => {
    const reason = "WUD_ANTHROPIC_API_KEY_FILE is configured in the server environment.";
    const { wrapper } = mountSection({
      api_key: { configured: true, editable: false, disabled_reason: reason },
    });

    expect(wrapper.text()).toContain(reason);
    expect(input(wrapper, "Claude API key").attributes("disabled")).toBeDefined();
    expect(buttonByText(wrapper, "Clear key").attributes("disabled")).toBeDefined();
    expect(input(wrapper, "Claude model").attributes("disabled")).toBeUndefined();
  });

  it("can remove an unused saved key while the environment sets the key", async () => {
    const { update, wrapper } = mountSection({
      api_key: { configured: true, editable: false, clearable: true, notice: "A key saved here earlier is still stored." },
    });
    update.mockResolvedValue({ managed: managed(), audit_run_id: 14 });
    expect(wrapper.text()).toContain("still stored");

    await buttonByText(wrapper, "Clear key").trigger("click");
    await buttonByText(wrapper, "Save AI settings").trigger("click");

    expect(update).toHaveBeenCalledExactlyOnceWith({ release_risk_api_key: "" });
  });

  it("shows what to do about a lost key and keeps input after an error", async () => {
    const notice = "The saved Claude API key is missing. Enter the key again.";
    const { update, wrapper } = mountSection({ api_key: { notice } });
    update.mockRejectedValue(new Error("Enter a Claude model ID."));
    expect(wrapper.text()).toContain(notice);

    await input(wrapper, "Claude model").setValue("other");
    await buttonByText(wrapper, "Save AI settings").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("Enter a Claude model ID.");
    expect((input(wrapper, "Claude model").element as HTMLInputElement).value).toBe("other");
  });

  it("is read-only when changes are turned off", () => {
    const { wrapper } = mountSection({}, false);

    for (const label of ["Claude API key", "Claude model", "Risk checks per month"]) {
      expect(input(wrapper, label).attributes("disabled")).toBeDefined();
    }
    expect(buttonByText(wrapper, "Save AI settings").attributes("disabled")).toBeDefined();
  });
});
