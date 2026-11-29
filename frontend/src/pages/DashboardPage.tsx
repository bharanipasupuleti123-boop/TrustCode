import { Link } from "react-router-dom";
import {
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  Clock3,
  FileCheck2,
  FolderCode,
  Plus,
  Shield,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { EmptyState, PageHeading, Panel, StatusBadge } from "../components";
import type { HealthStatus } from "../api";
import type { AnalysisHistoryItem } from "../types";

export function DashboardPage({
  health,
  history,
}: {
  health: HealthStatus | null;
  history: AnalysisHistoryItem[];
}) {
  const recent = history.slice(0, 5);
  const completed = history.length;
  const satisfied = history.filter((item) => item.status === "SATISFIED").length;
  const attention = history.filter((item) =>
    ["NOT_SATISFIED", "PARTIALLY_SATISFIED"].includes(item.status),
  ).length;

  return (
    <div className="page-stack">
      <PageHeading
        eyebrow="OVERVIEW"
        title="Verification dashboard"
        description="A clear view of what your code proves, what it misses, and where to look next."
        action={
          <Link className="button button-primary" to="/verify">
            <Plus size={17} /> New analysis
          </Link>
        }
      />

      <section className="welcome-banner">
        <div className="welcome-orb orb-one" />
        <div className="welcome-orb orb-two" />
        <div className="welcome-copy">
          <span className="welcome-kicker"><Sparkles size={14} /> REQUIREMENTS FIRST</span>
          <h2>Make every verification claim traceable.</h2>
          <p>
            TrustCode connects natural-language requirements to real tests and
            analyzer findings—so confidence comes with evidence.
          </p>
          <Link className="welcome-link" to="/verify">
            Start a verification <ArrowRight size={16} />
          </Link>
        </div>
        <div className="welcome-visual" aria-hidden="true">
          <div className="visual-ring ring-a" />
          <div className="visual-ring ring-b" />
          <div className="visual-card">
            <div className="visual-card-top"><span /><span /><span /></div>
            <div className="visual-code"><i /><i /><i /><i /></div>
            <div className="visual-check"><BadgeCheck size={25} /><span>Evidence linked</span></div>
          </div>
          <div className="visual-floating"><Shield size={18} /><span>Verified scope</span></div>
        </div>
      </section>

      <section className="stat-grid" aria-label="Workspace summary">
        <SummaryCard
          icon={<FileCheck2 size={18} />}
          label="Total analyses"
          value={completed}
          detail={completed ? "Stored in this browser" : "No runs yet"}
          tone="blue"
        />
        <SummaryCard
          icon={<BadgeCheck size={18} />}
          label="Fully satisfied"
          value={satisfied}
          detail={completed ? "Across saved analyses" : "Results appear after a run"}
          tone="green"
        />
        <SummaryCard
          icon={<ShieldAlert size={18} />}
          label="Need attention"
          value={attention}
          detail={completed ? "Partial or unmet requirements" : "No findings yet"}
          tone="amber"
        />
        <SummaryCard
          icon={<FolderCode size={18} />}
          label="Verification engine"
          value={health?.pipeline === "available" ? "Ready" : "Offline"}
          detail={
            !health
              ? "Backend health unavailable"
              : `${health.security_analyzer.available ? "Security analyzer available" : "Security analyzer unavailable"} · ${
                  health.code_execution.enabled
                    ? "OS-isolated test execution available"
                    : "test execution disabled (no supported sandbox)"
                }`
          }
          tone={health ? "violet" : "slate"}
        />
      </section>

      <div className="dashboard-columns">
        <Panel
          title="Recent analyses"
          description="Your latest verification runs"
          action={
            <Link className="text-link" to="/reports">
              View reports <ArrowRight size={14} />
            </Link>
          }
          className="recent-panel"
        >
          {recent.length === 0 ? (
            <EmptyState
              icon={<Clock3 size={22} />}
              title="Your analysis history starts here"
              description="Run your first verification to see requirement status, evidence, and reports in this workspace."
              action={
                <Link className="button button-secondary button-sm" to="/verify">
                  Create analysis <ArrowRight size={15} />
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
                  <div className="analysis-file-icon"><FileCheck2 size={17} /></div>
                  <div className="analysis-main">
                    <strong>{item.projectName}</strong>
                    <span>{formatDate(item.createdAt)} · {item.requirementCount} requirement{item.requirementCount === 1 ? "" : "s"}</span>
                  </div>
                  <StatusBadge status={item.status} small />
                  <ArrowUpRight size={15} className="row-arrow" />
                </Link>
              ))}
            </div>
          )}
        </Panel>

        <Panel title="How TrustCode works" description="Evidence over assumptions" className="explain-panel">
          <div className="explain-list">
            <ExplainItem
              number="01"
              title="Start with requirements"
              text="Natural-language statements become traceable requirement records."
              color="blue"
            />
            <ExplainItem
              number="02"
              title="Run real verification"
              text="Your submitted Python and test cases go through the backend pipeline."
              color="violet"
            />
            <ExplainItem
              number="03"
              title="Review the evidence"
              text="See what supports, contradicts, or still leaves each requirement unknown."
              color="green"
            />
          </div>
          <div className="explain-note">
            <Shield size={15} />
            A satisfied result describes tested scope, not a proof of correctness.
          </div>
        </Panel>
      </div>

      {health && !health.security_analyzer.available && (
        <div className="info-strip">
          <ShieldAlert size={17} />
          <span>
            <strong>Security analysis is not available.</strong> The API is online,
            but its health check reports the optional security analyzer is unavailable.
            Results will show this explicitly.
          </span>
          <ArrowDownRight size={16} className="info-arrow" />
        </div>
      )}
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
  icon: React.ReactNode;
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

function ExplainItem({
  number,
  title,
  text,
  color,
}: {
  number: string;
  title: string;
  text: string;
  color: string;
}) {
  return (
    <div className="explain-item">
      <div className={`explain-number explain-${color}`}>{number}</div>
      <div><strong>{title}</strong><p>{text}</p></div>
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
