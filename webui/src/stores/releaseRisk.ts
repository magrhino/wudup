import { computed, ref, watch } from "vue";
import { defineStore } from "pinia";

import {
  ApiError,
  type ReleaseNoteInfo,
  type ReleaseRiskInfo,
  type ReleaseRiskUsage,
  webApi,
} from "../api/client";
import { readOnlyMessage } from "../utils/readOnly";
import { useAuthStore } from "./auth";
import { errorMessage } from "./storeState";
import { useUpdatesStore } from "./updates";

// Statuses that every remaining check would also get: turned off, or limit used up.
const STOP_STATUSES = new Set([403, 429]);
// Refused by WUDup before anything was sent. 429 is not here: it means the totals shown
// may be behind, for example after checks in another tab.
const NOT_SENT_STATUSES = new Set([403, 409]);

// Responses can arrive out of order, so the server's revision decides.
function newerUsage(
  current: ReleaseRiskUsage | null | undefined,
  next: ReleaseRiskUsage | null | undefined,
): ReleaseRiskUsage | null {
  if (!current || !next) return next ?? current ?? null;
  return next.revision >= current.revision ? next : current;
}

// Release risk checks, started only by the operator. Keys identify the exact notes
// and model, so an answer kept here can never describe notes that changed.
export const useReleaseRiskStore = defineStore("releaseRisk", () => {
  const updates = useUpdatesStore();
  const auth = useAuthStore();
  const answers = ref<Record<string, ReleaseRiskInfo>>({});
  const errors = ref<Record<string, string>>({});
  const checking = ref<Record<string, true>>({});
  const checkingAll = ref(false);
  const latestUsage = ref<ReleaseRiskUsage | null>(null);
  // Notes without totals carry no risk either: checks are off or could not be read.
  const usage = computed(() => updates.releaseNotes && !updates.releaseNotes.risk_usage
    ? null
    : newerUsage(updates.releaseNotes?.risk_usage, latestUsage.value));
  const disabledMessage = computed(() =>
    auth.session?.mutations_enabled === false ? readOnlyMessage("check risk") : "",
  );

  watch(() => updates.releaseNotes, (notes) => {
    latestUsage.value = newerUsage(latestUsage.value, notes?.risk_usage);
    // Another tab can answer what failed here.
    for (const { risk } of notes?.items ?? []) {
      if (risk?.status === "ready") delete errors.value[risk.key];
    }
  });

  function riskFor(note: ReleaseNoteInfo | null): ReleaseRiskInfo | null {
    return note?.risk ? answers.value[note.risk.key] ?? note.risk : null;
  }

  function uncheckedKeys(lineNumbers: number[]): string[] {
    const lines = new Set(lineNumbers);
    const keys = (updates.releaseNotes?.items ?? [])
      .filter((note) => lines.has(note.line_no) && riskFor(note)?.status === "not_checked")
      .map((note) => note.risk?.key ?? "");
    return [...new Set(keys)];
  }

  // Resolves to the failure, or null when the notes now have an answer.
  async function check(key: string): Promise<unknown> {
    if (!key || checking.value[key]) return null;
    checking.value[key] = true;
    delete errors.value[key];
    try {
      const response = await webApi.checkReleaseRisk(key, await auth.ensureCsrf());
      answers.value[key] = response.risk;
      latestUsage.value = newerUsage(latestUsage.value, response.usage);
      return null;
    } catch (caughtError) {
      errors.value[key] = errorMessage(caughtError);
      if (!(caughtError instanceof ApiError && NOT_SENT_STATUSES.has(caughtError.status))) {
        await refreshUsage();
      }
      return caughtError;
    } finally {
      delete checking.value[key];
    }
  }

  // A failed check can still count, and its error carries no totals.
  async function refreshUsage(): Promise<void> {
    try {
      latestUsage.value = newerUsage(latestUsage.value, (await webApi.releaseNotes()).risk_usage);
    } catch {
      // Keep the last totals: the failure already shown matters more.
    }
  }

  // One at a time; stops early instead of repeating a failure that affects every check.
  async function checkAll(lineNumbers: number[]): Promise<void> {
    if (checkingAll.value) return;
    checkingAll.value = true;
    let failuresInARow = 0;
    try {
      for (const key of uncheckedKeys(lineNumbers)) {
        const failure = await check(key);
        failuresInARow = failure ? failuresInARow + 1 : 0;
        if (failuresInARow === 2) return;
        if (failure instanceof ApiError && STOP_STATUSES.has(failure.status)) return;
      }
    } finally {
      checkingAll.value = false;
    }
  }

  return {
    usage,
    disabledMessage,
    checkingAll,
    riskFor,
    uncheckedKeys,
    isChecking: (key: string) => Boolean(checking.value[key]),
    errorFor: (key: string) => errors.value[key] ?? "",
    check,
    checkAll,
  };
});
