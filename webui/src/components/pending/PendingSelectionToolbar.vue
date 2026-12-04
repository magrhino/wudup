<script setup lang="ts">
import { Check, Play, RefreshCw, X } from "@lucide/vue";
import { NButton, NFlex } from "naive-ui";
import { computed } from "vue";

import { pluralize } from "../../views/pending/utils";

const props = defineProps<{
  batchSummaryLabel: string;
  globalRescanDisabledMessage: string;
  groupingReady: boolean;
  hasSelectedTagUpdates: boolean;
  loading: boolean;
  pendingLoaded: boolean;
  selectableCount: number;
  selectAllLabel: string;
  selectedCount: number;
  selectedHiddenCount: number;
  selectedMetadataWarning: string;
  selectedRescanDisabled: boolean;
  selectedRescanDisabledMessage: string;
  selectedRescanVisible: boolean;
  snoozedCount: number;
  stackCount: number;
  stoppedCount: number;
  searchActive: boolean;
  unmatchedReviewCountLabel: string;
  updateSelectedDisabled: boolean;
  updateSelectedButtonLabel: string;
}>();

const emit = defineEmits<{
  clearSelection: [];
  rescanSelected: [];
  selectAll: [];
  startUpdate: [];
}>();

const queueCounts = computed(() => {
  const parts = [
    pluralize(props.stackCount, "stack"),
    `${props.selectableCount} selectable`,
    props.stoppedCount ? `${props.stoppedCount} stopped/unverified` : "",
    props.snoozedCount ? `${props.snoozedCount} snoozed` : "",
    props.unmatchedReviewCountLabel,
  ].filter(Boolean);
  return `${props.searchActive ? "Matching search: " : ""}${parts.join(" · ")}`;
});
// The global reason (read-only, WUD unavailable) is already on the page; show only selection-specific blockers.
const selectedRescanBlocker = computed(() =>
  props.selectedCount && !props.globalRescanDisabledMessage ? props.selectedRescanDisabledMessage : "",
);
</script>

<template>
  <div v-if="pendingLoaded" class="selection-tools">
    <p
      v-if="groupingReady"
      class="queue-counts wrap-anywhere"
      title="Select all adds the selectable updates. Stopped services and entries that need review are left out."
    >
      {{ queueCounts }}
    </p>
    <p v-else class="queue-counts wrap-anywhere">Compose grouping unavailable · entries in source order</p>
    <div class="selection-tools-actions">
      <slot name="scan" />
      <n-button size="small" quaternary :disabled="!selectableCount" @click="emit('selectAll')">
        <template #icon><Check :size="16" /></template>
        {{ selectAllLabel }}
      </n-button>
    </div>
  </div>

  <section v-if="pendingLoaded" class="batch-action-bar" :class="{ 'has-selection': selectedCount }" aria-label="Review updates">
    <div class="selection-summary" aria-live="polite">
      <strong class="wrap-anywhere">{{ selectedCount ? batchSummaryLabel : 'Select updates to review' }}</strong>
      <span v-if="selectedHiddenCount" class="wrap-anywhere">
        {{ selectedHiddenCount }} selected {{ selectedHiddenCount === 1 ? 'update hidden' : 'updates hidden' }} by search; included in review.
      </span>
      <span v-else class="wrap-anywhere">Review changes nothing.<span class="selection-helper-detail"> Apply follows in the plan.</span></span>
    </div>
    <n-flex class="pending-actions" align="center" :size="8">
      <span v-if="selectedCount && selectedRescanVisible" :title="selectedRescanDisabledMessage || 'Ask WUD to check registries for the selected containers.'">
        <n-button
          size="small"
          quaternary
          :disabled="selectedRescanDisabled"
          :loading="loading"
          aria-label="Rescan selected in WUD"
          @click="emit('rescanSelected')"
        >
          <template #icon><RefreshCw :size="16" /></template>
          <span>Rescan<span class="selection-helper-detail"> selected in WUD</span></span>
        </n-button>
      </span>
      <n-button v-if="selectedCount" size="small" quaternary aria-label="Clear selection" @click="emit('clearSelection')">
        <template #icon><X :size="16" /></template>
        <span>Clear<span class="selection-helper-detail"> selection</span></span>
      </n-button>
      <n-button
        class="review-selected-button"
        type="primary"
        size="small"
        :disabled="!selectedCount || updateSelectedDisabled"
        :loading="loading"
        @click="emit('startUpdate')"
      >
        <template #icon><Play :size="16" /></template>
        {{ updateSelectedButtonLabel }}
      </n-button>
    </n-flex>
  </section>
  <p v-if="pendingLoaded && selectedRescanBlocker" class="selection-warning">{{ selectedRescanBlocker }}</p>
  <p v-if="pendingLoaded && selectedMetadataWarning" class="selection-warning">{{ selectedMetadataWarning }}</p>
  <p v-if="pendingLoaded && hasSelectedTagUpdates" class="selection-warning">Tag rewrites are confirmed in review before Apply.</p>
</template>

<style scoped>
.pending-actions {
  flex-wrap: wrap;
}

.selection-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.selection-tools-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: flex-end;
  gap: 8px;
  min-width: 0;
}

.queue-counts {
  min-width: 0;
  color: var(--color-muted-text);
  font-size: var(--text-metadata-size);
  font-variant-numeric: tabular-nums;
}

.queue-counts,
.selection-warning {
  margin: 0;
}

.batch-action-bar {
  position: sticky;
  top: 8px;
  z-index: 5;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-surface);
  box-shadow: var(--shadow-panel-lift);
}

.selection-summary {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.selection-summary strong {
  font-size: var(--text-metadata-size);
}

.selection-summary span,
.selection-warning {
  color: var(--color-muted-text);
  font-size: var(--text-metadata-size);
}

@media (--wud-app-shell) {
  .batch-action-bar {
    top: 88px;
    flex-wrap: wrap;
  }
}

@media (--wud-compact) {
  .selection-tools {
    display: grid;
  }

  .selection-tools-actions {
    justify-content: flex-start;
  }

  .batch-action-bar {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
  }

  .batch-action-bar:not(.has-selection) .selection-summary {
    display: none;
  }

  .batch-action-bar:not(.has-selection) {
    padding: 0;
    border: 0;
    box-shadow: none;
  }

  .batch-action-bar .pending-actions {
    flex-wrap: nowrap;
  }

  .batch-action-bar .pending-actions .review-selected-button {
    flex: 1;
    min-width: 0;
    white-space: normal;
  }

  .selection-helper-detail {
    display: none;
  }

  .pending-actions :deep(.n-button),
  .selection-tools :deep(.n-button) {
    min-height: var(--size-touch-target);
  }
}
</style>
