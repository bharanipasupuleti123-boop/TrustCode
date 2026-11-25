import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("TrustCode API client", () => {
  it("requests and returns the live backend health response", async () => {
    const health = {
      status: "healthy",
      pipeline: "available",
      code_execution: { enabled: false, isolation: "disabled-no-os-sandbox" },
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
      new Response(JSON.stringify({}), {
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

  it("reports a useful message when the backend cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));

    await expect(api.health()).rejects.toThrow(
      `Could not connect to TrustCode API at ${api.baseUrl}. Check that the backend is running.`,
    );
  });
});
