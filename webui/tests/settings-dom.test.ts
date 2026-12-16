import { afterEach, describe, expect, it, vi } from "vitest";

import { scrollToElementId } from "../src/views/settings/settingsDom";

describe("settings DOM helpers", () => {
  afterEach(() => {
    document.body.replaceChildren();
  });

  it("moves focus to the destination heading after scrolling", () => {
    const target = document.createElement("section");
    target.id = "settings-preferences";
    target.innerHTML = "<h2>Preferences</h2>";
    target.scrollIntoView = vi.fn();
    document.body.append(target);

    scrollToElementId(target.id);

    const heading = target.querySelector("h2")!;
    expect(target.scrollIntoView).toHaveBeenCalledWith({
      behavior: "smooth",
      block: "start",
    });
    expect(heading.tabIndex).toBe(-1);
    expect(document.activeElement).toBe(heading);
  });
});
