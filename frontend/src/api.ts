import type {
  AnalyzerFinding,
  ASTAnalysisResult,
  CodeAnalysisResult,
  Evidence,
  RequirementExtraction,
  ReportDocument,
  TestRequirementMappingResult,
  VerificationResult,
} from "./types";

const configuredApiBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim();
const configuredApiRoot = (
  configuredApiBaseUrl ||
  (import.meta.env.DEV ? "http://127.0.0.1:8000" : "")
).replace(/\/+$/, "");
const API_ROOT_URL = configuredApiRoot.replace(/\/api\/v1$/i, "");
const API_BASE_URL = configuredApiRoot.toLowerCase().endsWith("/api/v1")
  ? configuredApiRoot
  : configuredApiRoot
    ? `${configuredApiRoot}/api/v1`
    : "";
const REQUEST_TIMEOUT_MS = 300_000;

export interface VerifyPayload {
  project_name: string;
  requirements: string;
  source_code: string;
  test_cases: {
    test_id: string;
    requirement_id?: string | null;
    sub_requirement_id?: string | null;
    function: string;
    args: unknown[];
    expected: unknown;
    expected_behavior_valid?: boolean | null;
  }[];
  requirement_scopes?: Record<string, string[]>;
  configuration?: {
    test_timeout?: number;
    security_timeout?: number;
  };
}

export interface HealthStatus {
  backend_status: string;
  application_name: string;
  available_modules: string[];
  authentication_required: boolean;
  code_execution: {
    enabled: boolean;
    operational: boolean;
    isolation: string;
    reason: string | null;
  };
  security_analyzer: {
    name: string;
    available: boolean;
  };
}

let accessToken: string | null = null;

async function responseFor(path: string, init?: RequestInit): Promise<Response> {
  if (!API_BASE_URL) {
    throw new Error(
      "The analysis service is not configured. Set VITE_API_BASE_URL to the backend URL and rebuild the frontend.",
    );
  }
  let response: Response;
  const timeoutSignal = AbortSignal.timeout(REQUEST_TIMEOUT_MS);
  try {
    const requestUrl = path.startsWith("/api/")
      ? `${API_ROOT_URL}${path}`
      : `${API_BASE_URL}${path}`;
    response = await fetch(requestUrl, {
      ...init,
      signal: init?.signal ?? timeoutSignal,
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        ...init?.headers,
      },
    });
  } catch (error: unknown) {
    if (
      (error instanceof DOMException && error.name === "TimeoutError") ||
      timeoutSignal.aborted
    ) {
      throw new Error(
        "The request exceeded the client time limit. Check whether the backend completed the run before retrying.",
      );
    }
    throw new Error(
      "TrustCode could not reach the analysis service. Check your connection or try again shortly.",
    );
  }

  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const error = isRecord(body) && isRecord(body.error) ? body.error : null;
    const message =
      error && typeof error.message === "string"
        ? error.message
        : `Request failed (${response.status}).`;
    const details = error && Array.isArray(error.details)
      ? error.details
          .filter(isRecord)
          .map((item) => item.message)
          .filter((item): item is string => typeof item === "string" && item.length > 0)
          .join(" ")
      : "";
    const retryAfter = response.headers.get("Retry-After");
    throw new Error(
      [
        message,
        details,
        response.status === 429 && retryAfter
          ? `Retry in ${retryAfter} seconds.`
          : "",
      ].filter(Boolean).join(" "),
    );
  }
  return response;
}

async function request(path: string, init?: RequestInit): Promise<unknown> {
  const response = await responseFor(path, init);
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    throw new Error("TrustCode returned an unreadable response.");
  }
  return body;
}

async function requestText(path: string): Promise<string> {
  return responseFor(path, {
    headers: { Accept: "text/html" },
  }).then((response) => response.text());
}

async function requestBlob(path: string): Promise<Blob> {
  return responseFor(path, {
    headers: { Accept: "application/json" },
  }).then((response) => response.blob());
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isString(value: unknown): value is string {
  return typeof value === "string";
}

function isNullableString(value: unknown): value is string | null {
  return value === null || isString(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(isString);
}

function isRequirementStatus(
  value: unknown,
): value is "SATISFIED" | "PARTIALLY_SATISFIED" | "NOT_SATISFIED" | "UNKNOWN" {
  return (
    value === "SATISFIED" ||
    value === "PARTIALLY_SATISFIED" ||
    value === "NOT_SATISFIED" ||
    value === "UNKNOWN"
  );
}

function isAnalyzerFinding(value: unknown): value is AnalyzerFinding {
  return (
    isRecord(value) &&
    isString(value.relationship) &&
    isString(value.evidence_type) &&
    isNullableString(value.source_tool) &&
    isNullableString(value.requirement_id) &&
    isNullableString(value.finding) &&
    isNullableString(value.file) &&
    (value.line_start === null || isFiniteNumber(value.line_start)) &&
    (value.line_end === null || isFiniteNumber(value.line_end)) &&
    isNullableString(value.severity) &&
    (value.evidence_id === undefined || isString(value.evidence_id)) &&
    (value.source_tool_version === undefined ||
      value.source_tool_version === null ||
      isString(value.source_tool_version)) &&
    (value.test_id === undefined ||
      value.test_id === null ||
      isString(value.test_id)) &&
    (value.function === undefined ||
      value.function === null ||
      isString(value.function)) &&
    (value.sub_requirement_id === undefined ||
      value.sub_requirement_id === null ||
      isString(value.sub_requirement_id)) &&
      (value.confidence === undefined ||
      value.confidence === null ||
      isString(value.confidence) ||
      isFiniteNumber(value.confidence)) &&
    (value.rule_id === undefined || isString(value.rule_id)) &&
    (value.code_snippet === undefined || isNullableString(value.code_snippet)) &&
    (value.tool_finding === undefined || isRecord(value.tool_finding))
  );
}

function isEvidence(value: unknown): value is Evidence {
  return isAnalyzerFinding(value) && isString(value.evidence_id);
}

function isCodeLocation(value: unknown): boolean {
  return (
    isRecord(value) &&
    isString(value.node_type) &&
    isString(value.name) &&
    isFiniteNumber(value.line)
  );
}

function isExtractedRequirement(value: unknown): boolean {
  return (
    isRecord(value) &&
    isString(value.requirement_id) &&
    isString(value.original_text) &&
    isString(value.atomic_text) &&
    ["HIGH", "MEDIUM", "LOW"].includes(String(value.priority)) &&
    typeof value.is_ambiguous === "boolean" &&
    isNullableString(value.ambiguity_reason) &&
    isStringArray(value.keywords) &&
    isFiniteNumber(value.index)
  );
}

function isRequirementExtraction(value: unknown): value is RequirementExtraction {
  return (
    isRecord(value) &&
    isString(value.original_input) &&
    Array.isArray(value.requirements) &&
    value.requirements.every(isExtractedRequirement) &&
    isFiniteNumber(value.total_requirements) &&
    value.total_requirements === value.requirements.length &&
    isFiniteNumber(value.ambiguous_count) &&
    isNullableString(value.error)
  );
}

function isAstAnalysisResult(value: unknown): value is ASTAnalysisResult {
  return (
    isRecord(value) &&
    isString(value.file_path) &&
    typeof value.parsed === "boolean" &&
    isNullableString(value.error) &&
    Array.isArray(value.locations) &&
    value.locations.every(isCodeLocation)
  );
}

function isTestRequirementMappingResult(
  value: unknown,
): value is TestRequirementMappingResult {
  return (
    isRecord(value) &&
    isFiniteNumber(value.total_requirements) &&
    isFiniteNumber(value.total_test_cases) &&
    Array.isArray(value.mappings) &&
    value.mappings.every(
      (item) =>
        isRecord(item) &&
        isString(item.test_id) &&
        isStringArray(item.requirement_ids) &&
        ["explicit", "inferred", "unmapped"].includes(String(item.mapping_type)) &&
        isStringArray(item.matched_keywords) &&
        isFiniteNumber(item.confidence),
    ) &&
    isRecord(value.requirements_to_tests) &&
    Object.values(value.requirements_to_tests).every(isStringArray) &&
    isRecord(value.tests_to_requirements) &&
    Object.values(value.tests_to_requirements).every(isStringArray) &&
    Array.isArray(value.coverage) &&
    value.coverage.every(
      (item) =>
        isRecord(item) &&
        isString(item.requirement_id) &&
        isStringArray(item.test_ids) &&
        isStringArray(item.explicit_test_ids) &&
        isStringArray(item.inferred_candidate_test_ids) &&
        ["explicit_reference", "candidate_only", "uncovered"].includes(
          String(item.mapping_status),
        ),
    ) &&
    isStringArray(value.explicitly_referenced_requirement_ids) &&
    isStringArray(value.candidate_only_requirement_ids) &&
    isStringArray(value.covered_requirement_ids) &&
    isStringArray(value.uncovered_requirement_ids) &&
    isFiniteNumber(value.coverage_ratio) &&
    isFiniteNumber(value.coverage_percent)
  );
}

function isRequirementMappingResult(value: unknown): boolean {
  return (
    isRecord(value) &&
    typeof value.parsed === "boolean" &&
    isNullableString(value.error) &&
    Array.isArray(value.locations) &&
    value.locations.every(isCodeLocation) &&
    Array.isArray(value.mappings) &&
    value.mappings.every(
      (mapping) =>
        isRecord(mapping) &&
        isString(mapping.requirement_id) &&
        Array.isArray(mapping.locations) &&
        mapping.locations.every(isCodeLocation) &&
        isStringArray(mapping.matched_keywords) &&
        isFiniteNumber(mapping.score) &&
        typeof mapping.has_evidence === "boolean",
    ) &&
    isStringArray(value.unmapped_requirement_ids)
  );
}

function isCodeAnalysisResult(value: unknown): value is CodeAnalysisResult {
  return (
    isRecord(value) &&
    isRequirementExtraction(value.extraction) &&
    isAstAnalysisResult(value.ast_analysis) &&
    isRequirementMappingResult(value.requirement_mappings) &&
    Array.isArray(value.requirements_without_code_mappings) &&
    value.requirements_without_code_mappings.every(isExtractedRequirement)
  );
}

function isAnalyzerSummary(value: unknown): boolean {
  if (!isRecord(value) || !isString(value.status)) return false;
  const countFields = [
    "result_count",
    "assertion_failure_count",
    "error_count",
    "timeout_count",
    "not_run_count",
    "finding_count",
    "mapping_count",
    "unmapped_requirement_count",
    "location_count",
    "test_case_count",
    "explicitly_covered_requirement_count",
    "candidate_covered_requirement_count",
    "uncovered_requirement_count",
    "coverage_percent",
    "mapped_test_count",
  ];
  return (
    countFields.every(
      (field) => value[field] === undefined || isFiniteNumber(value[field]),
    ) &&
    (value.result_statuses === undefined || isStringArray(value.result_statuses)) &&
    (value.finding_status === undefined || isString(value.finding_status)) &&
    (value.errors === undefined || isStringArray(value.errors)) &&
    (value.warnings === undefined || isStringArray(value.warnings))
  );
}

function isVerificationResult(value: unknown): value is VerificationResult {
  if (
    !isRecord(value) ||
    !isString(value.analysis_id) ||
    !isString(value.report_id) ||
    !isString(value.status) ||
    !isString(value.project_name) ||
    !isRequirementExtraction(value.extraction) ||
    !isAstAnalysisResult(value.ast_analysis) ||
    !Array.isArray(value.requirements_without_code_mappings) ||
    !value.requirements_without_code_mappings.every(isExtractedRequirement) ||
    !isTestRequirementMappingResult(value.test_mappings) ||
    !Array.isArray(value.test_coverage) ||
    !isTestRequirementMappingResult({
      ...value.test_mappings,
      coverage: value.test_coverage,
    }) ||
    !isReportDocument(value.report) ||
    !isRecord(value.analyzer_summaries) ||
    !isRecord(value.raw_analyzer_results) ||
    !isRecord(value.raw_analyzer_results.security) ||
    !isRequirementMappingResult(value.requirement_mappings) ||
    !Array.isArray(value.normalized_evidence) ||
    !value.normalized_evidence.every(isEvidence) ||
    !Array.isArray(value.requirement_assessments) ||
    (value.trust_score !== undefined &&
      value.trust_score !== null &&
      (!isFiniteNumber(value.trust_score) ||
        value.trust_score < 0 ||
        value.trust_score > 100)) ||
    (value.trust_score_note !== undefined &&
      !isString(value.trust_score_note)) ||
    !isStringArray(value.errors) ||
    !isStringArray(value.warnings) ||
    !isRecord(value.reports)
  ) {
    return false;
  }

  const summaries = value.analyzer_summaries;
  const raw = value.raw_analyzer_results;
  const security = raw.security;
  if (!isRecord(security)) return false;
  return (
    ["functional", "static", "security", "mapping", "test_mapping"].every((key) =>
      isAnalyzerSummary(summaries[key]),
    ) &&
    Array.isArray(raw.functional) &&
    raw.functional.every(
      (test) =>
        isRecord(test) &&
        ["PASSED", "FAILED", "ERROR", "TIMEOUT", "NOT_RUN"].includes(
          String(test.status),
        ) &&
        (test.test_id === null || isString(test.test_id)) &&
        (test.requirement_id === null || isString(test.requirement_id)) &&
        isNullableString(test.error_message) &&
        isFiniteNumber(test.execution_duration_seconds) &&
        isString(test.source_file) &&
        isString(test.run_id) &&
        (test.function === undefined ||
          test.function === null ||
          isString(test.function)) &&
        (test.sub_requirement_id === undefined ||
          test.sub_requirement_id === null ||
          isString(test.sub_requirement_id)) &&
        (test.expected_behavior_valid === undefined ||
          test.expected_behavior_valid === null ||
          typeof test.expected_behavior_valid === "boolean"),
    ) &&
    Array.isArray(raw.static) &&
    raw.static.every(isAnalyzerFinding) &&
    isString(security.status) &&
    isString(security.finding_status) &&
    Array.isArray(security.findings) &&
    security.findings.every(isAnalyzerFinding) &&
    (security.error_message === undefined ||
      isNullableString(security.error_message)) &&
    (security.warnings === undefined || isStringArray(security.warnings)) &&
    (raw.mapping === undefined || isRequirementMappingResult(raw.mapping)) &&
    value.requirement_assessments.every(
      (assessment) =>
        isRecord(assessment) &&
        isString(assessment.requirement_id) &&
        isNullableString(assessment.description) &&
        isRequirementStatus(assessment.status) &&
        [
          "supporting_evidence_ids",
          "contradicting_evidence_ids",
          "partially_supporting_evidence_ids",
          "insufficient_evidence_ids",
          "evidence_gaps",
        ].every((field) => isStringArray(assessment[field])) &&
        isString(assessment.explanation) &&
        isString(assessment.recommended_action) &&
        (assessment.sub_requirements === undefined ||
          isStringArray(assessment.sub_requirements)),
    ) &&
    isString(value.reports.self) &&
    isString(value.reports.json) &&
    isString(value.reports.html)
  );
}

function isHealthStatus(value: unknown): value is HealthStatus {
  return (
    isRecord(value) &&
    isString(value.backend_status) &&
    isString(value.application_name) &&
    isStringArray(value.available_modules) &&
    typeof value.authentication_required === "boolean" &&
    isRecord(value.code_execution) &&
    typeof value.code_execution.enabled === "boolean" &&
    typeof value.code_execution.operational === "boolean" &&
    isString(value.code_execution.isolation) &&
    isNullableString(value.code_execution.reason) &&
    isRecord(value.security_analyzer) &&
    isString(value.security_analyzer.name) &&
    typeof value.security_analyzer.available === "boolean"
  );
}

function isReportDocument(value: unknown): value is ReportDocument {
  if (
    !isRecord(value) ||
    !isString(value.report_schema_version) ||
    !isString(value.project_name) ||
    !isString(value.run_id) ||
    !isString(value.run_datetime) ||
    !Array.isArray(value.requirements) ||
    !isRecord(value.analysis_summary) ||
    !isRecord(value.requirement_coverage) ||
    !isRecord(value.verdict_distribution) ||
    !isRequirementMappingResult(value.requirement_mappings)
  ) {
    return false;
  }
  if (
    (value.report_schema_version !== undefined &&
      !isString(value.report_schema_version)) ||
    (value.project_id !== undefined && !isNullableString(value.project_id)) ||
    (value.project_name !== undefined && !isNullableString(value.project_name)) ||
    (value.run_id !== undefined && !isNullableString(value.run_id)) ||
    (value.analysis_id !== undefined && !isNullableString(value.analysis_id)) ||
    (value.run_datetime !== undefined && !isString(value.run_datetime)) ||
    (value.original_requirements !== undefined &&
      !isNullableString(value.original_requirements)) ||
    (value.trust_score !== undefined &&
      value.trust_score !== null &&
      (!isFiniteNumber(value.trust_score) ||
        value.trust_score < 0 ||
        value.trust_score > 100)) ||
    (value.trust_score_note !== undefined &&
      !isString(value.trust_score_note))
  ) {
    return false;
  }
  if (
    value.requirements !== undefined &&
    (!Array.isArray(value.requirements) ||
      !value.requirements.every(
        (requirement) =>
          isRecord(requirement) &&
          isString(requirement.requirement_id) &&
          isRequirementStatus(requirement.status) &&
          (requirement.description === undefined ||
            isNullableString(requirement.description)) &&
          (requirement.sub_requirements === undefined ||
            isStringArray(requirement.sub_requirements)) &&
          (requirement.category === undefined ||
            isString(requirement.category)) &&
          (requirement.ambiguous === undefined ||
            requirement.ambiguous === null ||
            typeof requirement.ambiguous === "boolean"),
      ))
  ) {
    return false;
  }
  const summary = value.analysis_summary;
  const coverage = value.requirement_coverage;
  const numericDistribution = (distribution: unknown) =>
    isRecord(distribution) &&
    Object.values(distribution).every(isFiniteNumber);
  if (
    !isString(summary.analysis_status) ||
    ![
      "requirement_count",
      "evidence_record_count",
      "requirements_with_evidence",
      "requirements_without_evidence",
      "functional_test_count",
      "static_finding_count",
      "security_finding_count",
      "error_count",
      "warning_count",
    ].every((field) => isFiniteNumber(summary[field])) ||
    !numericDistribution(summary.verdict_distribution) ||
    !numericDistribution(summary.functional_test_status_distribution) ||
    ![
      "requirement_count",
      "requirements_with_evidence",
      "requirements_with_functional_tests",
      "requirements_with_code_mapping",
    ].every((field) => isFiniteNumber(coverage[field])) ||
    ![
      "requirements_without_evidence",
      "requirements_without_test_evidence",
      "unmapped_requirement_ids",
    ].every((field) => isStringArray(coverage[field])) ||
    (coverage.evidence_coverage_percent !== null &&
      !isFiniteNumber(coverage.evidence_coverage_percent)) ||
    !numericDistribution(value.verdict_distribution)
  ) {
    return false;
  }
  return true;
}

function parseResponse<T>(
  value: unknown,
  resource: string,
  isExpected: (value: unknown) => value is T,
): T {
  if (!isExpected(value)) {
    throw new Error(`TrustCode returned an incomplete or invalid ${resource} response.`);
  }
  return value;
}

export const api = {
  baseUrl: API_BASE_URL,
  rootUrl: API_ROOT_URL,

  setAccessToken: (token: string | null) => {
    accessToken = token?.trim() || null;
  },

  health: async () =>
    parseResponse(await request("/health"), "health", isHealthStatus),

  extractRequirements: (requirements: string) =>
    request("/requirements/extract", {
      method: "POST",
      body: JSON.stringify({ requirements }),
    }).then((value) =>
      parseResponse(value, "requirement extraction", isRequirementExtraction),
    ),

  analyzeCode: (payload: { requirements: string; source_code: string }) =>
    request("/analyze", {
      method: "POST",
      body: JSON.stringify(payload),
    }).then((value) =>
      parseResponse(value, "code analysis", isCodeAnalysisResult),
    ),

  analyze: (payload: VerifyPayload) =>
    request("/verify", {
      method: "POST",
      body: JSON.stringify(payload),
    }).then((value) =>
      parseResponse(value, "verification", isVerificationResult),
    ),

  analysis: (analysisId: string) =>
    request(`/api/analysis/${encodeURIComponent(analysisId)}`).then(
      (value) => parseResponse(value, "analysis", isVerificationResult),
    ),

  report: (reportId: string) =>
    request(`/api/reports/${encodeURIComponent(reportId)}`).then(
      (value) => parseResponse(value, "report", isReportDocument),
    ),

  reportJson: (reportId: string) =>
    requestBlob(`/api/reports/${encodeURIComponent(reportId)}/json`),

  reportHtml: (reportId: string) =>
    requestText(`/api/reports/${encodeURIComponent(reportId)}/html`),
};
