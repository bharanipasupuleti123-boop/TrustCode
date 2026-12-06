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
  GitMerge,
  ListChecks,
  LoaderCircle,
  RefreshCw,
  ScanSearch,
  Shield,
  Workflow,
} from "lucide-react";
import { ErrorBanner, PageHeading } from "../components";

const stages = [
  { title: "Organize requirements", detail: "Break the submitted text into individual checks.", icon: ListChecks },
  { title: "Find related code", detail: "Show source locations that may relate to each requirement.", icon: GitBranch },
  { title: "Run functional tests", detail: "Compare supplied test cases with actual results.", icon: CheckCircle2 },
  { title: "Inspect source code", detail: "Check Python source for code quality issues.", icon: ScanSearch },
  { title: "Review security findings", detail: "Look for known risky code patterns.", icon: Shield },
  { title: "Link the evidence", detail: "Connect test outcomes and findings to requirements.", icon: Workflow },
  { title: "Assess requirements", detail: "Summarize what the available evidence supports.", icon: GitMerge },
  { title: "Prepare your report", detail: "Create a report with outcomes and supporting evidence.", icon: FileCheck2 },
];

export function ProgressPage({
  isRunning,
  error,
  startedAt,
  hasResult,
  onRetry,
  onEditRequest,
  onOpenResult,
}: {
  isRunning: boolean;
  error: string | null;
  startedAt: number | null;
  hasResult: boolean;
  onRetry: () => void;
  onEditRequest: () => void;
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
            ? "TrustCode is checking the submitted requirements, code, and test cases."
            : error
              ? "The analysis could not be completed. Review the message below, then retry or edit your submission."
              : "Start an analysis to review its requirement outcomes."
        }
      />

      {error && <ErrorBanner message={error} />}

      <section className={`progress-summary ${error ? "progress-failed" : ""}`}>
        <div className="progress-summary-icon">
          {isRunning ? <LoaderCircle size={23} className="spin" /> : error ? <AlertCircle size={23} /> : <Clock3 size={23} />}
        </div>
        <div className="progress-summary-text">
          <strong>{isRunning ? "Analysis in progress" : error ? "No result was saved for this request" : "Ready when you are"}</strong>
          <span>
            {isRunning
              ? `Elapsed time: ${elapsed}s · Results will appear when the analysis is complete.`
              : error
                ? "Your submission is ready to retry or edit."
                : "Submit requirements and Python source to begin."}
          </span>
        </div>
        {!isRunning && !error && (
          <Link className="button button-secondary button-sm" to="/verify">
            <ArrowLeft size={15} /> New verification
          </Link>
        )}
      </section>

      <div className="stage-disclaimer">
        <Circle size={15} />
        The steps below describe what is checked. Final outcomes and evidence appear when the analysis is complete.
      </div>

      <section className="stage-list" aria-label="What this analysis covers">
        {stages.map((stage) => {
          const Icon = stage.icon;
          return (
            <div className="stage-row" key={stage.title}>
              <div className="stage-indicator">
                <Icon size={16} />
              </div>
              <div className="stage-copy">
                <strong>{stage.title}</strong>
                <span>{stage.detail}</span>
              </div>
            </div>
          );
        })}
      </section>

      {isRunning && (
        <p className="progress-footnote">
          Keep this tab open to view the completed requirement outcomes and evidence.
        </p>
      )}
      {!isRunning && error && (
        <div className="heading-button-row progress-actions">
          <button className="button button-primary" type="button" onClick={onRetry}>
            <RefreshCw size={15} /> Retry request
          </button>
          <button className="button button-secondary" type="button" onClick={onEditRequest}>
            <ArrowLeft size={15} /> Edit request
          </button>
        </div>
      )}
      {!isRunning && !error && hasResult && (
        <button className="button button-secondary" type="button" onClick={onOpenResult}>
          <FileCheck2 size={16} /> View completed result
        </button>
      )}
    </div>
  );
}
