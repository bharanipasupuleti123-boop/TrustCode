import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";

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
    analyzer_summaries: {
      functional: { status: "COMPLETED" },
      static: { status: "COMPLETED" },
      security: { status: "COMPLETED" },
      mapping: { status: "COMPLETED" },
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
  it("requests and returns the live backend health response", async () => {
    const health = {
      status: "healthy",
      api: "available",
      pipeline: "available",
      authentication_required: false,
      sandbox_available: false,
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
      `${api.baseUrl}/api/health`,
      expect.objectContaining({ headers: { Accept: "application/json" } }),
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
      `${api.baseUrl}/api/analyze`,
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
      `${api.baseUrl}/api/analyze`,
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
      `${api.baseUrl}/api/reports/report-1/json`,
      expect.objectContaining({
        headers: {
          Accept: "application/json",
          Authorization: "Bearer session-token",
        },
      }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      `${api.baseUrl}/api/reports/report-1/html`,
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
});
