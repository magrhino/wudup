import { createPinia, setActivePinia } from "pinia";
import { flushPromises } from "@vue/test-utils";
import { beforeEach, describe, expect, it } from "vitest";

import { applyJobResponse, pendingResponse } from "./helpers/fixtures";
import { mockPendingLifecycle, mountPendingView, setupStores } from "./helpers/viewSecurity";

function mountWithJob(status: "running" | "success") {
  const { pinia, settings, updates } = setupStores(true);
  updates.pending = pendingResponse();
  mockPendingLifecycle(settings, updates);
  updates.setApplyJob(applyJobResponse({ status }));
  const wrapper = mountPendingView(pinia);
  const dismiss = () =>
    wrapper.find(".apply-job-panel").findAll("button").find((button) => button.text() === "Dismiss");
  return { updates, wrapper, dismiss };
}

describe("dismissing the apply job panel", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("removes a finished job from Pending", async () => {
    const { updates, wrapper, dismiss } = mountWithJob("success");
    await flushPromises();

    await dismiss()!.trigger("click");

    expect(wrapper.find(".apply-job-panel").exists()).toBe(false);
    expect(updates.applyJob).toBeNull();
  });

  it("cannot dismiss a running job", async () => {
    const { wrapper, dismiss } = mountWithJob("running");
    await flushPromises();

    expect(wrapper.find(".apply-job-panel").exists()).toBe(true);
    expect(dismiss()).toBeUndefined();
  });
});
