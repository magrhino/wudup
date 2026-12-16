import {
  defineComponent,
  h,
  nextTick,
  onMounted,
  onUpdated,
  ref,
  useId,
  type ComponentPublicInstance,
} from "vue";
import { NSelect, type SelectOption } from "naive-ui";

type OptionNode = SelectOption & { type?: string };

/**
 * NSelect with the combobox semantics Naive UI leaves out. Naive puts fallthrough
 * attributes on a wrapper that never takes focus, so a label set there is not
 * announced. This applies `aria-label` and `aria-describedby` to the element that
 * takes focus, and reports the open state and the highlighted option.
 */
const AccessibleSelect = defineComponent({
  name: "AppSelect",
  inheritAttrs: false,
  setup(_, { attrs, slots }) {
    const listboxId = `app-select-${useId()}`;
    const select = ref<ComponentPublicInstance | null>(null);
    const open = ref(false);

    function optionId(option: OptionNode): string {
      return `${listboxId}-${encodeURIComponent(String(option.value))}`;
    }

    // Naive calls this each time an option renders, including when the highlight
    // moves, so it is also the cue to report the highlighted option.
    function optionProps(option: OptionNode): Record<string, unknown> {
      void syncAfterRender();
      if (option.type === "group") {
        return { role: "presentation" };
      }
      const value = attrs.value;
      return {
        id: optionId(option),
        role: "option",
        "aria-selected": Array.isArray(value)
          ? value.includes(option.value)
          : value === option.value,
        "aria-disabled": option.disabled ? "true" : undefined,
      };
    }

    function syncControl(): void {
      const root = select.value?.$el as HTMLElement | undefined;
      const trigger = root?.querySelector?.<HTMLElement>(
        ".n-base-selection-label, .n-base-selection-tags",
      );
      if (!trigger) {
        return;
      }
      // A filterable select moves focus into its text input while it is open.
      const input = trigger.querySelector<HTMLElement>(
        ".n-base-selection-input:not([readonly]), .n-base-selection-input-tag__input",
      );
      const typing = input !== null && document.activeElement === input;
      const control = typing ? input : trigger;
      const inactive = typing ? trigger : input;
      const highlighted = open.value
        ? document
            .getElementById(listboxId)
            ?.querySelector(".n-base-select-option--pending")
        : null;

      setAttributes(control, {
        role: "combobox",
        "aria-label": attrs["aria-label"] as string | undefined,
        "aria-describedby": attrs["aria-describedby"] as string | undefined,
        "aria-haspopup": "listbox",
        "aria-expanded": open.value,
        "aria-controls": open.value ? listboxId : undefined,
        "aria-activedescendant": highlighted?.id || undefined,
        "aria-disabled": trigger.closest(".n-base-selection--disabled")
          ? "true"
          : undefined,
      });
      if (inactive) {
        for (const name of CONTROL_ATTRIBUTES) {
          inactive.removeAttribute(name);
        }
      }
      hideIdleLoadingLabel(trigger);
    }

    let syncQueued = false;
    async function syncAfterRender(): Promise<void> {
      if (syncQueued) {
        return;
      }
      syncQueued = true;
      await nextTick();
      syncQueued = false;
      syncControl();
    }

    onMounted(syncControl);
    onUpdated(syncControl);

    return () => {
      const {
        "aria-label": label,
        "aria-describedby": _describedBy,
        ...selectAttrs
      } = attrs;
      return h(
        NSelect,
        {
          ...selectAttrs,
          ref: select,
          nodeProps: optionProps,
          menuProps: {
            id: listboxId,
            role: "listbox",
            "aria-label": label,
            "aria-multiselectable": isSet(attrs.multiple) ? "true" : undefined,
          },
          "onUpdate:show": (show: boolean) => {
            open.value = show;
            void syncAfterRender();
          },
          onFocusin: syncAfterRender,
          onFocusout: syncAfterRender,
        } as Record<string, unknown>,
        slots,
      );
    };
  },
});

const CONTROL_ATTRIBUTES = [
  "role",
  "aria-label",
  "aria-describedby",
  "aria-haspopup",
  "aria-expanded",
  "aria-controls",
  "aria-activedescendant",
  "aria-disabled",
];

function isSet(flag: unknown): boolean {
  return flag !== undefined && flag !== false;
}

function setAttributes(
  element: HTMLElement,
  attributes: Record<string, string | boolean | undefined>,
): void {
  for (const [name, value] of Object.entries(attributes)) {
    if (value === undefined) {
      element.removeAttribute(name);
    } else {
      element.setAttribute(name, String(value));
    }
  }
}

// Naive keeps a "loading" label on the arrow even when nothing is loading.
function hideIdleLoadingLabel(trigger: HTMLElement): void {
  const indicator = trigger.querySelector<HTMLElement>(
    ".n-base-loading[aria-label='loading']",
  );
  if (!indicator) {
    return;
  }
  if (indicator.querySelector(".n-base-loading__placeholder")) {
    indicator.setAttribute("aria-hidden", "true");
  } else {
    indicator.removeAttribute("aria-hidden");
  }
}

// Same props and events as NSelect, so templates keep full type checking.
export const AppSelect = AccessibleSelect as unknown as typeof NSelect;
