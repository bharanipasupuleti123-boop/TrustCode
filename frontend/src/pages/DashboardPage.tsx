import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BadgeCheck,
  Clock3,
  Code2,
  FileCheck2,
  ListChecks,
  Plus,
  Shield,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { EmptyState, PageHeading, Panel, StatusBadge } from "../components";
import type { AnalysisHistoryItem } from "../types";

export function DashboardPage({
  history,
}: {
  history: AnalysisHistoryItem[];
}) {
  const recent = history.slice(0, 5);
  const completed = history.length;
  const satisfied = history.filter((item) => item.status === "SATISFIED").length;
  const attention = history.filter((item) =>
    ["NOT_SATISFIED", "PARTIALLY_SATISFIED"].includes(item.status),
  ).length;
  const latestScore = history[0]?.trustScore;

  return (
    <div className="page-stack">
      <PageHeading
        eyebrow="WORKSPACE"
        title="Project overview"
        description="Review requirement outcomes, test results, and evidence from recent runs."
        action={
          <Link className="button button-primary" to="/verify">
            <Plus size={17} /> New analysis
          </Link>
        }
      />

      <section className="stat-grid" aria-label="Analysis summary">
        <SummaryCard
          icon={<FileCheck2 size={17} />}
          label="Saved analyses"
          value={completed}
          detail={completed ? "Recent runs in this browser" : "No completed runs"}
          tone="neutral"
        />
        <SummaryCard
          icon={<BadgeCheck size={17} />}
          label="Fully satisfied runs"
          value={satisfied}
          detail={completed ? "All assessed requirements satisfied" : "Results appear after a run"}
          tone="green"
        />
        <SummaryCard
          icon={<ShieldAlert size={17} />}
          label="Runs needing review"
          value={attention}
          detail={completed ? "Partial or unmet requirements" : "No results to review"}
          tone="amber"
        />
        <SummaryCard
          icon={<ShieldCheck size={17} />}
          label="Latest trust score"
          value={latestScore == null ? "N/A" : `${latestScore}/100`}
          detail={latestScore == null
            ? history.length ? "Latest run has no conclusive outcomes" : "Complete an analysis to see a score"
            : "Based on conclusive requirement outcomes"}
          tone="neutral"
        />
      </section>

      <div className="dashboard-columns">
        <Panel
          title="Recent analyses"
          description="Latest completed runs"
          action={
            <Link className="text-link" to="/reports">
              View report history <ArrowRight size={14} />
            </Link>
          }
          className="recent-panel"
        >
          {recent.length === 0 ? (
            <EmptyState
              icon={<Clock3 size={21} />}
              title="No analyses yet"
              description="Completed runs will appear here with their requirement status and report links."
              action={
                <Link className="button button-secondary button-sm" to="/verify">
                  Start an analysis <ArrowRight size={15} />
                </Link>
              }
            />
          ) : (
            <div className="analysis-list">
              {recent.map((item) => (
                <Link
                  className="analysis-row"
                  key={item.analysisId}
                  to={`/results/${item.analysisId}`}
                >
                  <div className="analysis-file-icon"><FileCheck2 size={16} /></div>
                  <div className="analysis-main">
                    <strong>{item.projectName}</strong>
                    <span>{formatDate(item.createdAt)} · {item.requirementCount} requirement{item.requirementCount === 1 ? "" : "s"}</span>
                  </div>
                  <StatusBadge status={item.status} small />
                  <ArrowRight size={15} className="row-arrow" />
                </Link>
              ))}
            </div>
          )}
        </Panel>

        <Panel
          title="What TrustCode helps you verify"
          description="Trace project requirements to results you can inspect."
          className="project-value-panel"
        >
          <div className="project-value-list">
            <ValueRow
              icon={<ListChecks size={17} />}
              title="Requirement outcomes"
              detail="See what is met, partly met, unmet, or still unverified."
            />
            <ValueRow
              icon={<Code2 size={17} />}
              title="Behavior checks"
              detail="Compare supplied test cases with the code's actual results."
            />
            <ValueRow
              icon={<Shield size={17} />}
              title="Code findings"
              detail="Review static and security observations with their supporting evidence."
            />
          </div>
        </Panel>
      </div>
    </div>
  );
}

function SummaryCard({
  icon,
  label,
  value,
  detail,
  tone,
}: {
  icon: ReactNode;
  label: string;
  value: string | number;
  detail: string;
  tone: string;
}) {
  return (
    <div className="summary-card">
      <div className={`summary-icon summary-${tone}`}>{icon}</div>
      <div className="summary-meta">
        <span>{label}</span>
        <strong>{value}</strong>
        <small>{detail}</small>
      </div>
    </div>
  );
}

function ValueRow({
  icon,
  title,
  detail,
}: {
  icon: ReactNode;
  title: string;
  detail: string;
}) {
  return (
    <div className="project-value-row">
      <span className="project-value-icon">{icon}</span>
      <div className="project-value-copy">
        <strong>{title}</strong>
        <span>{detail}</span>
      </div>
    </div>
  );
}

function formatDate(value: string) {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(parsed);
}
