import { useCallback, useEffect, useState } from "react";
import {
  Navigate,
  Route,
  Routes,
  useNavigate,
  useParams,
} from "react-router-dom";
import { api, type HealthStatus, type VerifyPayload } from "./api";
import { Layout } from "./Layout";
import {
  DashboardPage,
  NewVerificationPage,
  ProgressPage,
  ReportsPage,
  RequirementDetailsPage,
  ResultsPage,
} from "./pages";
import { readHistory, readTheme, saveHistoryItem, saveTheme, type Theme } from "./storage";
import type {
  AnalysisHistoryItem,
  VerificationResult,
} from "./types";

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [theme, setTheme] = useState<Theme>(readTheme);
  const [history, setHistory] = useState<AnalysisHistoryItem[]>(readHistory);
  const [historyWarning, setHistoryWarning] = useState<string | null>(null);
  const [authenticationRevision, setAuthenticationRevision] = useState(0);
  const [running, setRunning] = useState(false);
  const [progressError, setProgressError] = useState<string | null>(null);
  const [activeResult, setActiveResult] = useState<VerificationResult | null>(null);
  const [submittedPayload, setSubmittedPayload] = useState<VerifyPayload | null>(null);
  const [restoreDraft, setRestoreDraft] = useState(false);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (restoreDraft) setRestoreDraft(false);
  }, [restoreDraft]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    saveTheme(theme);
  }, [theme]);

  useEffect(() => {
    let active = true;
    const check = () => {
      void api.health().then(
        (value) => {
          if (active) {
            setHealth(value);
            setHealthError(null);
          }
        },
        (error: unknown) => {
          if (active) {
            setHealth(null);
            setHealthError(
              error instanceof Error
                ? error.message
                : "The analysis service health check failed.",
            );
          }
        },
      );
    };
    check();
    const timer = window.setInterval(check, 30_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const rememberResult = useCallback((result: VerificationResult) => {
    setActiveResult(result);
    setSubmittedPayload(null);
    const item: AnalysisHistoryItem = {
      analysisId: result.analysis_id,
      reportId: result.report_id,
      projectName: result.project_name,
      createdAt: new Date().toISOString(),
      requirementCount: result.requirement_assessments.length,
      status: summarizeStatus(result),
      trustScore: result.trust_score ?? null,
    };
    const saved = saveHistoryItem(item);
    setHistory(readHistory());
    setHistoryWarning(
      saved
        ? null
        : "The verification completed, but browser history could not be saved.",
    );
  }, []);

  const updateApiToken = useCallback((token: string) => {
    api.setAccessToken(token);
    setAuthenticationRevision((revision) => revision + 1);
  }, []);

  async function submitVerification(payload: VerifyPayload) {
    setSubmittedPayload(payload);
    setRunning(true);
    setProgressError(null);
    setActiveResult(null);
    setStartedAt(Date.now());
    navigate("/progress");
    try {
      const result = await api.analyze(payload);
      rememberResult(result);
      navigate(`/results/${result.analysis_id}`);
    } catch (error) {
      setProgressError(
        error instanceof Error ? error.message : "Verification request failed.",
      );
    } finally {
      setRunning(false);
    }
  }

  return (
    <Layout
      health={health}
      theme={theme}
      notice={historyWarning}
      onApiTokenChange={updateApiToken}
      onThemeChange={() => setTheme((current) => current === "dark" ? "light" : "dark")}
    >
      <Routes>
        <Route
          path="/"
          element={
            <DashboardPage
              history={history}
            />
          }
        />
        <Route
          path="/verify"
          element={
            <NewVerificationPage
              initialPayload={restoreDraft ? submittedPayload : null}
              onSubmit={submitVerification}
              isRunning={running}
              backendAvailable={Boolean(health)}
              backendError={healthError}
              executionEnabled={Boolean(health?.code_execution.enabled)}
            />
          }
        />
        <Route
          path="/progress"
          element={
            <ProgressPage
              isRunning={running}
              error={progressError}
              startedAt={startedAt}
              hasResult={Boolean(activeResult)}
              onRetry={() => {
                if (submittedPayload) {
                  void submitVerification(submittedPayload);
                } else {
                  navigate("/verify");
                }
              }}
              onEditRequest={() => {
                setRestoreDraft(Boolean(submittedPayload));
                navigate("/verify");
              }}
              onOpenResult={() => {
                if (activeResult) navigate(`/results/${activeResult.analysis_id}`);
              }}
            />
          }
        />
        <Route
          path="/results/:analysisId"
          element={
            <ResultRoute
              cachedResult={activeResult}
              onResult={rememberResult}
              authenticationRevision={authenticationRevision}
            />
          }
        />
        <Route
          path="/results/:analysisId/requirements/:requirementId"
          element={
            <RequirementRoute
              cachedResult={activeResult}
              authenticationRevision={authenticationRevision}
            />
          }
        />
        <Route
          path="/reports"
          element={
            <ReportsPage
              history={history}
              authenticationRevision={authenticationRevision}
            />
          }
        />
        <Route
          path="/reports/:reportId"
          element={
            <ReportRoute
              history={history}
              authenticationRevision={authenticationRevision}
            />
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Layout>
  );
}

function ResultRoute({
  cachedResult,
  onResult,
  authenticationRevision,
}: {
  cachedResult: VerificationResult | null;
  onResult: (result: VerificationResult) => void;
  authenticationRevision: number;
}) {
  const { analysisId = "" } = useParams();
  const [result, setResult] = useState<VerificationResult | null>(
    cachedResult?.analysis_id === analysisId ? cachedResult : null,
  );
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (cachedResult?.analysis_id === analysisId) {
      setResult(cachedResult);
      setError(null);
      return;
    }
    setResult(null);
    setError(null);
    let active = true;
    void api.analysis(analysisId).then(
      (value) => {
        if (active) {
          setResult(value);
          setError(null);
          onResult(value);
        }
      },
      (reason: unknown) => {
        if (active) {
          setResult(null);
          setError(
            reason instanceof Error ? reason.message : "Analysis could not be loaded.",
          );
        }
      },
    );
    return () => {
      active = false;
    };
  }, [analysisId, cachedResult, onResult, authenticationRevision]);

  return <ResultsPage result={result} error={error} />;
}

function RequirementRoute({
  cachedResult,
  authenticationRevision,
}: {
  cachedResult: VerificationResult | null;
  authenticationRevision: number;
}) {
  const { analysisId = "", requirementId = "" } = useParams();
  const [result, setResult] = useState<VerificationResult | null>(
    cachedResult?.analysis_id === analysisId ? cachedResult : null,
  );
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (cachedResult?.analysis_id === analysisId) {
      setResult(cachedResult);
      setError(null);
      return;
    }
    setResult(null);
    setError(null);
    let active = true;
    void api.analysis(analysisId).then(
      (value) => {
        if (active) {
          setResult(value);
          setError(null);
        }
      },
      (reason: unknown) =>
        {
          if (active) {
            setResult(null);
            setError(
              reason instanceof Error
                ? reason.message
                : "Analysis could not be loaded.",
            );
          }
        },
    );
    return () => {
      active = false;
    };
  }, [analysisId, cachedResult, authenticationRevision]);

  return (
    <RequirementDetailsPage
      result={result}
      requirementId={requirementId}
      error={error}
    />
  );
}

function ReportRoute({
  history,
  authenticationRevision,
}: {
  history: AnalysisHistoryItem[];
  authenticationRevision: number;
}) {
  const { reportId = "" } = useParams();
  const entry = history.find((item) => item.reportId === reportId);
  return <ReportsPage
    history={history}
    selectedReportId={reportId}
    projectName={entry?.projectName}
    analysisId={entry?.analysisId}
    authenticationRevision={authenticationRevision}
  />;
}

function summarizeStatus(result: VerificationResult) {
  const statuses = result.requirement_assessments.map((item) => item.status);
  if (statuses.length === 0) return "UNKNOWN";
  if (statuses.every((status) => status === "SATISFIED")) return "SATISFIED";
  if (statuses.some((status) => status === "NOT_SATISFIED")) return "NOT_SATISFIED";
  if (statuses.some((status) => status === "PARTIALLY_SATISFIED")) {
    return "PARTIALLY_SATISFIED";
  }
  return "UNKNOWN";
}
