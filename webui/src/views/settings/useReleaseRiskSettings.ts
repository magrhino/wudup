import { computed, ref, watch, type Ref } from "vue";

import { useSettingsStore } from "../../stores/settings";
import { useSettingsSafety } from "./useSettingsSafety";

export function useReleaseRiskSettings() {
  const settings = useSettingsStore();
  const { preferencesDisabledReason } = useSettingsSafety();

  const managedEntries = computed(() => settings.settings?.managed ?? []);
  const entryFor = (key: string) =>
    computed(() => managedEntries.value.find((entry) => entry.key === `release_risk_${key}`));
  const enabledEntry = entryFor("enabled");
  const apiKeyEntry = entryFor("api_key");
  const modelEntry = entryFor("model");
  const monthlyCallsEntry = entryFor("monthly_calls");

  const enabledValue = ref(false);
  // Write-only: the server never sends the saved key back.
  const apiKeyValue = ref("");
  const apiKeyClearRequested = ref(false);
  const modelValue = ref("");
  const monthlyCallsValue = ref("");
  const message = ref("");
  const errorText = ref("");

  const controlsDisabled = computed(
    () => settings.loading || preferencesDisabledReason.value !== "",
  );
  const apiKeyConfigured = computed(() => apiKeyEntry.value?.configured === true);

  // Only what changed, so a setting locked by the environment is never sent.
  const changes = computed(() => {
    const values: Record<string, string> = {};
    const enabled = enabledValue.value ? "true" : "false";
    if (enabledEntry.value?.editable && enabled !== enabledEntry.value.value) {
      values.release_risk_enabled = enabled;
    }
    const key = apiKeyValue.value.trim();
    if (key && apiKeyEntry.value?.editable) {
      values.release_risk_api_key = key;
    } else if (apiKeyClearRequested.value && apiKeyEntry.value?.clearable) {
      values.release_risk_api_key = "";
    }
    const model = modelValue.value.trim();
    if (modelEntry.value?.editable && model !== modelEntry.value.value) {
      values.release_risk_model = model;
    }
    const monthlyCalls = monthlyCallsValue.value.trim();
    if (monthlyCallsEntry.value?.editable && monthlyCalls !== monthlyCallsEntry.value.value) {
      values.release_risk_monthly_calls = monthlyCalls;
    }
    return values;
  });
  const dirty = computed(() => Object.keys(changes.value).length > 0);
  const saveDisabled = computed(() => controlsDisabled.value || !dirty.value);

  const savedEnabled = computed(() => enabledEntry.value?.value === "true");
  const savedModel = computed(() => modelEntry.value?.value ?? "");
  const savedMonthlyCalls = computed(() => monthlyCallsEntry.value?.value ?? "");

  function hydrate(): void {
    enabledValue.value = savedEnabled.value;
    modelValue.value = savedModel.value;
    monthlyCallsValue.value = savedMonthlyCalls.value;
    apiKeyValue.value = "";
    apiKeyClearRequested.value = false;
  }

  function reset(): void {
    hydrate();
    message.value = "";
    errorText.value = "";
  }

  function clearApiKey(): void {
    apiKeyValue.value = "";
    apiKeyClearRequested.value = true;
    message.value = "";
    errorText.value = "";
  }

  async function save(): Promise<void> {
    if (saveDisabled.value) return;
    message.value = "";
    errorText.value = "";
    try {
      const response = await settings.updateManagedSettings(changes.value);
      message.value = `AI risk check settings saved. Audit run #${response.audit_run_id}.`;
      hydrate();
    } catch (error_) {
      errorText.value =
        error_ instanceof Error ? error_.message : "AI risk check settings could not be saved";
    }
  }

  // Saving another section reloads every setting, so keep the fields edited here.
  function follow<T>(field: Ref<T>, saved: Ref<T>): void {
    watch(saved, (value, previous) => {
      if (field.value === previous) field.value = value;
    });
  }

  hydrate();
  follow(enabledValue, savedEnabled);
  follow(modelValue, savedModel);
  follow(monthlyCallsValue, savedMonthlyCalls);
  watch(apiKeyValue, (value) => {
    if (value.trim()) apiKeyClearRequested.value = false;
  });

  return {
    settings,
    enabledEntry,
    apiKeyEntry,
    modelEntry,
    monthlyCallsEntry,
    enabledValue,
    apiKeyValue,
    apiKeyClearRequested,
    modelValue,
    monthlyCallsValue,
    message,
    errorText,
    controlsDisabled,
    apiKeyConfigured,
    dirty,
    saveDisabled,
    reset,
    clearApiKey,
    save,
  };
}
