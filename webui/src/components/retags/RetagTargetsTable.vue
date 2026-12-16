<script setup lang="ts">
import { computed, h } from "vue";
import {
  NButton,
  NDataTable,
  NInput,
  NRadioButton,
  NRadioGroup,
  NTag,
  type DataTableColumns,
} from "naive-ui";

import type { RetagTargetChoice, RetagTargetItem } from "../../api/client";
import {
  digestProvenanceDisplay,
  displayDigest,
} from "../../utils/digestProvenance";
import {
  canEnableRetagTargetChoice,
  canShowRetagAction,
  canSwitchToConcrete,
  emitRetagChoice,
  emitRetagAction,
  retagChoice,
  retagActionDisabled,
  retagActionTitle,
  retagChoiceDescriptionId,
  retagChoiceDisabledReason,
  retagTargetIdentity,
  retagTargetChoiceTitle,
  retagTargetTagValidationError,
  retagTargetTagErrorId,
  retagTargetTagValue,
} from "./retagChoices";
import {
  candidateLabel,
  currentTagLabel,
  reasonLabel,
  reasonTagType,
  runtimeStateDetail,
  runtimeStateLabel,
  runtimeStateTagType,
  trackingLabel,
  trackingSourceLabel,
  trackingTagType,
} from "../../views/retags/display";

const props = defineProps<{
  rows: RetagTargetItem[];
  loading: boolean;
  choices: Record<string, RetagTargetChoice>;
  targetTags: Record<string, string>;
  mutationDisabled: boolean;
  mutationNotice: string;
}>();

const emit = defineEmits<{
  "choice-update": [item: RetagTargetItem, choice: RetagTargetChoice];
  "target-tag-update": [item: RetagTargetItem, tag: string];
}>();

// Minimum widths add up to the 1140px the table gets in a 1440px window, so every
// column, including the target tag field, shows without scrolling there.
const columns = computed<DataTableColumns<RetagTargetItem>>(() => [
  {
    title: "Service",
    key: "service_key",
    minWidth: 160,
    render: (row) =>
      h("div", { class: "retag-table-cell retag-service-cell" }, [
        h("strong", row.service_key),
        h("span", `${row.stack} / ${row.service}`),
        h(
          NTag,
          {
            size: "small",
            type: runtimeStateTagType(row),
            bordered: false,
            title: runtimeStateDetail(row),
          },
          { default: () => runtimeStateLabel(row) },
        ),
        row.runtime_state === "running"
          ? null
          : h("span", { class: "retag-runtime-detail" }, runtimeStateDetail(row)),
      ]),
  },
  {
    title: "Choice",
    key: "choices",
    minWidth: 165,
    render: (row) => {
      const disabledReason = retagChoiceDisabledReason(
        row,
        props.targetTags,
        props.mutationDisabled,
        props.mutationNotice,
      );
      const descriptionId = retagChoiceDescriptionId(row);
      return h("div", { class: "retag-choice-cell retag-choice-action-cell" }, [
        canShowRetagAction(row, props.targetTags)
          ? h(
              NButton,
              {
                class: "retag-one-service-button",
                size: "small",
                secondary: true,
                type: "primary",
                disabled: retagActionDisabled(
                  row,
                  props.targetTags,
                  props.mutationDisabled,
                ),
                title: retagActionTitle(
                  row,
                  props.targetTags,
                  props.mutationDisabled,
                  props.mutationNotice,
                ),
                "aria-label": `Retag ${row.service_key}`,
                "aria-describedby": disabledReason ? descriptionId : undefined,
                onClick: () =>
                  emitRetagAction(
                    emit,
                    row,
                    props.targetTags,
                    props.mutationDisabled,
                  ),
              },
              { default: () => "Retag this service" },
            )
          : null,
        h(
          NRadioGroup,
          {
            value: retagChoice(row, props.choices, props.targetTags),
            size: "small",
            role: "radiogroup",
            "aria-label": `Retag choice for ${row.service_key}`,
            "aria-describedby": disabledReason ? descriptionId : undefined,
            onUpdateValue: (value: string) =>
              emitRetagChoice(emit, row, value, props.targetTags),
          },
          {
            default: () => [
              h(
                NRadioButton,
                { value: "keep-current" },
                { default: () => "Keep" },
              ),
              h(
                NRadioButton,
                {
                  value: "switch-to-concrete",
                  disabled:
                    !canEnableRetagTargetChoice(row, props.targetTags) ||
                    props.mutationDisabled,
                  title: retagTargetChoiceTitle(
                    row,
                    props.targetTags,
                    props.mutationNotice,
                  ),
                },
                { default: () => "Retag" },
              ),
            ],
          },
        ),
        disabledReason
          ? h(
              "span",
              { id: descriptionId, class: "retag-choice-help" },
              disabledReason,
            )
          : null,
        canSwitchToConcrete(row)
          ? h(
              NTag,
              { size: "small", type: "info", bordered: false },
              { default: () => "Automatch ready" },
            )
          : null,
      ]);
    },
  },
  {
    title: "Current image",
    key: "image",
    minWidth: 175,
    render: (row) =>
      h("div", { class: "retag-table-cell" }, [
        h("code", { class: "pending-table-value", title: row.image }, row.image),
        h("span", currentTagLabel(row)),
      ]),
  },
  {
    title: "Tracking",
    key: "tracking_tag",
    minWidth: 140,
    render: (row) =>
      h("div", { class: "retag-table-cell" }, [
        h(
          NTag,
          { size: "small", type: trackingTagType(row), bordered: false },
          { default: () => trackingLabel(row) },
        ),
        h("span", trackingSourceLabel(row)),
      ]),
  },
  {
    title: "Candidate",
    key: "proposed_tag",
    minWidth: 175,
    render: (row) => {
      const candidateText = candidateLabel(row);
      return h("div", { class: "retag-table-cell" }, [
        h(
          NTag,
          { size: "small", type: reasonTagType(row), bordered: false },
          { default: () => reasonLabel(row.retag_reason) },
        ),
        h("span", candidateText),
        row.candidate_link_url
          ? h(
              "a",
              {
                class: "text-link retag-source-link",
                href: row.candidate_link_url,
                target: "_blank",
                rel: "noreferrer",
              },
              row.candidate_link_label || "Open source",
            )
          : null,
        row.candidate_warning
          ? h("span", { class: "release-notes-reason" }, row.candidate_warning)
          : null,
        row.final_image
          ? h(
              "code",
              { class: "pending-table-value", title: row.final_image },
              displayDigest(row.final_image),
            )
          : null,
      ]);
    },
  },
  {
    title: "Target tag",
    key: "target_tag",
    minWidth: 145,
    render: (row) => {
      const error =
        retagChoice(row, props.choices, props.targetTags) === "switch-to-concrete"
          ? retagTargetTagValidationError(row, props.targetTags)
          : "";
      const errorId = retagTargetTagErrorId(row);
      return h("div", { class: "retag-table-cell retag-target-tag-cell" }, [
        h(NInput, {
          value: retagTargetTagValue(row, props.targetTags),
          size: "small",
          class: "tag-override-input retag-target-input",
          placeholder: row.proposed_tag || "Enter tag",
          disabled: props.mutationDisabled,
          status: error ? "error" : undefined,
          title: error || undefined,
          inputProps: {
            "aria-label": `Target tag for ${row.service_key}`,
            "aria-invalid": error ? "true" : "false",
            "aria-describedby": error ? errorId : undefined,
          },
          onUpdateValue: (value: string) =>
            emit("target-tag-update", row, value),
        }),
        error
          ? h("span", { id: errorId, class: "retag-input-error" }, error)
          : null,
      ]);
    },
  },
  {
    title: "Evidence",
    key: "digest_provenance",
    minWidth: 180,
    render: (row) => {
      const display = digestProvenanceDisplay(row.digest_provenance);
      return h("div", { class: "retag-table-cell" }, [
        display
          ? h("span", { title: display.title }, display.primary)
          : h("span", "None"),
        display?.digest
          ? h("code", { class: "pending-table-value" }, display.digest)
          : null,
      ]);
    },
  },
]);

function rowKey(row: RetagTargetItem): string {
  return retagTargetIdentity(row);
}
</script>

<template>
  <n-data-table
    :columns="columns"
    :data="rows"
    :loading="loading"
    :pagination="{ pageSize: 15 }"
    :row-key="rowKey"
    size="small"
    class="data-surface"
  />
</template>

<style scoped>
.retag-source-link {
  width: fit-content;
  font-size: 0.84rem;
}

.retag-target-tag-cell {
  align-items: stretch;
}

.retag-choice-action-cell {
  align-items: flex-start;
  flex-direction: column;
  min-width: 0;
}

.retag-one-service-button {
  max-width: 100%;
}

.retag-input-error {
  color: var(--color-warning-fg);
  font-size: 0.78rem;
  line-height: 1.35;
}

.retag-choice-help {
  color: var(--color-muted-text);
  font-size: 0.78rem;
  line-height: 1.35;
}
</style>
