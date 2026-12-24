import { createDemoWebApi } from "./demo";

export type * from "./types";

import type {
  AuthSessionResponse,
  CsrfResponse,
  SetupStatusResponse,
  StatusResponse,
  SettingsResponse,
  ManagedSettingsUpdateResponse,
  ReadonlyTokenAction,
  ReadonlyTokenActionResponse,
  DoctorResponse,
  OnboardingChecklistResponse,
  OnboardingDismissResponse,
  CoreUpdateTourStatus,
  CoreUpdateTourStep,
  CoreUpdateTourResponse,
  PendingResponse,
  PendingMetadataRefreshRequest,
  PendingMetadataRefreshResponse,
  UpdateTargetsResponse,
  RetagTargetsResponse,
  TrackedContainersResponse,
  TrackingRepairPlan,
  RetagChoiceRequest,
  RetagPlanOptions,
  RetagPlanResponse,
  RetagPreviewJobResponse,
  DiagnosticsSupportBundleResponse,
  PendingRescanLine,
  PendingRescanScope,
  PendingRescanResponse,
  SecurityScansResponse,
  SecurityScanJobResponse,
  ReleaseNotesResponse,
  ReleaseNotificationSource,
  ReleaseNotificationResponse,
  ReleaseNotificationTestResponse,
  ReleaseRiskResponse,
  ServicePolicyRecord,
  SnoozeState,
  SnoozeRecord,
  TagExclusionStatusFilter,
  TagExclusionRuleRecord,
  StateOperation,
  StateOperationResponse,
  SelfUpdateResponse,
  SelfUpdatePlanResponse,
  SelfUpdateApplyResponse,
  SelfUpdatePrepareResponse,
  SelfUpdateRequest,
  SelfUpdatePrepareRequest,
  ContainerRestartResponse,
  TagOverrideRequest,
  PlanMutationOptions,
  DigestPinLabelRewriteApprovalRequest,
  PlanResponse,
  ApplyJobResponse,
  RunSummary,
  RunDetail,
  RollbackPlanResponse,
  RunLogResponse,
} from "./types";

// ---------------------------------------------------------------------------
// Error class
// ---------------------------------------------------------------------------

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// Not an ApiError: the server never answered, so there is no status.
export class ApiTimeoutError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ApiTimeoutError";
  }
}

// ---------------------------------------------------------------------------
// API prefix helpers
// ---------------------------------------------------------------------------

type WudApiGlobal = typeof globalThis & {
  WUD_API_PREFIX?: string;
};

const API_VERSION_PATH = "api/v1";

function trimTrailingSlashes(value: string): string {
  let end = value.length;
  while (end > 0 && value.charAt(end - 1) === "/") {
    end -= 1;
  }
  return value.slice(0, end);
}

function startsWithHttpUrl(value: string): boolean {
  const normalized = value.toLowerCase();
  return normalized.startsWith("http://") || normalized.startsWith("https://");
}

export function normalizeApiPrefix(value: string | undefined): string {
  const trimmed = (value ?? "").trim();
  if (!trimmed) {
    return "/api/v1";
  }
  const withoutTrailingSlash = trimTrailingSlashes(trimmed);
  if (
    withoutTrailingSlash.startsWith("/") ||
    startsWithHttpUrl(withoutTrailingSlash)
  ) {
    return withoutTrailingSlash;
  }
  return `/${withoutTrailingSlash}`;
}

export function apiPrefixFromBasePath(basePath: string): string {
  const normalizedBasePath = trimTrailingSlashes(basePath.trim());
  if (!normalizedBasePath || normalizedBasePath === "/") {
    return "/api/v1";
  }
  const rootedBasePath = normalizedBasePath.startsWith("/")
    ? normalizedBasePath
    : `/${normalizedBasePath}`;
  return `${rootedBasePath}/${API_VERSION_PATH}`;
}

function currentDocumentBasePath(): string {
  if (typeof document === "undefined") {
    return "/";
  }
  const basePath = new URL(document.baseURI).pathname;
  if (basePath.endsWith("/")) {
    return basePath;
  }
  return basePath.slice(0, basePath.lastIndexOf("/") + 1) || "/";
}

function defaultApiPrefix(): string {
  return apiPrefixFromBasePath(currentDocumentBasePath());
}

const API_PREFIX = normalizeApiPrefix(
  (globalThis as WudApiGlobal).WUD_API_PREFIX ??
    import.meta.env.VITE_WUD_API_PREFIX ??
    defaultApiPrefix(),
);
export const LIVE_JOB_LOG_TAIL_BYTES = 65_536;

// ---------------------------------------------------------------------------
// Core fetch wrapper
// ---------------------------------------------------------------------------

// Limits sit above what the server can legitimately take, so they only end
// stalled requests. The job stream is an EventSource and has no limit.
export const REQUEST_TIMEOUT_MS = 2 * 60_000;
// The server waits on Compose, registries, GitHub, Discord, or a WUD scan
// (up to two minutes by itself) before it answers.
export const SLOW_REQUEST_TIMEOUT_MS = 5 * 60_000;
// The server pulls an image before it answers.
export const IMAGE_PULL_TIMEOUT_MS = 30 * 60_000;

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  timeoutMs = REQUEST_TIMEOUT_MS,
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const controller = new AbortController();
  const timer = globalThis.setTimeout(() => controller.abort(), timeoutMs);
  let response: Response;
  let body: unknown;
  try {
    response = await fetch(`${API_PREFIX}${path}`, {
      ...options,
      credentials: "include",
      headers,
      signal: controller.signal,
    });
    const contentType = response.headers.get("content-type") ?? "";
    body = contentType.includes("application/json")
      ? await response.json()
      : await response.text();
  } catch (exc) {
    if (controller.signal.aborted) {
      // Aborting does not stop work the server already started.
      throw new ApiTimeoutError(
        (options.method ?? "GET") === "GET"
          ? "WUDup did not respond in time. Check the container, then refresh."
          : "WUDup did not respond in time. Your request may still finish, so check the result before trying again.",
      );
    }
    throw exc;
  } finally {
    globalThis.clearTimeout(timer);
  }

  if (!response.ok) {
    const detail =
      typeof body === "object" && body !== null && "detail" in body
        ? String((body as { detail: unknown }).detail)
        : `Request failed with status ${response.status}`;
    throw new ApiError(response.status, detail);
  }

  return body as T;
}

// ---------------------------------------------------------------------------
// Auth and setup
// ---------------------------------------------------------------------------

const authApi = {
  csrf: () => apiRequest<CsrfResponse>("/auth/csrf"),
  setupStatus: () => apiRequest<SetupStatusResponse>("/setup/status"),
  setupClaim: (
    claim: string,
    username: string,
    password: string,
    csrfToken: string,
  ) =>
    apiRequest<AuthSessionResponse>("/setup/claim", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ claim, username, password }),
    }),
  resetAdminClaim: (
    claim: string,
    username: string,
    password: string,
    csrfToken: string,
  ) =>
    apiRequest<AuthSessionResponse>("/auth/reset-admin/claim", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ claim, username, password }),
    }),
  session: () => apiRequest<AuthSessionResponse>("/auth/session"),
  login: (username: string, password: string, csrfToken: string) =>
    apiRequest<AuthSessionResponse>("/auth/login", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ username, password }),
    }),
  logout: (csrfToken: string) =>
    apiRequest<AuthSessionResponse>("/auth/logout", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
    }),
};

// ---------------------------------------------------------------------------
// Status, settings, doctor, and onboarding
// ---------------------------------------------------------------------------

const systemApi = {
  status: () => apiRequest<StatusResponse>("/status"),
  settings: () => apiRequest<SettingsResponse>("/settings"),
  updateManagedSettings: (values: Record<string, string>, csrfToken: string) =>
    apiRequest<ManagedSettingsUpdateResponse>("/settings/managed", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ values }),
    }),
  readonlyToken: (action: ReadonlyTokenAction, csrfToken: string) =>
    apiRequest<ReadonlyTokenActionResponse>("/settings/readonly-token", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ action }),
    }),
  doctor: (csrfToken: string) =>
    apiRequest<DoctorResponse>("/doctor", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
    }, SLOW_REQUEST_TIMEOUT_MS),
  onboardingChecklist: (csrfToken: string) =>
    apiRequest<OnboardingChecklistResponse>("/onboarding/checklist", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
    }, SLOW_REQUEST_TIMEOUT_MS),
  dismissOnboarding: (csrfToken: string) =>
    apiRequest<OnboardingDismissResponse>("/onboarding/dismiss", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
    }),
  coreUpdateTour: () =>
    apiRequest<CoreUpdateTourResponse>("/onboarding/core-update-tour"),
  updateCoreUpdateTour: (
    status: CoreUpdateTourStatus,
    step: CoreUpdateTourStep,
    csrfToken: string,
  ) =>
    apiRequest<CoreUpdateTourResponse>("/onboarding/core-update-tour", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ status, step }),
    }),
  diagnosticsSupportBundle: () =>
    apiRequest<DiagnosticsSupportBundleResponse>(
      "/diagnostics/support-bundle",
      {},
      SLOW_REQUEST_TIMEOUT_MS,
    ),
};

// ---------------------------------------------------------------------------
// Pending updates
// ---------------------------------------------------------------------------

const pendingApi = {
  pending: () =>
    apiRequest<PendingResponse>("/pending", {}, SLOW_REQUEST_TIMEOUT_MS),
  pendingMetadata: (request: PendingMetadataRefreshRequest, csrfToken: string) =>
    apiRequest<PendingMetadataRefreshResponse>("/pending/metadata", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify(request),
    }),
  rescanPending: (
    scope: PendingRescanScope,
    lines: PendingRescanLine[],
    csrfToken: string,
  ) =>
    apiRequest<PendingRescanResponse>("/pending/rescan", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        confirmation: "rescan_wud",
        scope,
        line_numbers: lines.map((line) => line.line_no),
        lines,
      }),
    }, SLOW_REQUEST_TIMEOUT_MS),
};

// ---------------------------------------------------------------------------
// Update targets and release notes
// ---------------------------------------------------------------------------

const updatesApi = {
  updateTargets: () =>
    apiRequest<UpdateTargetsResponse>("/update-targets", {}, SLOW_REQUEST_TIMEOUT_MS),
  trackedContainers: () =>
    apiRequest<TrackedContainersResponse>("/tracked-containers", {}, SLOW_REQUEST_TIMEOUT_MS),
  createTrackingRepairPlan: (targetId: string, regex: string, csrfToken: string) =>
    apiRequest<TrackingRepairPlan>("/tracking-repairs", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ target_id: targetId, regex }),
    }, SLOW_REQUEST_TIMEOUT_MS),
  applyTrackingRepair: (plan: TrackingRepairPlan, csrfToken: string) =>
    apiRequest<ApplyJobResponse>("/tracking-repairs/apply", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        target_id: plan.target_id,
        regex: plan.proposed_regex,
        plan_id: plan.plan_id,
        confirmation: "apply-tracking-repair",
      }),
    }, SLOW_REQUEST_TIMEOUT_MS),
  retagTargets: (options: RetagPlanOptions = {}) =>
    apiRequest<RetagTargetsResponse>(
      options.github_latest_fallback
        ? "/retag-targets?github_latest_fallback=true"
        : "/retag-targets",
      {},
      SLOW_REQUEST_TIMEOUT_MS,
    ),
  refreshRetagGithubLatest: (csrfToken: string) =>
    apiRequest<RetagTargetsResponse>("/retag-targets/github-latest/refresh", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
    }, SLOW_REQUEST_TIMEOUT_MS),
  createRetagPlan: (
    choices: RetagChoiceRequest[],
    csrfToken: string,
    options: RetagPlanOptions = {},
  ) =>
    apiRequest<RetagPlanResponse>("/retag-plans", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        choices,
        github_latest_fallback: options.github_latest_fallback ?? false,
      }),
    }, SLOW_REQUEST_TIMEOUT_MS),
  startRetagPreview: (
    choices: RetagChoiceRequest[],
    csrfToken: string,
    options: RetagPlanOptions = {},
  ) =>
    apiRequest<RetagPreviewJobResponse>("/retag-plans/preview", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        choices,
        github_latest_fallback: options.github_latest_fallback ?? false,
      }),
    }),
  retagPreviewJob: (previewJobId: string) =>
    apiRequest<RetagPreviewJobResponse>(
      `/retag-plans/preview/${encodeURIComponent(previewJobId)}`,
    ),
  applyRetagPlan: (
    planId: string,
    choices: RetagChoiceRequest[],
    csrfToken: string,
    options: RetagPlanOptions = {},
  ) =>
    apiRequest<ApplyJobResponse>("/retag-plans/apply", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        plan_id: planId,
        choices,
        github_latest_fallback: options.github_latest_fallback ?? false,
        confirmation: "apply-retags",
      }),
    }, SLOW_REQUEST_TIMEOUT_MS),
  releaseNotes: () => apiRequest<ReleaseNotesResponse>("/release-notes"),
  refreshReleaseNotes: (csrfToken: string) =>
    apiRequest<ReleaseNotesResponse>("/release-notes/refresh", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
    }, SLOW_REQUEST_TIMEOUT_MS),
  checkReleaseRisk: (key: string, csrfToken: string) =>
    apiRequest<ReleaseRiskResponse>("/release-notes/risk", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ key }),
    }, SLOW_REQUEST_TIMEOUT_MS),
  previewReleaseNotifications: (
    source: ReleaseNotificationSource,
    csrfToken: string,
  ) =>
    apiRequest<ReleaseNotificationResponse>("/release-notifications/preview", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify(source),
    }, SLOW_REQUEST_TIMEOUT_MS),
  sendReleaseNotifications: (
    source: ReleaseNotificationSource,
    csrfToken: string,
  ) =>
    apiRequest<ReleaseNotificationResponse>("/release-notifications/send", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        ...source,
        confirmation: "send-release-notes",
      }),
    }, SLOW_REQUEST_TIMEOUT_MS),
  testReleaseNotificationWebhook: (csrfToken: string) =>
    apiRequest<ReleaseNotificationTestResponse>("/release-notifications/test", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ confirmation: "send-test-webhook" }),
    }),
  securityScans: () => apiRequest<SecurityScansResponse>("/security-scans"),
  refreshSecurityScans: (csrfToken: string) =>
    apiRequest<SecurityScanJobResponse>("/security-scans/refresh", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
    }, SLOW_REQUEST_TIMEOUT_MS),
  securityScanJob: (jobId: string) =>
    apiRequest<SecurityScanJobResponse>(
      `/security-scans/jobs/${encodeURIComponent(jobId)}`,
    ),
};

// ---------------------------------------------------------------------------
// Service policies, snoozes, and tag exclusions
// ---------------------------------------------------------------------------

const policiesApi = {
  servicePolicies: () => apiRequest<ServicePolicyRecord[]>("/service-policies"),
  snoozes: (state: SnoozeState = "active") =>
    apiRequest<SnoozeRecord[]>(`/snoozes?state=${encodeURIComponent(state)}`),
  tagExclusions: (status: TagExclusionStatusFilter = "active") =>
    apiRequest<TagExclusionRuleRecord[]>(
      `/tag-exclusions?status=${encodeURIComponent(status)}`,
    ),
  stateOperation: (operation: StateOperation, csrfToken: string) =>
    apiRequest<StateOperationResponse>("/state/operations", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify(operation),
    }),
};

// ---------------------------------------------------------------------------
// Self-update and container restart
// ---------------------------------------------------------------------------

const selfUpdateApi = {
  selfUpdate: () => apiRequest<SelfUpdateResponse>("/self-update"),
  planSelfUpdate: (csrfToken: string) =>
    apiRequest<SelfUpdatePlanResponse>("/self-update/plan", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
    }, SLOW_REQUEST_TIMEOUT_MS),
  applySelfUpdate: (csrfToken: string, update: SelfUpdateResponse) =>
    apiRequest<SelfUpdateApplyResponse>("/self-update", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        confirmation: "pull_image",
        current_tag: update.current_tag,
        latest_tag: update.latest_tag,
        target_image: update.target_image,
        restart_container: update.restart_container,
      } satisfies SelfUpdateRequest),
    }, IMAGE_PULL_TIMEOUT_MS),
  prepareSelfUpdate: (
    csrfToken: string,
    update: SelfUpdateResponse,
    plan: SelfUpdatePlanResponse,
  ) =>
    apiRequest<SelfUpdatePrepareResponse>("/self-update/prepare", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        confirmation: "prepare_tag_update",
        plan_id: plan.plan.plan_id,
        current_tag: update.current_tag,
        latest_tag: update.latest_tag,
        target_image: update.target_image,
        restart_container: update.restart_container,
      } satisfies SelfUpdatePrepareRequest),
    }, IMAGE_PULL_TIMEOUT_MS),
  restartContainer: (csrfToken: string) =>
    apiRequest<ContainerRestartResponse>("/container/restart", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({ confirmation: "restart_container" }),
    }),
};

// ---------------------------------------------------------------------------
// Plans and jobs
// ---------------------------------------------------------------------------

const planMutationBody = (
  lineNumbers: number[],
  allowTagUpdates: boolean,
  tagOverrides: TagOverrideRequest[],
  digestPinLabelRewriteApprovals: DigestPinLabelRewriteApprovalRequest[],
  options: PlanMutationOptions,
) => {
  const selections = options.selections ?? [];
  return {
    ...(selections.length ? { selections } : { line_numbers: lineNumbers }),
    allow_tag_updates: allowTagUpdates,
    tag_overrides: tagOverrides,
    tag_stream_decisions: options.tagStreamDecisions ?? [],
    tag_stream_label_rewrite_approvals:
      options.tagStreamLabelRewriteApprovals ?? [],
    digest_pin_label_rewrite_approvals: digestPinLabelRewriteApprovals,
  };
};

const plansApi = {
  createPlan: (
    lineNumbers: number[],
    allowTagUpdates: boolean,
    tagOverrides: TagOverrideRequest[],
    digestPinLabelRewriteApprovals: DigestPinLabelRewriteApprovalRequest[],
    csrfToken: string,
    options: PlanMutationOptions = {},
  ) =>
    apiRequest<PlanResponse>("/plans", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify(
        planMutationBody(
          lineNumbers,
          allowTagUpdates,
          tagOverrides,
          digestPinLabelRewriteApprovals,
          options,
        ),
      ),
    }, SLOW_REQUEST_TIMEOUT_MS),
  createJob: (
    planId: string,
    lineNumbers: number[],
    allowTagUpdates: boolean,
    tagOverrides: TagOverrideRequest[],
    digestPinLabelRewriteApprovals: DigestPinLabelRewriteApprovalRequest[],
    csrfToken: string,
    options: PlanMutationOptions = {},
  ) =>
    apiRequest<ApplyJobResponse>("/jobs", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        plan_id: planId,
        ...planMutationBody(
          lineNumbers,
          allowTagUpdates,
          tagOverrides,
          digestPinLabelRewriteApprovals,
          options,
        ),
        confirmation: "apply",
      }),
    }, SLOW_REQUEST_TIMEOUT_MS),
  applyPlan: (
    planId: string,
    lineNumbers: number[],
    allowTagUpdates: boolean,
    tagOverrides: TagOverrideRequest[],
    digestPinLabelRewriteApprovals: DigestPinLabelRewriteApprovalRequest[],
    csrfToken: string,
    options: PlanMutationOptions = {},
  ) =>
    apiRequest<ApplyJobResponse>("/plans/apply", {
      method: "POST",
      headers: { "x-wud-csrf-token": csrfToken },
      body: JSON.stringify({
        plan_id: planId,
        ...planMutationBody(
          lineNumbers,
          allowTagUpdates,
          tagOverrides,
          digestPinLabelRewriteApprovals,
          options,
        ),
        confirmation: "apply",
      }),
    }, SLOW_REQUEST_TIMEOUT_MS),
  job: (jobId: string) =>
    apiRequest<ApplyJobResponse>(`/jobs/${encodeURIComponent(jobId)}`),
  applyJob: (jobId: string) => apiRequest<ApplyJobResponse>(`/apply-jobs/${encodeURIComponent(jobId)}`),
  openJobStream: (jobId: string) =>
    new EventSource(
      `${API_PREFIX}/jobs/${encodeURIComponent(jobId)}/stream?log_tail_bytes=${LIVE_JOB_LOG_TAIL_BYTES}`,
      { withCredentials: true },
    ),
};

// ---------------------------------------------------------------------------
// Run history
// ---------------------------------------------------------------------------

const runsApi = {
  runs: () => apiRequest<RunSummary[]>("/runs"),
  runDetail: (runId: number) => apiRequest<RunDetail>(`/runs/${runId}`),
  rollbackPlan: (runId: number) =>
    apiRequest<RollbackPlanResponse>(
      `/runs/${runId}/rollback-plan`,
      {},
      SLOW_REQUEST_TIMEOUT_MS,
    ),
  runLog: (runId: number, tailBytes = 262_144) =>
    apiRequest<RunLogResponse>(`/runs/${runId}/log?tail_bytes=${tailBytes}`),
};

// ---------------------------------------------------------------------------
// Composed live API object
// ---------------------------------------------------------------------------

const liveWebApi = {
  ...authApi,
  ...systemApi,
  ...pendingApi,
  ...updatesApi,
  ...policiesApi,
  ...selfUpdateApi,
  ...plansApi,
  ...runsApi,
};

export type WebApi = typeof liveWebApi;

export const webApi: WebApi =
  import.meta.env.MODE === "demo" || import.meta.env.VITE_WUD_DEMO_MODE === "true"
    ? createDemoWebApi()
    : liveWebApi;
