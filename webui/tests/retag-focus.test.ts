import { createPinia, setActivePinia } from "pinia";
import { flushPromises, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "../src/stores/auth";
import { useRetagsStore } from "../src/stores/retags";
import RetagsView from "../src/views/RetagsView.vue";
import {
  authSession,
  retagPlanResponse,
  retagTargetsResponse,
} from "./helpers/fixtures";
import { mountWithApp } from "./helpers/mount";

let wrapper: VueWrapper;

function buttonIn(selector: string, text: string): HTMLButtonElement {
  const found = [
    ...document.querySelectorAll<HTMLButtonElement>(`${selector} button`),
  ].find((button) => button.textContent?.includes(text));
  if (!found) {
    throw new Error(`No "${text}" button in ${selector}`);
  }
  return found;
}

// A real click focuses the button first; jsdom's click() does not.
async function press(button: HTMLButtonElement): Promise<void> {
  button.focus();
  button.click();
  await flushPromises();
}

describe("focus around the retag dialogs", () => {
  beforeEach(async () => {
    vi.restoreAllMocks();
    const pinia = createPinia();
    setActivePinia(pinia);
    useAuthStore().session = authSession({ mutations_enabled: true });
    const retags = useRetagsStore();
    retags.retagTargets = retagTargetsResponse();
    vi.spyOn(retags, "loadRetagTargets").mockResolvedValue();
    vi.spyOn(retags, "createRetagPlan").mockImplementation(async () => {
      const plan = retagPlanResponse();
      retags.retagPlan = plan;
      return plan;
    });
    wrapper = mountWithApp(RetagsView, { pinia, attachTo: document.body });
    await flushPromises();
    await wrapper.get('input[value="switch-to-concrete"]').setValue();
    await press(buttonIn("body", "Preview retag changes"));
    expect(wrapper.text()).toContain("Review retag preview");
  });

  afterEach(() => {
    wrapper.unmount();
    document.body.replaceChildren();
  });

  it("returns to the preview button when the preview closes", async () => {
    await press(buttonIn(".preflight-footer", "Close"));

    expect(document.activeElement).toBe(buttonIn("body", "Preview retag changes"));
  });

  it("returns to the preview button when a confirmation opened from it closes", async () => {
    await press(buttonIn(".preflight-footer", "Apply selected retags"));
    await press(buttonIn(".retag-confirm-modal", "Cancel"));

    expect(wrapper.find(".retag-confirm-modal").exists()).toBe(false);
    expect(document.activeElement).toBe(buttonIn("body", "Preview retag changes"));
  });

  it("returns to the apply button when its confirmation closes", async () => {
    await press(buttonIn(".preflight-footer", "Close"));
    const apply = buttonIn("body", "Apply selected retags");
    await press(apply);
    await press(buttonIn(".retag-confirm-modal", "Cancel"));

    expect(document.activeElement).toBe(apply);
  });
});
