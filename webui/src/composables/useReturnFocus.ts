import { nextTick } from "vue";

/**
 * Returns focus to the control that opened a dialog. Use it when that control is
 * disabled while the dialog loads: the browser drops focus from a disabled control
 * before the dialog's own focus trap can record where focus came from.
 */
export function useReturnFocus() {
  let origin: HTMLElement | null = null;

  function rememberFocus(): void {
    const active = document.activeElement;
    origin =
      active instanceof HTMLElement && active !== document.body ? active : null;
  }

  async function returnFocus(): Promise<void> {
    const target = origin;
    origin = null;
    await nextTick();
    if (target?.isConnected) {
      target.focus({ preventScroll: true });
    }
  }

  return { rememberFocus, returnFocus };
}
