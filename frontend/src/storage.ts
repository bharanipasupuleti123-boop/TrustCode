import type { AnalysisHistoryItem } from "./types";

const STORAGE_KEY = "trustcode.analysis-history.v1";
const THEME_STORAGE_KEY = "trustcode.theme.v1";
const MAX_HISTORY = 40;

export type Theme = "light" | "dark";

export function readTheme(): Theme {
  try {
    return localStorage.getItem(THEME_STORAGE_KEY) === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

export function saveTheme(theme: Theme): void {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Theme still applies for the current session when storage is unavailable.
  }
}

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
    typeof item.status === "string" &&
    (item.trustScore === undefined ||
      item.trustScore === null ||
      (typeof item.trustScore === "number" &&
        Number.isFinite(item.trustScore) &&
        item.trustScore >= 0 &&
        item.trustScore <= 100))
  );
}
