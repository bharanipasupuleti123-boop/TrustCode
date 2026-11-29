import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Circle,
  Clock3,
  FileCheck2,
  GitBranch,
  ListChecks,
  LoaderCircle,
  ScanSearch,
  Shield,
  Sparkles,
  Workflow,
} from "lucide-react";
import { ErrorBanner, PageHeading } from "../components";

const stages = [
  { title: "Requirements extraction", detail: "Split the submitted text into requirement records.", icon: ListChecks },
  { title: "Requirement mapping", detail: "Match keywords to AST locations for navigation (not proof).", icon: GitBranch },
  { title: "Functional tests", detail: "Execute the supplied test cases in worker processes.", icon: CheckCircle2 },
  { title: "Static analysis", detail: "Inspect Python source structure without executing it.", icon: ScanSearch },
  { title: "Security analysis", detail: "Run the configured security analyzer when available.", icon: Shield },
  { title: "Evidence normalization", detail: "Normalize analyzer output into shared evidence records.", icon: Workflow },
  { title: "Evidence fusion", detail: "Assess each requirement from explicitly mapped evidence.", icon: Sparkles },
  { title: "Report generation", detail: "Create traceable JSON and HTML reports.", icon: FileCheck2 },
];

export function ProgressPage({
  isRunning,
  error,
  startedAt,
  hasResult,
  onRetry,
  onOpenResult,
}: {
  isRunning: boolean;
  error: string | null;
  startedAt: number | null;
  hasResult: boolean;
  onRetry: () => void;
  onOpenResult: () => void;
}) {
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    if (!isRunning || startedAt === null) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [isRunning, startedAt]);

  const elapsed =
    startedAt === null ? 0 : Math.max(0, Math.round((now - startedAt) / 1000));

  return (
    <div className="page-stack">
      <PageHeading
        eyebrow="VERIFICATION"
        title={isRunning ? "Verification in progress" : error ? "Verification could not complete" : "No active verification"}
        description={
          isRunning
            ? "Your request is being processed by the TrustCode backend."
            : error
              ? "The API returned an error. Review the message and try again."
              : "Start a verification from the project form to see its execution status."
        }
      />

      {error && <ErrorBanner message={error} />}

      <section className={`progress-summary ${error ? "progress-failed" : ""}`}>
        <div className="progress-summary-icon">
          {isRunning ? <LoaderCircle size={23} className="spin" /> : error ? <AlertCircle size={23} /> : <Clock3 size={23} />}
        </div>
        <div className="progress-summary-text">
          <strong>{isRunning ? "Waiting for the backend response" : error ? "No result was saved for this request" : "Ready when you are"}</strong>
          <span>
            {isRunning
              ? `Elapsed time: ${elapsed}s · The API returns results after the pipeline completes.`
              : error
                ? "Your source is not retained by the frontend."
                : "Submit requirements and Python source to begin."}
          </span>
        </div>
        {!isRunning && (
          <Link className="button button-secondary button-sm" to="/verify">
            <ArrowLeft size={15} /> New verification
          </Link>
        )}
      </section>

      <div className="stage-disclaimer">
        <Circle size={15} />
        The current API does not stream internal stage events. Stage indicators remain unconfirmed until a complete result is returned; no percentage or stage completion is inferred.
      </div>

      <section className="stage-list" aria-label="Verification pipeline stages">
        {stages.map((stage, index) => {
          const Icon = stage.icon;
          return (
            <div className="stage-row" key={stage.title}>
              <div className={`stage-indicator ${isRunning && index === 0 ? "stage-indicator-active" : ""}`}>
                {isRunning && index === 0 ? <LoaderCircle size={16} className="spin" /> : <Icon size={16} />}
              </div>
              <div className="stage-copy">
                <strong>{stage.title}</strong>
                <span>{stage.detail}</span>
              </div>
              <span className="stage-state">
                {isRunning ? "Awaiting result" : error ? "Not confirmed" : "Not started"}
              </span>
            </div>
          );
        })}
      </section>

      {isRunning && (
        <p className="progress-footnote">
          You can safely keep this tab open. When the pipeline returns, TrustCode will take you to the actual results.
        </p>
      )}
      {!isRunning && error && (
        <button className="button button-primary" type="button" onClick={onRetry}>
          Try again
        </button>
      )}
      {!isRunning && !error && hasResult && (
        <button className="button button-secondary" type="button" onClick={onOpenResult}>
          <FileCheck2 size={16} /> View completed result
        </button>
      )}
    </div>
  );
}
