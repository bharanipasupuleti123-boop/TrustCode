import { afterEach, describe, expect, it, vi } from "vitest";
import { saveHistoryItem } from "./storage";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("verification history storage", () => {
  it("reports storage write failures instead of throwing after verification", () => {
    vi.stubGlobal("localStorage", {
      getItem: vi.fn().mockReturnValue(null),
      setItem: vi.fn(() => {
        throw new DOMException("Quota exceeded", "QuotaExceededError");
      }),
    });

    expect(
      saveHistoryItem({
        analysisId: "analysis-1",
        reportId: "report-1",
        projectName: "Sample",
        createdAt: "2025-01-01T00:00:00.000Z",
        requirementCount: 1,
        status: "UNKNOWN",
      }),
    ).toBe(false);
  });
});
