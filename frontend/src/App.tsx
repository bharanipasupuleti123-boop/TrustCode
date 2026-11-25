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
import { readHistory, saveHistoryItem } from "./storage";
import type {
  AnalysisHistoryItem,
  VerificationResult,
} from "./types";

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [history, setHistory] = useState<AnalysisHistoryItem[]>(readHistory);
  const [running, setRunning] = useState(false);
  const [progressError, setProgressError] = useState<string | null>(null);
  const [activeResult, setActiveResult] = useState<VerificationResult | null>(null);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const navigate = useNavigate();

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
              error instanceof Error ? error.message : "API is unavailable.",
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

  async function submitVerification(payload: VerifyPayload) {
    setRunning(true);
    setProgressError(null);
    setActiveResult(null);
    setStartedAt(Date.now());
    navigate("/progress");
    try {
      const result = await api.analyze(payload);
      setActiveResult(result);
      const item: AnalysisHistoryItem = {
        analysisId: result.analysis_id,
        reportId: result.report_id,
        projectName: result.project_name,
        createdAt: new Date().toISOString(),
        requirementCount: result.requirement_assessments.length,
        status: summarizeStatus(result),
      };
      saveHistoryItem(item);
      setHistory(readHistory());
      navigate(`/results/${result.analysis_id}`);
    } catch (error) {
      setProgressError(
        error instanceof Error ? error.message : "Verification request failed.",
      );
    } finally {
      setRunning(false);
    }
  }

  const rememberResult = useCallback((result: VerificationResult) => {
    setActiveResult(result);
    const item: AnalysisHistoryItem = {
      analysisId: result.analysis_id,
      reportId: result.report_id,
      projectName: result.project_name,
      createdAt: new Date().toISOString(),
      requirementCount: result.requirement_assessments.length,
      status: summarizeStatus(result),
    };
    saveHistoryItem(item);
    setHistory(readHistory());
  }, []);

  return (
    <Layout health={health} healthError={healthError}>
      <Routes>
        <Route
          path="/"
          element={
            <DashboardPage
              health={health}
              history={history}
            />
          }
        />
        <Route
          path="/verify"
          element={
            <NewVerificationPage
              onSubmit={submitVerification}
              isRunning={running}
              backendAvailable={Boolean(health)}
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
              onRetry={() => navigate("/verify")}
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
            />
          }
        />
        <Route
          path="/results/:analysisId/requirements/:requirementId"
          element={
            <RequirementRoute
              cachedResult={activeResult}
            />
          }
        />
        <Route
          path="/reports"
          element={<ReportsPage history={history} />}
        />
        <Route
          path="/reports/:reportId"
          element={<ReportRoute history={history} />}
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Layout>
  );
}

function ResultRoute({
  cachedResult,
  onResult,
}: {
  cachedResult: VerificationResult | null;
  onResult: (result: VerificationResult) => void;
}) {
  const { analysisId = "" } = useParams();
  const [result, setResult] = useState<VerificationResult | null>(
    cachedResult?.analysis_id === analysisId ? cachedResult : null,
  );
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (cachedResult?.analysis_id === analysisId) {
      setResult(cachedResult);
      return;
    }
    let active = true;
    void api.analysis(analysisId).then(
      (value) => {
        if (active) {
          setResult(value);
          onResult(value);
        }
      },
      (reason: unknown) => {
        if (active) {
          setError(
            reason instanceof Error ? reason.message : "Analysis could not be loaded.",
          );
        }
      },
    );
    return () => {
      active = false;
    };
  }, [analysisId, cachedResult, onResult]);

  return <ResultsPage result={result} error={error} />;
}

function RequirementRoute({
  cachedResult,
}: {
  cachedResult: VerificationResult | null;
}) {
  const { analysisId = "", requirementId = "" } = useParams();
  const [result, setResult] = useState<VerificationResult | null>(
    cachedResult?.analysis_id === analysisId ? cachedResult : null,
  );
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (cachedResult?.analysis_id === analysisId) {
      setResult(cachedResult);
      return;
    }
    let active = true;
    void api.analysis(analysisId).then(
      (value) => active && setResult(value),
      (reason: unknown) =>
        active &&
        setError(
          reason instanceof Error ? reason.message : "Analysis could not be loaded.",
        ),
    );
    return () => {
      active = false;
    };
  }, [analysisId, cachedResult]);

  return (
    <RequirementDetailsPage
      result={result}
      requirementId={requirementId}
      error={error}
    />
  );
}

function ReportRoute({ history }: { history: AnalysisHistoryItem[] }) {
  const { reportId = "" } = useParams();
  const entry = history.find((item) => item.reportId === reportId);
  return <ReportsPage
    history={history}
    selectedReportId={reportId}
    projectName={entry?.projectName}
    analysisId={entry?.analysisId}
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
