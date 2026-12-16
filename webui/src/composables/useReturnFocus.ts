import { nextTick, onScopeDispose } from "vue";

/**
 * Returns focus to the control that opened a dialog. Use it when that control is
 * disabled while the dialog loads: the browser drops focus from a disabled control
 * before the dialog's own focus trap can record where focus came from.
 */
export function useReturnFocus() {
  let origin: HTMLElement | null = null;
  let disposed = false;

  // A request can finish after the operator has left the page. Focus then belongs
  // to the new page, so leave it alone.
  onScopeDispose(() => {
    disposed = true;
    origin = null;
  }, true);

  /** Call this only when the operator opens the dialog, not when it reloads. */
  function rememberFocus(): void {
    const active = document.activeElement;
    origin =
      active instanceof HTMLElement && active !== document.body ? active : null;
  }

  async function returnFocus(): Promise<void> {
    const target = origin;
    origin = null;
    await nextTick();
    if (!target || disposed) {
      return;
    }
    if (target.isConnected) {
      target.focus({ preventScroll: true });
    }
    if (document.activeElement !== target) {
      // The control was removed or is now disabled, so start from the page heading.
      document
        .querySelector<HTMLElement>("main h1")
        ?.focus({ preventScroll: true });
    }
  }

  return { rememberFocus, returnFocus };
}
