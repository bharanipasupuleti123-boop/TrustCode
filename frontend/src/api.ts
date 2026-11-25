import type {
  ApiErrorPayload,
  ReportDocument,
  VerificationResult,
} from "./types";

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export interface VerifyPayload {
  project_name: string;
  requirements: string;
  source_code: string;
  test_cases: {
    test_id: string;
    requirement_id?: string;
    sub_requirement_id?: string;
    function: string;
    args: unknown[];
    expected: unknown;
    expected_behavior_valid?: boolean;
  }[];
  requirement_scopes?: Record<string, string[]>;
  configuration?: {
    test_timeout?: number;
    security_timeout?: number;
  };
}

export interface HealthStatus {
  status: string;
  pipeline: string;
  code_execution: {
    enabled: boolean;
    isolation: string;
  };
  security_analyzer: {
    name: string;
    available: boolean;
  };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...init?.headers,
      },
    });
  } catch {
    throw new Error(
      `Could not connect to TrustCode API at ${API_BASE_URL}. Check that the backend is running.`,
    );
  }

  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiErrorPayload;
    const details = body.error?.details
      ?.map((item) => item.message)
      .filter(Boolean)
      .join(" ");
    throw new Error(
      [body.error?.message ?? `Request failed (${response.status}).`, details]
        .filter(Boolean)
        .join(" "),
    );
  }
  return (await response.json()) as T;
}

export const api = {
  baseUrl: API_BASE_URL,

  health: () => request<HealthStatus>("/api/health"),

  analyze: (payload: VerifyPayload) =>
    request<VerificationResult>("/api/analyze", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  analysis: (analysisId: string) =>
    request<VerificationResult>(`/api/analysis/${encodeURIComponent(analysisId)}`),

  report: (reportId: string) =>
    request<ReportDocument>(
      `/api/reports/${encodeURIComponent(reportId)}`,
    ),

  reportJsonUrl: (reportId: string) =>
    `${API_BASE_URL}/api/reports/${encodeURIComponent(reportId)}/json`,

  reportHtmlUrl: (reportId: string) =>
    `${API_BASE_URL}/api/reports/${encodeURIComponent(reportId)}/html`,
};
