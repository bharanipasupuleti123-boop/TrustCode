export type RequirementStatus =
  | "SATISFIED"
  | "PARTIALLY_SATISFIED"
  | "NOT_SATISFIED"
  | "UNKNOWN";

export interface TestResult {
  test_id: string | null;
  requirement_id: string | null;
  sub_requirement_id?: string | null;
  status: "PASSED" | "FAILED" | "ERROR" | "TIMEOUT" | "NOT_RUN";
  expected_output: unknown;
  actual_output: unknown;
  error_message: string | null;
  execution_duration_seconds: number;
  source_file: string;
  run_id: string;
  function?: string | null;
  expected_behavior_valid?: boolean | null;
}

export interface CodeLocation {
  node_type: string;
  name: string;
  line: number;
  end_line?: number | null;
  file_path?: string;
  qualified_name?: string;
  docstring?: string;
  identifiers?: string[];
  column?: number | null;
  end_column?: number | null;
}

export interface ExtractedRequirement {
  requirement_id: string;
  original_text: string;
  atomic_text: string;
  priority: "HIGH" | "MEDIUM" | "LOW";
  is_ambiguous: boolean;
  ambiguity_reason: string | null;
  keywords: string[];
  index: number;
}

export interface RequirementExtraction {
  original_input: string;
  requirements: ExtractedRequirement[];
  total_requirements: number;
  ambiguous_count: number;
  error: string | null;
}

export interface CodeAnalysisResult {
  extraction: RequirementExtraction;
  ast_analysis: ASTAnalysisResult;
  requirement_mappings: RequirementMappingResult;
  requirements_without_code_mappings: ExtractedRequirement[];
}

export interface ASTAnalysisResult {
  file_path: string;
  parsed: boolean;
  error: string | null;
  locations: CodeLocation[];
}

export interface RequirementMapping {
  requirement_id: string;
  locations: CodeLocation[];
  matched_keywords: string[];
  score: number;
  confidence?: number;
  mapping_type?: "candidate";
  has_evidence: boolean;
}

export interface RequirementMappingResult {
  parsed: boolean;
  error: string | null;
  locations: CodeLocation[];
  mappings: RequirementMapping[];
  unmapped_requirement_ids: string[];
}

export interface Evidence {
  evidence_id: string;
  requirement_id: string | null;
  evidence_type: string;
  source_tool: string | null;
  source_tool_version?: string | null;
  finding: string | null;
  relationship: string;
  file: string | null;
  function?: string | null;
  line_start: number | null;
  line_end: number | null;
  severity: string | null;
  confidence?: string | number | null;
  sub_requirement_id?: string | null;
  test_id?: string | null;
  tool_finding?: Record<string, unknown>;
}

export interface AnalyzerFinding extends Omit<Evidence, "evidence_id"> {
  evidence_id?: string;
  rule_id?: string;
  code_snippet?: string | null;
}

export interface RequirementAssessment {
  requirement_id: string;
  description: string | null;
  sub_requirements?: string[];
  status: RequirementStatus;
  supporting_evidence_ids: string[];
  contradicting_evidence_ids: string[];
  partially_supporting_evidence_ids: string[];
  insufficient_evidence_ids: string[];
  explanation: string;
  evidence_gaps: string[];
  recommended_action: string;
}

export interface AnalyzerSummary {
  status: string;
  result_count?: number;
  result_statuses?: string[];
  assertion_failure_count?: number;
  error_count?: number;
  timeout_count?: number;
  not_run_count?: number;
  finding_count?: number;
  mapping_count?: number;
  unmapped_requirement_count?: number;
  location_count?: number;
  test_case_count?: number;
  explicitly_covered_requirement_count?: number;
  candidate_covered_requirement_count?: number;
  uncovered_requirement_count?: number;
  coverage_percent?: number;
  test_mapping_coverage_percent?: number | null;
  mapped_test_count?: number;
  finding_status?: string;
  errors?: string[];
  warnings?: string[];
}

export interface TestRequirementMapping {
  test_id: string;
  requirement_ids: string[];
  mapping_type: "explicit" | "inferred" | "unmapped";
  matched_keywords: string[];
  confidence: number;
}

export interface RequirementTestCoverage {
  requirement_id: string;
  test_ids: string[];
  explicit_test_ids: string[];
  inferred_candidate_test_ids: string[];
  mapping_status: "explicit_reference" | "candidate_only" | "uncovered";
}

export interface TestRequirementMappingResult {
  total_requirements: number;
  total_test_cases: number;
  mappings: TestRequirementMapping[];
  requirements_to_tests: Record<string, string[]>;
  tests_to_requirements: Record<string, string[]>;
  coverage: RequirementTestCoverage[];
  explicitly_referenced_requirement_ids: string[];
  candidate_only_requirement_ids: string[];
  covered_requirement_ids: string[];
  uncovered_requirement_ids: string[];
  coverage_ratio: number;
  coverage_percent: number;
}

export interface VerificationResult {
  analysis_id: string;
  report_id: string;
  status: string;
  project_name: string;
  extraction: RequirementExtraction;
  ast_analysis: ASTAnalysisResult;
  requirements_without_code_mappings: ExtractedRequirement[];
  test_mappings: TestRequirementMappingResult;
  test_coverage: RequirementTestCoverage[];
  report: ReportDocument;
  analyzer_summaries: Record<string, AnalyzerSummary>;
  raw_analyzer_results: {
    functional: TestResult[];
    static: AnalyzerFinding[];
    security: {
      status: string;
      finding_status: string;
      findings: AnalyzerFinding[];
      error_message?: string | null;
      warnings?: string[];
    };
    mapping?: RequirementMappingResult;
  };
  requirement_mappings: RequirementMappingResult;
  normalized_evidence: Evidence[];
  requirement_assessments: RequirementAssessment[];
  trust_score?: number | null;
  trust_score_note?: string;
  errors: string[];
  warnings: string[];
  reports: {
    self: string;
    json: string;
    html: string;
  };
}

export interface ReportDocument {
  report_schema_version?: string;
  project_id?: string | null;
  project_name?: string | null;
  run_id?: string | null;
  analysis_id?: string | null;
  run_datetime?: string;
  original_requirements?: string | null;
  analysis_summary?: {
    analysis_status: string;
    requirement_count: number;
    evidence_record_count: number;
    requirements_with_evidence: number;
    requirements_without_evidence: number;
    functional_test_count: number;
    static_finding_count: number;
    security_finding_count: number;
    mapped_test_count?: number;
    test_mapping_coverage_percent?: number | null;
    verdict_distribution: Record<RequirementStatus, number>;
    functional_test_status_distribution: Record<string, number>;
    error_count: number;
    warning_count: number;
  };
  requirement_coverage?: {
    requirement_count: number;
    requirements_with_evidence: number;
    requirements_without_evidence: string[];
    evidence_coverage_percent: number | null;
    known_requirement_count?: number;
    unknown_requirement_count?: number;
    known_status_coverage_percent?: number | null;
    contradictory_finding_count?: number;
    requirements_with_functional_tests: number;
    requirements_without_test_evidence: string[];
    requirements_with_code_mapping: number;
    unmapped_requirement_ids: string[];
  };
  verdict_distribution?: Record<RequirementStatus, number>;
  contradictory_finding_count?: number;
  known_requirement_count?: number;
  unknown_requirement_count?: number;
  known_status_coverage_percent?: number | null;
  known_evidence_coverage_percent?: number | null;
  requirements?: {
    requirement_id: string;
    index?: number | null;
    category?: string;
    category_source?: string;
    ambiguous?: boolean | null;
    description?: string | null;
    status: RequirementStatus;
    sub_requirements?: string[];
    supporting_evidence?: Evidence[];
    contradicting_evidence?: Evidence[];
    partially_supporting_evidence?: Evidence[];
    insufficient_evidence?: Evidence[];
    functional_test_results?: Evidence[];
    static_analysis_findings?: Evidence[];
    security_findings?: Evidence[];
    evidence_gaps?: string[];
    explanation?: string;
    recommended_developer_action?: string;
  }[];
  functional_test_results?: Evidence[];
  static_analysis_findings?: Evidence[];
  security_findings?: Evidence[];
  unmapped_requirements?: {
    requirement_id: string;
    description?: string | null;
    category?: string;
  }[];
  requirements_without_test_evidence?: {
    requirement_id: string;
    description?: string | null;
    status: RequirementStatus;
  }[];
  unknown_or_incomplete_evidence?: {
    unknown_requirements: {
      requirement_id: string;
      description?: string | null;
      evidence_gaps: string[];
    }[];
    insufficient_evidence: Evidence[];
    incomplete_analyzers: { analyzer: string; status: string }[];
    analysis_errors: string[];
    analysis_warnings: string[];
  };
  conflicting_evidence?: {
    requirement_id: string;
    supporting_evidence_ids: string[];
    contradicting_evidence_ids: string[];
  }[];
  limitations?: string[];
  recommended_next_actions?: {
    requirement_id: string | null;
    action: string;
    basis: string;
  }[];
  requirement_mappings?: RequirementMappingResult;
  test_mappings?: TestRequirementMappingResult;
  test_coverage?: RequirementTestCoverage[];
  trust_score?: number | null;
  trust_score_note?: string;
}

export interface AnalysisHistoryItem {
  analysisId: string;
  reportId: string;
  projectName: string;
  createdAt: string;
  requirementCount: number;
  status: string;
  trustScore?: number | null;
}

export interface ApiErrorPayload {
  error?: {
    code?: string;
    message?: string;
    details?: { location?: string[]; message?: string }[];
  };
}
