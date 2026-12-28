<script setup lang="ts">
import { computed, nextTick, ref, useId } from "vue";
import { AlertTriangle, ExternalLink, FileText, ShieldAlert } from "@lucide/vue";
import { NButton, NModal, NTag } from "naive-ui";

import type { ReleaseNoteInfo } from "../../api/client";
import { useReleaseChangelogStore } from "../../stores/releaseChangelog";
import { useReleaseRiskStore } from "../../stores/releaseRisk";
import { safeUrl } from "../../utils/safeUrl";
import ReleaseNotesMarkdown from "./ReleaseNotesMarkdown";
import {
  notificationStatusLabel as releaseNotificationStatusLabel,
  notificationStatusType as releaseNotificationStatusType,
} from "./releaseNotificationStatus";

const props = withDefaults(defineProps<{
  candidateLabel?: string;
  candidateTag?: string;
  releaseNote?: ReleaseNoteInfo | null;
  releaseNoteStatus?: string;
  releaseNoteReason?: string;
}>(), {
  candidateLabel: "update",
  candidateTag: "",
  releaseNote: null,
  releaseNoteStatus: "",
  releaseNoteReason: "",
});

const show = ref(false);
const titleId = useId();
const releaseBody = computed(() => props.releaseNote?.body?.trim() ?? "");
const links = computed(() => (props.releaseNote?.links ?? [])
  .filter((link) => safeUrl(link.url))
  .map((link) => {
    if (link.kind !== "github_release") return link;
    const label = link.label === "Upstream release" ? "Upstream release (GitHub)" : "GitHub release";
    return { ...link, label };
  }),
);
const matched = computed(() => {
  const tag = props.candidateTag.replace(/^v(?=\d)/, "");
  const release = (props.releaseNote?.release_tag ?? "").replace(/^v(?=\d)/, "");
  // Matching a version label does not establish that a mutable tag or digest contains it.
  return props.releaseNote?.status === "ready" && /^\d+\.\d+\.\d+(?:[-+].+)?$/.test(tag) && tag === release;
});
const contextLabel = computed(() => matched.value ? "Matched to candidate" : "Upstream context");
// Matching is the expected case, so the row only calls out notes that may not describe the candidate tag.
const rowContextHint = computed(() => {
  if (matched.value) return "";
  const releaseTag = props.releaseNote?.release_tag;
  return releaseTag ? `Upstream notes for ${releaseTag}` : "Upstream notes";
});
// Releases between the installed and the offered version, newest first.
const included = computed(() => props.releaseNote?.status === "ready" ? props.releaseNote.included_releases ?? [] : []);
// Checks may have missed a warning in a release between the two versions.
const incomplete = computed(() => props.releaseNote?.status === "ready" && Boolean(props.releaseNote.included_incomplete));
const coversLabel = computed(() => {
  if (!included.value.length) return incomplete.value ? "May cover more releases" : "";
  const atLeast = props.releaseNote?.included_truncated ? "at least " : "";
  return `Covers ${atLeast}${included.value.length + 1} releases`;
});
const coversRange = computed(() => included.value.length
  ? `${coversLabel.value}: ${included.value.at(-1)?.release_tag} to ${props.releaseNote?.release_tag}`
  : coversLabel.value);
// The backend keeps the last good notes when a refresh fails and says why in `error`.
const staleReason = computed(() => props.releaseNote?.status === "ready" ? props.releaseNote.error : "");
const unavailableReason = computed(() => props.releaseNoteReason || props.releaseNote?.error ||
  (props.releaseNoteStatus === "Checking..." ? "Loading release information…" : "Release notes are not available for this candidate."));

function openNotes(): void {
  show.value = true;
  if (!releaseBody.value && canReadChangelog.value) void readChangelog();
}

const releaseChangelog = useReleaseChangelogStore();
const changelog = computed(() =>
  releaseChangelog.releaseChangelogStateFor(props.releaseNote),
);
const canReadChangelog = computed(() =>
  releaseChangelog.releaseChangelogCanLoad(props.releaseNote),
);
const changelogLoading = computed(() => changelog.value.status === "loading");
const changelogReady = computed(() => changelog.value.status === "ready");
const changelogProblem = computed(() =>
  changelog.value.status === "unavailable" || changelog.value.status === "error"
    ? changelog.value.error
    : "",
);
const readChangelogLabel = computed(() => {
  return changelog.value.status === "error" ? "Retry changelog" : "Read changelog";
});
const notificationStatusLabel = computed(() =>
  releaseNotificationStatusLabel(props.releaseNote?.notification_status ?? ""),
);
const notificationStatusType = computed(() =>
  releaseNotificationStatusType(props.releaseNote?.notification_status ?? ""),
);
const notificationStatusDetail = computed(() => {
  const reason = props.releaseNote?.notification_skipped_reason ?? "";
  if (reason) {
    return reason;
  }
  const sentAt = props.releaseNote?.notification_last_sent_at ?? "";
  return sentAt ? `Last sent ${sentAt}` : "";
});
const security = computed(() => props.releaseNote?.security);
const securityVerified = computed(
  () => security.value?.outcome === "verified_critical_high",
);
const securityNeedsReview = computed(
  () => security.value?.outcome === "needs_review",
);
const securityLabel = computed(() => {
  if (securityVerified.value) {
    return `Verified ${security.value?.severity === "critical" ? "Critical" : "High"} security update`;
  }
  return "Security update needs review";
});

const releaseRisk = useReleaseRiskStore();
const risk = computed(() => releaseRisk.riskFor(props.releaseNote));
const riskKey = computed(() => risk.value?.key ?? "");
const riskChecking = computed(() => releaseRisk.isChecking(riskKey.value));
const riskResult = ref<HTMLElement | null>(null);
const announcedKey = ref("");
const riskAnnouncement = computed(() => {
  if (!risk.value || !announcedKey.value || announcedKey.value !== riskKey.value) return "";
  const level = `AI risk for ${props.candidateLabel}: ${risk.value.level}.`;
  const step = risk.value.required_action;
  return step ? `${level} Before updating: ${step}` : level;
});
const riskError = computed(() => releaseRisk.errorFor(riskKey.value));
// Low stays neutral: it is advice from the notes, not a green light to update.
const riskScope = computed(() => {
  const skipped = props.releaseNote?.included_releases?.length ?? 0;
  if (skipped === 0) return "read this release only, not any you skip.";
  return `read ${risk.value?.partial ? "what WUDup has from" : "all"} ${skipped + 1} releases.`;
});
const riskType = computed(() => {
  if (risk.value?.level === "high") return "error";
  return risk.value?.level === "medium" ? "warning" : "default";
});

// The button goes away with the answer, so say the answer and keep keyboard focus here.
async function checkRisk(): Promise<void> {
  const key = riskKey.value;
  if (await releaseRisk.check(key)) return;
  announcedKey.value = key;
  await nextTick();
  if (document.activeElement === document.body) riskResult.value?.focus();
}

function readChangelog(): Promise<void> {
  return releaseChangelog.loadReleaseChangelog(props.releaseNote);
}
</script>

<template>
  <div class="candidate-release" :aria-label="`Release information for ${candidateLabel}`">
    <div class="candidate-release-actions">
      <n-button size="small" secondary aria-haspopup="dialog"
        :aria-label="`Release notes for ${candidateLabel}`" @click="openNotes">
        <template #icon><FileText :size="14" aria-hidden="true" /></template>
        Release notes
      </n-button>
      <template v-if="releaseNote?.status === 'ready'">
        <span v-if="rowContextHint" class="release-notes-reason"
          title="These notes are not confirmed for this candidate tag or digest.">{{ rowContextHint }}</span>
        <span v-if="coversLabel" class="release-notes-reason">{{ coversLabel }}</span>
        <span v-if="incomplete" class="release-notes-reason">Not all checked</span>
        <span v-if="staleReason" class="release-notes-reason" :title="staleReason">May be out of date</span>
      </template>
      <output v-else class="release-notes-reason">
        <strong v-if="releaseNoteStatus">{{ releaseNoteStatus }}. </strong>{{ unavailableReason }}
      </output>
      <template v-if="risk">
        <n-button v-if="risk.status === 'not_checked'" size="small" quaternary
          :aria-label="`Check risk for ${candidateLabel}`" :loading="riskChecking"
          :disabled="riskChecking || Boolean(releaseRisk.disabledMessage)"
          :title="releaseRisk.disabledMessage || 'Sends these release notes to Anthropic.'"
          @click="checkRisk">
          Check risk
        </n-button>
        <span v-else ref="riskResult" tabindex="-1">
          <n-tag size="small" :type="riskType" :title="risk.reason">
            AI risk: {{ risk.level }}{{ risk.partial ? " (partial notes)" : "" }}
          </n-tag>
        </span>
        <output class="sr-only">{{ riskAnnouncement }}</output>
      </template>
    </div>
    <p v-if="risk?.required_action" class="release-risk-line wrap-anywhere">
      <strong>Before updating:</strong> {{ risk.required_action }}
    </p>
    <p v-if="riskError" class="release-risk-line release-risk-error" role="alert">{{ riskError }}</p>
    <n-modal v-model:show="show">
      <!-- Naive UI's focus trap requires a div as the modal content root. -->
      <div class="release-modal">
        <dialog open aria-modal="true" :aria-labelledby="titleId" class="release-panel">
          <header class="release-panel-heading">
            <div>
              <h2 :id="titleId">Release notes</h2>
              <p class="wrap-anywhere">{{ candidateLabel }}</p>
            </div>
            <n-button size="small" @click="show = false">Close release notes</n-button>
          </header>
          <div class="release-panel-content">
            <output v-if="staleReason" class="release-evidence" aria-label="Release notes may be out of date">
              <strong><AlertTriangle :size="14" aria-hidden="true" /> May be out of date</strong>
              <span>{{ staleReason }}</span>
            </output>
            <strong v-if="releaseNote?.release_tag" class="wrap-anywhere">
              {{ releaseNote.release_tag }}<template v-if="releaseNote.title && releaseNote.title !== releaseNote.release_tag"> — {{ releaseNote.title }}</template>
            </strong>
            <p v-if="releaseNote?.release_tag" class="release-context">
              <strong>{{ contextLabel }}.</strong>
              {{ matched ? 'The release version matches this candidate tag.' : 'This release is general upstream information; it is not confirmed for this candidate or digest.' }}
            </p>
            <p v-if="coversLabel" class="wrap-anywhere"><strong>{{ coversRange }}</strong></p>
            <output v-if="incomplete" class="release-evidence">
              <strong><AlertTriangle :size="14" aria-hidden="true" /> Not every release in between could be checked</strong>
              <span>{{ releaseNote?.included_lookup_failed ? 'WUDup tries again after 15 minutes.' : "See the project's releases page." }}</span>
            </output>
            <p v-if="releaseNote?.upstream_repo" class="wrap-anywhere">Source: {{ releaseNote.upstream_repo }}</p>
            <div class="candidate-release-actions">
              <a v-for="link in links" :key="link.url" class="release-note-link"
                :href="link.url" target="_blank" rel="noopener noreferrer">
                {{ link.label }}
                <ExternalLink :size="14" aria-hidden="true" />
              </a>
            </div>
            <div v-if="releaseNote?.breaking" class="release-evidence">
              <strong><AlertTriangle :size="14" aria-hidden="true" /> Possible breaking change</strong>
              <p v-for="reason in releaseNote.breaking_reasons" :key="reason">{{ reason }}</p>
            </div>
            <div v-if="risk && risk.status !== 'not_checked'" class="release-evidence">
              <strong>AI risk: {{ risk.level }}</strong>
              <p>{{ risk.reason }}</p>
              <p v-if="risk.required_action">Before updating: {{ risk.required_action }}</p>
              <p v-if="risk.partial">Some of this update's notes could not be read.</p>
              <p v-if="risk.model" class="release-context">{{ risk.model }} {{ riskScope }}</p>
            </div>
            <output v-if="securityVerified || securityNeedsReview" class="release-evidence"
              :aria-label="securityLabel">
              <strong><ShieldAlert :size="14" aria-hidden="true" /> {{ securityLabel }}</strong>
              <span>{{ security?.reason }}</span>
            </output>
            <ReleaseNotesMarkdown v-if="releaseBody" class="release-panel-body" :source="releaseBody" breaks />
            <output v-else-if="!changelogLoading && !changelogReady && !changelogProblem">{{ unavailableReason }}</output>
            <output v-if="changelogLoading">Loading changelog notes…</output>
            <output v-if="changelogProblem" class="release-changelog-problem">{{ changelogProblem }}</output>
            <section v-if="changelogReady">
              <h3>Changelog notes</h3>
              <ReleaseNotesMarkdown class="release-panel-body" :source="changelog.body" :heading-level="4" />
              <a v-if="safeUrl(changelog.sourceUrl)" class="release-note-link" :href="changelog.sourceUrl"
                target="_blank" rel="noopener noreferrer">Changelog source <ExternalLink :size="14" aria-hidden="true" /></a>
            </section>
            <n-button v-if="canReadChangelog && !changelogReady" size="small" secondary
              :loading="changelogLoading" :disabled="changelogLoading" @click="readChangelog">
              {{ readChangelogLabel }}
            </n-button>
            <section v-if="included.length" class="included-releases">
              <h3>Earlier releases in this update</h3>
              <details v-for="release in included" :key="release.release_tag" class="included-release">
                <summary>
                  <span class="wrap-anywhere">{{ release.release_tag }}<template v-if="release.title && release.title !== release.release_tag"> — {{ release.title }}</template></span>
                  <n-tag v-if="release.breaking" size="small" type="warning">Possible breaking change</n-tag>
                  <n-tag v-if="release.security_signal" size="small" type="warning">Mentions security</n-tag>
                  <n-tag v-if="release.changelog_unread" size="small">Changelog not read</n-tag>
                </summary>
                <ReleaseNotesMarkdown v-if="release.body.trim()" class="release-panel-body" :source="release.body" :heading-level="4" breaks />
                <p v-else>{{ release.body_omitted ? 'These notes are too long to show here.' : 'This release has no notes.' }}</p>
                <a v-if="safeUrl(release.url)" class="release-note-link" :href="release.url"
                  target="_blank" rel="noopener noreferrer">GitHub release <ExternalLink :size="14" aria-hidden="true" /></a>
              </details>
            </section>
            <div v-if="releaseNote" class="release-notes-cell">
              <n-tag size="small" :type="notificationStatusType" :title="notificationStatusDetail || undefined">{{ notificationStatusLabel }}</n-tag>
              <span v-if="notificationStatusDetail" class="release-notes-reason">{{ notificationStatusDetail }}</span>
            </div>
          </div>
        </dialog>
      </div>
    </n-modal>
  </div>
</template>

<style scoped>
.candidate-release {
  min-width: 0;
}

.candidate-release-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
}

.release-risk-line {
  margin: 4px 0 0;
  font-size: var(--text-metadata-size);
}

.release-risk-error {
  color: var(--color-warning-fg);
}

.release-modal {
  border-radius: 8px;
}

.release-panel {
  position: static;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  width: min(680px, calc(100vw - 32px));
  max-height: calc(100dvh - 32px);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-surface);
  color: var(--color-ink);
}

.release-panel-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 16px;
  border-bottom: 1px solid var(--color-border-subtle);
}

.release-panel-heading > div {
  min-width: 0;
}

.release-panel-heading h2 {
  margin: 0;
  font-size: var(--text-title-size);
}

.release-panel-heading p {
  margin: 4px 0 0;
  color: var(--color-muted-text);
  font-size: var(--text-metadata-size);
}

.release-panel-content {
  display: grid;
  gap: 12px;
  min-height: 0;
  overflow-y: auto;
  overflow-wrap: anywhere;
  padding: 16px;
}

.release-panel-content p,
.release-panel-content h3 {
  margin: 0;
}

.release-context {
  color: var(--color-text-secondary);
}

.release-evidence {
  display: grid;
  gap: 6px;
}

.release-evidence strong {
  display: flex;
  align-items: center;
  gap: 6px;
}

.release-panel-body {
  display: grid;
  gap: 8px;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: var(--text-metadata-size);
  line-height: 1.6;
}

.release-panel-body :deep(:is(h3, h4, h5, h6)) {
  margin: 8px 0 0;
  font-size: var(--text-body-size);
}

.release-panel-body :deep(:is(p, ul, ol, blockquote, pre, hr)) {
  margin: 0;
}

.release-panel-body :deep(:is(ul, ol)) {
  padding-inline-start: 20px;
}

.release-panel-body :deep(a) {
  font-weight: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.release-panel-body :deep(li.task) {
  list-style: none;
}

.release-panel-body :deep(blockquote) {
  padding-inline-start: 12px;
  border-inline-start: 3px solid var(--color-border);
  color: var(--color-text-secondary);
}

.release-panel-body :deep(code) {
  font-family: var(--font-mono);
  font-size: 0.95em;
}

.release-panel-body :deep(pre) {
  padding: 8px 12px;
  overflow-x: auto;
  border-radius: 6px;
  background: var(--color-panel-tint);
  white-space: pre;
  overflow-wrap: normal;
}

.release-panel-body :deep(hr) {
  border: 0;
  border-top: 1px solid var(--color-border-subtle);
}

.release-panel-body :deep(.release-markdown-table) {
  overflow-x: auto;
}

.release-panel-body :deep(table) {
  border-collapse: collapse;
}

.release-panel-body :deep(:is(th, td)) {
  padding: 4px 8px;
  border: 1px solid var(--color-border-subtle);
  text-align: start;
  overflow-wrap: normal;
}

.included-release {
  padding-block: 8px;
  border-top: 1px solid var(--color-border-subtle);
}

.included-release summary {
  cursor: pointer;
}

.included-release summary > :deep(*) {
  margin-inline-end: 8px;
}

.included-release[open] > * + * {
  margin-top: 8px;
}

.release-panel-content section {
  display: grid;
  gap: 8px;
}

@media (--wud-compact) {
  .candidate-release-actions :deep(.n-button),
  .candidate-release-actions a,
  .release-panel :deep(.n-button) {
    min-height: var(--size-touch-target);
  }

  .included-release summary {
    min-height: var(--size-touch-target);
    align-content: center;
  }

  .candidate-release-actions a {
    display: inline-flex;
    align-items: center;
  }

  .release-panel-heading {
    flex-wrap: wrap;
  }
}
</style>
