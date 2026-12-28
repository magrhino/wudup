<script setup lang="ts">
import { RotateCcw, Save, Sparkles, Trash2 } from "@lucide/vue";
import { NAlert, NButton, NFlex, NInput, NSwitch } from "naive-ui";

import { managedSourceLabel } from "./settingsDisplay";
import { useReleaseRiskSettings } from "./useReleaseRiskSettings";

defineProps<{
  compact: boolean;
}>();

const {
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
} = useReleaseRiskSettings();
</script>

<template>
  <div id="settings-ai-risk" class="settings-zone">
    <div class="settings-zone-heading">
      <div>
        <h2>AI risk checks</h2>
      </div>
    </div>

    <section class="section-panel">
      <div class="section-heading">
        <div class="section-heading-main">
          <p class="eyebrow">Optional</p>
          <h2>Release risk checks</h2>
          <p class="section-copy">
            Ask Claude how risky an update looks. Sends its release notes to Anthropic, only when you select Check risk.
          </p>
        </div>
        <Sparkles :size="20" class="section-heading-icon" />
      </div>
      <n-alert v-if="message" type="success" :show-icon="false" class="settings-action-alert">
        {{ message }}
      </n-alert>
      <n-alert v-if="errorText" type="error" :show-icon="false" class="settings-action-alert">
        {{ errorText }}
      </n-alert>
      <div class="settings-preference-list">
        <div class="settings-preference-row">
          <div>
            <strong class="wrap-anywhere">Checks</strong>
            <span class="wrap-anywhere">Source: {{ managedSourceLabel(enabledEntry) }}</span>
          </div>
          <div class="settings-preference-controls">
            <n-switch
              v-model:value="enabledValue"
              :disabled="controlsDisabled || !enabledEntry?.editable"
              aria-label="AI risk checks"
            />
            <n-alert v-if="enabledEntry?.disabled_reason" type="info" :show-icon="false" class="settings-action-alert">
              {{ enabledEntry.disabled_reason }}
            </n-alert>
          </div>
        </div>
        <div class="settings-preference-row">
          <div>
            <strong class="wrap-anywhere">Claude API key</strong>
            <span class="wrap-anywhere">{{ apiKeyConfigured ? "Configured" : "Not configured" }}. Source: {{ managedSourceLabel(apiKeyEntry) }}</span>
          </div>
          <div class="settings-preference-controls settings-textarea-controls">
            <n-input
              v-model:value="apiKeyValue"
              type="password"
              show-password-on="click"
              :disabled="controlsDisabled || !apiKeyEntry?.editable"
              :placeholder="apiKeyConfigured ? 'Enter a new key to replace it' : 'sk-ant-...'"
              :input-props="{ 'aria-label': 'Claude API key', autocomplete: 'off' }"
            />
            <n-flex :justify="compact ? 'flex-start' : 'flex-end'" class="settings-button-group">
              <n-button
                size="small"
                :disabled="controlsDisabled || !apiKeyEntry?.clearable"
                @click="clearApiKey"
              >
                <template #icon>
                  <Trash2 :size="16" />
                </template>
                Clear key
              </n-button>
            </n-flex>
            <n-alert v-if="apiKeyClearRequested" type="warning" :show-icon="false" class="settings-action-alert">
              The saved key will be removed when you save.
            </n-alert>
            <n-alert v-else-if="apiKeyEntry?.notice" type="warning" :show-icon="false" class="settings-action-alert">
              {{ apiKeyEntry.notice }}
            </n-alert>
            <n-alert v-if="apiKeyEntry?.disabled_reason" type="info" :show-icon="false" class="settings-action-alert">
              {{ apiKeyEntry.disabled_reason }}
            </n-alert>
          </div>
        </div>
        <div class="settings-preference-row">
          <div>
            <strong class="wrap-anywhere">Checks per month</strong>
            <span class="wrap-anywhere">Source: {{ managedSourceLabel(monthlyCallsEntry) }}</span>
          </div>
          <div class="settings-preference-controls">
            <n-input
              v-model:value="monthlyCallsValue"
              :disabled="controlsDisabled || !monthlyCallsEntry?.editable"
              :input-props="{ 'aria-label': 'Risk checks per month', inputmode: 'numeric' }"
            />
            <n-alert v-if="monthlyCallsEntry?.disabled_reason" type="info" :show-icon="false" class="settings-action-alert">
              {{ monthlyCallsEntry.disabled_reason }}
            </n-alert>
          </div>
        </div>
        <div class="settings-preference-row">
          <div>
            <strong class="wrap-anywhere">Model</strong>
            <span class="wrap-anywhere">Source: {{ managedSourceLabel(modelEntry) }}</span>
          </div>
          <div class="settings-preference-controls">
            <n-input
              v-model:value="modelValue"
              :disabled="controlsDisabled || !modelEntry?.editable"
              :input-props="{ 'aria-label': 'Claude model' }"
            />
            <n-alert v-if="modelEntry?.disabled_reason" type="info" :show-icon="false" class="settings-action-alert">
              {{ modelEntry.disabled_reason }}
            </n-alert>
          </div>
        </div>
      </div>
      <div class="settings-action-row">
        <div>
          <span>{{ dirty ? "Unsaved changes" : "No unsaved changes" }}</span>
        </div>
        <n-flex class="settings-button-group" :size="8">
          <n-button size="small" :disabled="controlsDisabled || !dirty" @click="reset">
            <template #icon>
              <RotateCcw :size="16" />
            </template>
            Reset
          </n-button>
          <n-button size="small" type="primary" :disabled="saveDisabled" :loading="settings.loading" @click="save">
            <template #icon>
              <Save :size="16" />
            </template>
            Save AI settings
          </n-button>
        </n-flex>
      </div>
    </section>
  </div>
</template>

<style scoped>
.settings-zone {
  display: grid;
  gap: 12px;
  scroll-margin-top: 18px;
}

.settings-zone-heading {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  min-width: 0;
}

.settings-zone-heading>div {
  display: grid;
  gap: 3px;
  min-width: 0;
}

.settings-preference-list {
  display: grid;
}

.settings-preference-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(220px, 300px);
  align-items: center;
  gap: 14px;
  padding: 10px 0;
  border-top: 1px solid var(--color-border-subtle);
}

.settings-preference-row:first-child {
  border-top: 0;
}

.settings-preference-row>div {
  display: grid;
  gap: 4px;
  min-width: 0;
}

.settings-preference-row span {
  color: var(--color-muted-text);
  font-size: var(--text-metadata-size);
}

.settings-preference-row>.settings-preference-controls {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}

.settings-preference-row>.settings-textarea-controls {
  align-items: stretch;
  flex-direction: column;
}

.settings-textarea-controls :deep(.n-input) {
  width: 100%;
}

.settings-action-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--color-border-subtle);
}

.settings-action-row>div {
  display: grid;
  gap: 4px;
  min-width: 0;
}

.settings-action-row span {
  color: var(--color-muted-text);
}

.settings-action-alert {
  margin-top: 12px;
}

@media (--wud-compact) {
  .settings-preference-row {
    grid-template-columns: 1fr;
  }

  .settings-zone-heading {
    display: grid;
  }

  .settings-action-row {
    display: grid;
    align-items: start;
  }

  .settings-action-row :deep(.n-button),
  .settings-button-group :deep(.n-button) {
    justify-self: start;
    min-width: var(--size-touch-target);
    min-height: var(--size-touch-target);
  }

  .settings-preference-row>.settings-preference-controls {
    justify-content: flex-start;
  }
}
</style>
