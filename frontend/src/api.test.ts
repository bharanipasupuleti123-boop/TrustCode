import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";

function validExtraction() {
  return {
    original_input: "Sort the values.",
    requirements: [
      {
        requirement_id: "REQ-001",
        original_text: "Sort the values.",
        atomic_text: "Sort the values.",
        priority: "MEDIUM",
        is_ambiguous: false,
        ambiguity_reason: null,
        keywords: ["sort", "values"],
        index: 1,
      },
    ],
    total_requirements: 1,
    ambiguous_count: 0,
    error: null,
  };
}

function validTestMappings() {
  return {
    total_requirements: 1,
    total_test_cases: 0,
    mappings: [],
    requirements_to_tests: { "REQ-001": [] },
    tests_to_requirements: {},
    coverage: [
      {
        requirement_id: "REQ-001",
        test_ids: [],
        explicit_test_ids: [],
        inferred_candidate_test_ids: [],
        mapping_status: "uncovered",
      },
    ],
    explicitly_referenced_requirement_ids: [],
    candidate_only_requirement_ids: [],
    covered_requirement_ids: [],
    uncovered_requirement_ids: ["REQ-001"],
    coverage_ratio: 0,
    coverage_percent: 0,
  };
}

function validCodeAnalysis() {
  const location = {
    node_type: "function",
    name: "sort_values",
    line: 1,
    end_line: 2,
    file_path: "submission.py",
    qualified_name: "sort_values",
    docstring: "Sort values in descending order.",
    identifiers: ["sort_values", "sorted"],
    column: 0,
    end_column: 40,
  };
  return {
    extraction: validExtraction(),
    ast_analysis: {
      file_path: "submission.py",
      parsed: true,
      error: null,
      locations: [location],
    },
    requirement_mappings: {
      parsed: true,
      error: null,
      file_path: "submission.py",
      locations: [location],
      mappings: [
        {
          requirement_id: "REQ-001",
          locations: [location],
          matched_keywords: ["sort", "values"],
          score: 2,
          confidence: 1,
          mapping_type: "candidate",
          has_evidence: true,
        },
      ],
      unmapped_requirement_ids: [],
    },
    requirements_without_code_mappings: [],
  };
}

function validVerificationResult() {
  const mapping = {
    parsed: true,
    error: null,
    locations: [],
    mappings: [],
    unmapped_requirement_ids: [],
  };
  return {
    analysis_id: "a".repeat(32),
    report_id: "a".repeat(32),
    status: "completed",
    project_name: "sample",
    extraction: validExtraction(),
    ast_analysis: { file_path: "submission.py", parsed: true, error: null, locations: [] },
    requirements_without_code_mappings: [],
    test_mappings: validTestMappings(),
    test_coverage: validTestMappings().coverage,
    report: validReport(),
    analyzer_summaries: {
      functional: { status: "COMPLETED" },
      static: { status: "COMPLETED" },
      security: { status: "COMPLETED" },
      mapping: { status: "COMPLETED" },
      test_mapping: { status: "COMPLETED", test_case_count: 0 },
    },
    raw_analyzer_results: {
      functional: [],
      static: [{
        evidence_type: "AST",
        source_tool: "TrustCode Static Analyzer",
        source_tool_version: "1.0",
        finding: "Function definition observed.",
        file: "submission.py",
        line_start: 1,
        line_end: 2,
        severity: "INFO",
        relationship: "OBSERVES",
        requirement_id: null,
      }],
      security: {
        status: "COMPLETED",
        finding_status: "FINDINGS_FOUND",
        findings: [{
          evidence_type: "SECURITY",
          source_tool: "Bandit",
          source_tool_version: "1.9.4",
          test_id: "B307",
          rule_id: "B307",
          finding: "Use of eval detected.",
          file: "submission.py",
          line_start: 1,
          line_end: 1,
          severity: "HIGH",
          confidence: "MEDIUM",
          relationship: "OBSERVES",
          requirement_id: null,
          code_snippet: "eval(value)",
        }],
      },
    },
    requirement_mappings: mapping,
    normalized_evidence: [],
    requirement_assessments: [],
    errors: [],
    warnings: [],
    reports: {
      self: "/api/reports/id",
      json: "/api/reports/id/json",
      html: "/api/reports/id/html",
    },
  };
}

function validReport() {
  const distribution = {
    SATISFIED: 0,
    PARTIALLY_SATISFIED: 0,
    NOT_SATISFIED: 0,
    UNKNOWN: 0,
  };
  return {
    report_schema_version: "1.0",
    project_id: "sample",
    project_name: "sample",
    run_id: "a".repeat(32),
    analysis_id: "a".repeat(32),
    run_datetime: "2025-01-01T00:00:00Z",
    original_requirements: "One requirement.",
    analysis_summary: {
      analysis_status: "COMPLETED",
      requirement_count: 0,
      evidence_record_count: 0,
      requirements_with_evidence: 0,
      requirements_without_evidence: 0,
      functional_test_count: 0,
      static_finding_count: 0,
      security_finding_count: 0,
      verdict_distribution: distribution,
      functional_test_status_distribution: {},
      error_count: 0,
      warning_count: 0,
    },
    requirement_coverage: {
      requirement_count: 0,
      requirements_with_evidence: 0,
      requirements_without_evidence: [],
      evidence_coverage_percent: null,
      requirements_with_functional_tests: 0,
      requirements_without_test_evidence: [],
      requirements_with_code_mapping: 0,
      unmapped_requirement_ids: [],
    },
    verdict_distribution: distribution,
    requirements: [],
    requirement_mappings: {
      parsed: true,
      error: null,
      locations: [],
      mappings: [],
      unmapped_requirement_ids: [],
    },
  };
}

afterEach(() => {
  api.setAccessToken(null);
  vi.unstubAllGlobals();
});

describe("TrustCode API client", () => {
  it("uses a versioned API base URL", () => {
    expect(api.baseUrl).toMatch(/\/api\/v1$/);
  });

  it("requests and returns the live backend health response", async () => {
    const health = {
      backend_status: "healthy",
      application_name: "TrustCode",
      available_modules: ["requirement_extraction", "evidence_fusion"],
      authentication_required: false,
      code_execution: {
        enabled: false,
        operational: false,
        isolation: "disabled-no-supported-sandbox",
        reason: "Isolated code execution is unavailable on this service.",
      },
      security_analyzer: { name: "bandit", available: false },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(health), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(api.health()).resolves.toEqual(health);
    expect(fetchMock).toHaveBeenCalledWith(
      `${api.baseUrl}/health`,
      expect.objectContaining({ headers: { Accept: "application/json" } }),
    );
  });

  it("calls the requirement extraction endpoint and validates its response", async () => {
    const result = validExtraction();
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(result), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(api.extractRequirements(result.original_input)).resolves.toEqual(result);
    expect(fetchMock).toHaveBeenCalledWith(
      `${api.baseUrl}/requirements/extract`,
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ requirements: result.original_input }),
      }),
    );
  });

  it("rejects malformed requirement extraction responses", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ requirements: "not an array" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(api.extractRequirements("Sort values.")).rejects.toThrow(
      "incomplete or invalid requirement extraction response",
    );
  });

  it("calls code analysis and validates AST and candidate mapping data", async () => {
    const result = validCodeAnalysis();
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(result), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(api.analyzeCode({
      requirements: result.extraction.original_input,
      source_code: "def sort_values(values): return sorted(values)\n",
    })).resolves.toEqual(result);
    expect(fetchMock).toHaveBeenCalledWith(
      `${api.baseUrl}/analyze`,
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("sends verification input with scopes to the analysis endpoint", async () => {
    const payload = {
      project_name: "sample",
      requirements: "Return the input value.",
      source_code: "def echo(value):\n    return value\n",
      test_cases: [],
      requirement_scopes: { "REQ-001": ["result"] },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(validVerificationResult()), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.analyze(payload);

    expect(fetchMock).toHaveBeenCalledWith(
      `${api.baseUrl}/verify`,
      expect.objectContaining({
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
      }),
    );
  });

  it("accepts each of the four backend verification statuses", async () => {
    const statuses = [
      "SATISFIED",
      "PARTIALLY_SATISFIED",
      "NOT_SATISFIED",
      "UNKNOWN",
    ] as const;
    const requirementAssessments = statuses.map((status, index) => ({
      requirement_id: `REQ-00${index + 1}`,
      description: `Requirement ${index + 1}`,
      status,
      supporting_evidence_ids: [],
      contradicting_evidence_ids: [],
      partially_supporting_evidence_ids: [],
      insufficient_evidence_ids: [],
      explanation: "Status supplied by the backend.",
      evidence_gaps: [],
      recommended_action: "Review evidence.",
    }));
    const result = {
      ...validVerificationResult(),
      requirement_assessments: requirementAssessments,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(result), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(api.analyze({
      project_name: "sample",
      requirements: "Four outcomes.",
      source_code: "pass\n",
      test_cases: [],
    })).resolves.toMatchObject({
      requirement_assessments: requirementAssessments,
    });
  });

  it("sends a session bearer token with authenticated requests", async () => {
    api.setAccessToken("  session-token  ");
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(validVerificationResult()), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.analyze({
      project_name: "sample",
      requirements: "Return the input value.",
      source_code: "def echo(value):\n    return value\n",
      test_cases: [],
    });

    expect(fetchMock).toHaveBeenCalledWith(
      `${api.baseUrl}/verify`,
      expect.objectContaining({
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          Authorization: "Bearer session-token",
        },
      }),
    );
  });

  it("uses the bearer token for report downloads and HTML retrieval", async () => {
    api.setAccessToken("session-token");
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response('{"ok":true}', { status: 200 }))
      .mockResolvedValueOnce(new Response("<html>report</html>", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const jsonReport = await api.reportJson("report-1");
    const htmlReport = await api.reportHtml("report-1");

    expect(await jsonReport.text()).toBe('{"ok":true}');
    expect(htmlReport).toBe("<html>report</html>");
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      `${api.rootUrl}/api/reports/report-1/json`,
      expect.objectContaining({
        headers: {
          Accept: "application/json",
          Authorization: "Bearer session-token",
        },
      }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      `${api.rootUrl}/api/reports/report-1/html`,
      expect.objectContaining({
        headers: {
          Accept: "text/html",
          Authorization: "Bearer session-token",
        },
      }),
    );
  });

  it("rejects incomplete successful responses with a useful diagnostic", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({}), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(api.analyze({
      project_name: "sample",
      requirements: "Return the input value.",
      source_code: "def echo(value):\n    return value\n",
      test_cases: [],
    })).rejects.toThrow("incomplete or invalid verification response");
  });

  it("handles non-JSON and malformed API error bodies", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response("not JSON", { status: 502 }))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ error: { details: "unexpected" } }), {
          status: 422,
          headers: { "Content-Type": "application/json" },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);

    await expect(api.health()).rejects.toThrow("Request failed (502).");
    await expect(api.health()).rejects.toThrow("Request failed (422).");
  });

  it("shows a rate-limit retry delay when the backend provides one", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "verification_rate_limit",
              message: "The verification request limit has been reached.",
            },
          }),
          { status: 429, headers: { "Retry-After": "42" } },
        ),
      ),
    );

    await expect(api.health()).rejects.toThrow("Retry in 42 seconds.");
  });

  it("validates the generated report shape before displaying it", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(validReport()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ requirements: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);

    await expect(api.report("report-1")).resolves.toMatchObject({
      report_schema_version: "1.0",
      requirements: [],
    });
    await expect(api.report("report-2")).rejects.toThrow(
      "incomplete or invalid report response",
    );
  });

  it("reports a clear message when the analysis service cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));

    await expect(api.health()).rejects.toThrow(
      "TrustCode could not reach the analysis service. Check your connection or try again shortly.",
    );
  });

  it("reports a distinct timeout message when the API request expires", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new DOMException("expired", "TimeoutError")),
    );

    await expect(api.health()).rejects.toThrow("request exceeded the client time limit");
  });
});
