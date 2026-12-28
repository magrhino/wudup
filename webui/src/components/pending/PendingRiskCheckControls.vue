<script setup lang="ts">
import { computed, nextTick, ref } from "vue";
import { NButton } from "naive-ui";

import { useReleaseRiskStore } from "../../stores/releaseRisk";

const props = defineProps<{ lineNumbers: number[] }>();

const releaseRisk = useReleaseRiskStore();
const uncheckedCount = computed(() => releaseRisk.uncheckedKeys(props.lineNumbers).length);
const usageText = ref<HTMLElement | null>(null);
// The button goes away once everything is checked, so keep keyboard focus here.
async function checkAll(): Promise<void> {
  await releaseRisk.checkAll(props.lineNumbers);
  await nextTick();
  if (document.activeElement === document.body) usageText.value?.focus();
}
const usageLabel = computed(() => {
  const usage = releaseRisk.usage;
  if (!usage) return "";
  const tokens = (usage.input_tokens + usage.output_tokens).toLocaleString("en-US");
  return `${usage.calls} of ${usage.monthly_calls} risk checks this month · ${tokens} tokens`;
});
</script>

<template>
  <div v-if="releaseRisk.usage" class="risk-check-controls">
    <output ref="usageText" class="risk-check-usage" tabindex="-1" :title="releaseRisk.usage.model">{{ usageLabel }}</output>
    <n-button
      v-if="uncheckedCount || releaseRisk.checkingAll"
      size="small"
      secondary
      :loading="releaseRisk.checkingAll"
      :disabled="releaseRisk.checkingAll || Boolean(releaseRisk.disabledMessage)"
      :title="releaseRisk.disabledMessage || 'Sends the unchecked release notes to Anthropic.'"
      @click="checkAll"
    >
      Check risk ({{ uncheckedCount }})
    </n-button>
  </div>
</template>

<style scoped>
.risk-check-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.risk-check-usage {
  color: var(--color-muted-text);
  font-size: var(--text-metadata-size);
}

@media (--wud-compact) {
  .risk-check-controls :deep(.n-button) {
    min-height: var(--size-touch-target);
  }
}
</style>
