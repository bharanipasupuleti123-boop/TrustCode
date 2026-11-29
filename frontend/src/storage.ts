import type { AnalysisHistoryItem } from "./types";

const STORAGE_KEY = "trustcode.analysis-history.v1";
const MAX_HISTORY = 40;

export function readHistory(): AnalysisHistoryItem[] {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (!stored) return [];
    const parsed: unknown = JSON.parse(stored);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isHistoryItem).slice(0, MAX_HISTORY);
  } catch {
    return [];
  }
}

export function saveHistoryItem(item: AnalysisHistoryItem): boolean {
  try {
    const history = readHistory().filter(
      (existing) => existing.analysisId !== item.analysisId,
    );
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify([item, ...history].slice(0, MAX_HISTORY)),
    );
    return true;
  } catch {
    return false;
  }
}

function isHistoryItem(value: unknown): value is AnalysisHistoryItem {
  if (typeof value !== "object" || value === null) return false;
  const item = value as Record<string, unknown>;
  return (
    typeof item.analysisId === "string" &&
    typeof item.reportId === "string" &&
    typeof item.projectName === "string" &&
    typeof item.createdAt === "string" &&
    typeof item.requirementCount === "number" &&
    typeof item.status === "string"
  );
}
