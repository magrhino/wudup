import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick } from "vue";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { AppSelect } from "../src/components/AppSelect";

const options = [
  { label: "Manual", value: "manual" },
  { label: "Automatic", value: "auto" },
];

// jsdom has no layout, so render every option instead of a virtual list.
const layoutFree = { virtualScroll: false };

let wrapper: VueWrapper | null = null;

function mountSelect(props: Record<string, unknown> = {}): HTMLElement {
  wrapper = mount(AppSelect, {
    attachTo: document.body,
    attrs: { "aria-label": "Update mode", value: "manual", options, ...layoutFree, ...props },
  } as never);
  return control();
}

function control(): HTMLElement {
  const elements = document.querySelectorAll<HTMLElement>("[role='combobox']");
  expect(elements).toHaveLength(1);
  return elements[0];
}

function highlighted(select: HTMLElement): string | null | undefined {
  const id = select.getAttribute("aria-activedescendant");
  return id ? document.getElementById(id)?.textContent : null;
}

async function settle(): Promise<void> {
  await nextTick();
  await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
  await nextTick();
}

describe("AppSelect", () => {
  beforeEach(() => {
    Element.prototype.scrollTo ??= () => undefined;
  });

  afterEach(() => {
    wrapper?.unmount();
    wrapper = null;
    document.body.replaceChildren();
  });

  it("names the element that takes focus instead of the wrapper", () => {
    const select = mountSelect({ "aria-describedby": "mode-help" });

    expect(select.tabIndex).toBe(0);
    expect(select.getAttribute("aria-label")).toBe("Update mode");
    expect(select.getAttribute("aria-describedby")).toBe("mode-help");
    expect(select.getAttribute("aria-haspopup")).toBe("listbox");
    expect(select.getAttribute("aria-expanded")).toBe("false");
    expect(document.querySelector(".n-select")?.hasAttribute("aria-label")).toBe(
      false,
    );
  });

  it("hides the loading label while nothing is loading", () => {
    const select = mountSelect();

    expect(
      select.querySelector("[aria-label='loading']")?.getAttribute("aria-hidden"),
    ).toBe("true");
  });

  it("reports the open list, the selected option, and the highlighted option", async () => {
    const select = mountSelect();
    select.focus();
    select.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await settle();

    expect(select.getAttribute("aria-expanded")).toBe("true");
    const listbox = document.getElementById(select.getAttribute("aria-controls")!);
    expect(listbox?.getAttribute("role")).toBe("listbox");
    expect(listbox?.getAttribute("aria-label")).toBe("Update mode");
    const rendered = [...listbox!.querySelectorAll("[role='option']")];
    expect(rendered.map((option) => option.getAttribute("aria-selected"))).toEqual([
      "true",
      "false",
    ]);

    expect(highlighted(select)).toContain("Manual");

    select.dispatchEvent(
      new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }),
    );
    await settle();
    expect(highlighted(select)).toContain("Automatic");
  });

  it("moves the name to the text input while a filterable select is typed in", async () => {
    const trigger = mountSelect({ filterable: true });
    trigger.focus();
    trigger.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", bubbles: true }),
    );
    await settle();

    const active = control();
    expect(active.tagName).toBe("INPUT");
    expect(active).toBe(document.activeElement);
    expect(active.getAttribute("aria-label")).toBe("Update mode");
  });

  it("marks group headings and disabled options", async () => {
    const select = mountSelect({
      options: [
        { type: "group", label: "Modes", key: "modes", children: options },
        { label: "Paused", value: "paused", disabled: true },
      ],
    });
    select.focus();
    select.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await settle();

    const listbox = document.getElementById(select.getAttribute("aria-controls")!)!;
    expect(listbox.querySelector("[role='presentation']")?.textContent).toBe("Modes");
    const rendered = [...listbox.querySelectorAll("[role='option']")];
    expect(rendered.map((option) => option.getAttribute("aria-disabled"))).toEqual([
      null,
      null,
      "true",
    ]);
  });

  it("reports every selected option of a multiple select", async () => {
    const select = mountSelect({ multiple: true, value: ["manual", "auto"] });
    select.focus();
    select.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await settle();

    const listbox = document.getElementById(select.getAttribute("aria-controls")!)!;
    expect(listbox.getAttribute("aria-multiselectable")).toBe("true");
    expect(listbox.querySelectorAll("[aria-selected='true']")).toHaveLength(2);
  });

  it("announces the loading label while options load", () => {
    const select = mountSelect({ loading: true });

    expect(
      select.querySelector("[aria-label='loading']")?.hasAttribute("aria-hidden"),
    ).toBe(false);
  });

  it("reports a disabled select", () => {
    expect(mountSelect({ disabled: true }).getAttribute("aria-disabled")).toBe("true");
  });
});
