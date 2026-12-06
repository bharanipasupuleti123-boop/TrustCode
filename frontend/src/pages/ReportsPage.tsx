import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowDownToLine,
  ArrowRight,
  ExternalLink,
  FileJson2,
  FileText,
  FolderOpen,
  RefreshCw,
} from "lucide-react";
import { api } from "../api";
import {
  EmptyState,
  ErrorBanner,
  PageHeading,
  Panel,
  StatusBadge,
} from "../components";
import { downloadReportBlob } from "../reportFiles";
import type { AnalysisHistoryItem, ReportDocument } from "../types";

export function ReportsPage({
  history,
  selectedReportId,
  projectName,
  analysisId,
  authenticationRevision,
}: {
  history: AnalysisHistoryItem[];
  selectedReportId?: string;
  projectName?: string;
  analysisId?: string;
  authenticationRevision: number;
}) {
  const [report, setReport] = useState<ReportDocument | null>(null);
  const [htmlReport, setHtmlReport] = useState<string | null>(null);
  const [htmlReportUrl, setHtmlReportUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const selectedHistory = history.find((item) => item.reportId === selectedReportId);

  useEffect(() => {
    if (!selectedReportId) {
      setReport(null);
      setHtmlReport(null);
      setError(null);
      setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);
    setReport(null);
    setHtmlReport(null);
    setDownloadError(null);
    void Promise.all([
      api.report(selectedReportId),
      api.reportHtml(selectedReportId),
    ]).then(
      ([value, html]) => {
        if (active) {
          setReport(value);
          setHtmlReport(html);
          setError(null);
        }
      },
      (reason: unknown) => {
        if (active) {
          setReport(null);
          setError(reason instanceof Error ? reason.message : "Report could not be loaded.");
        }
      },
    ).finally(() => {
      if (active) setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [selectedReportId, authenticationRevision]);

  useEffect(() => {
    if (htmlReport === null) {
      setHtmlReportUrl(null);
      return;
    }
    const url = URL.createObjectURL(
      new Blob([htmlReport], { type: "text/html" }),
    );
    setHtmlReportUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [htmlReport]);

  async function downloadJsonReport(reportId: string) {
    setDownloadError(null);
    try {
      const blob = await api.reportJson(reportId);
      downloadReportBlob(blob, `${reportId}.json`);
    } catch (reason: unknown) {
      setDownloadError(
        reason instanceof Error ? reason.message : "JSON report download failed.",
      );
    }
  }

  return (
    <div className="page-stack">
      <PageHeading
        eyebrow="REPORT LIBRARY"
        title={selectedReportId ? "Verification report" : "Reports"}
        description={selectedReportId ? "Review the generated verification report and its requirement-level outcomes." : "Open HTML reports or download structured JSON from your verification history."}
        action={
          selectedReportId && report ? (
            <div className="heading-button-row">
              <button type="button" className="button button-secondary button-sm" onClick={() => void downloadJsonReport(selectedReportId)}><ArrowDownToLine size={15} /> Download JSON</button>
              {htmlReportUrl && (
                <a className="button button-primary button-sm" href={htmlReportUrl} target="_blank" rel="noreferrer"><ExternalLink size={15} /> Open HTML</a>
              )}
            </div>
          ) : undefined
        }
      />

      {selectedReportId ? (
        <div className="report-view">
          {downloadError && <ErrorBanner message={downloadError} />}
          {error && (
            <Panel title="Report unavailable">
              <ErrorBanner
                message={
                  error === "Report not found."
                    ? "This report is no longer available. It may have been cleared or created during a temporary session."
                    : error
                }
              />
              <div className="heading-button-row">
                <Link className="button button-secondary button-sm" to="/reports">
                  Report history
                </Link>
                <Link className="button button-primary button-sm" to="/verify">
                  Run new verification
                </Link>
              </div>
            </Panel>
          )}
          {loading && <div className="loading-card"><RefreshCw size={17} className="spin" /> Loading report…</div>}
          {report && (
            <div className="report-summary">
              <div className="report-summary-heading">
                <div className="report-file-icon"><FileJson2 size={20} /></div>
                <div><span>JSON REPORT · SCHEMA {report.report_schema_version ?? "—"}</span><strong>{projectName ?? report.project_name ?? report.project_id ?? "Verification run"}</strong><small>{report.run_datetime ? new Date(report.run_datetime).toLocaleString() : "Run date unavailable"} · {report.requirements?.length ?? 0} requirements</small></div>
                <StatusBadge status={selectedHistory?.status ?? summarizeReport(report)} />
                <div className="report-trust-score">
                  <small>Trust score</small>
                  <strong>{report.trust_score == null ? "N/A" : `${report.trust_score}/100`}</strong>
                </div>
              </div>
              <div className="report-summary-stats">
                <ReportCount label="Satisfied" value={report.requirements?.filter((item) => item.status === "SATISFIED").length ?? 0} />
                <ReportCount label="Partial" value={report.requirements?.filter((item) => item.status === "PARTIALLY_SATISFIED").length ?? 0} />
                <ReportCount label="Not satisfied" value={report.requirements?.filter((item) => item.status === "NOT_SATISFIED").length ?? 0} />
                <ReportCount label="Unknown" value={report.requirements?.filter((item) => item.status === "UNKNOWN").length ?? 0} />
              </div>
              <p className="trust-score-note">
                {report.trust_score_note ?? "This report does not include a trust score."}
              </p>
            </div>
          )}
          {report?.analysis_summary && (
            <Panel title="Analysis overview" description="Coverage counts are evidence counts, not a correctness score.">
              <div className="report-summary-stats">
                <ReportCount
                  label="Analysis status"
                  value={report.analysis_summary.analysis_status}
                />
                <ReportCount
                  label="Evidence coverage"
                  value={
                    report.requirement_coverage?.evidence_coverage_percent == null
                      ? "N/A"
                      : `${report.requirement_coverage.evidence_coverage_percent}%`
                  }
                />
                <ReportCount
                  label="Functional tests"
                  value={report.analysis_summary.functional_test_count}
                />
                <ReportCount
                  label="Evidence records"
                  value={report.analysis_summary.evidence_record_count}
                />
              </div>
              {report.original_requirements && (
                <p className="report-original-requirements">
                  {report.original_requirements}
                </p>
              )}
            </Panel>
          )}
          {report?.requirements && report.requirements.length > 0 && (
            <Panel title="Requirement outcomes" description="Open a requirement to review its evidence and gaps.">
              <div className="report-requirement-list">
                {report.requirements.map((requirement) => {
                  const content = (
                    <>
                      <div><strong>{requirement.requirement_id}</strong><span>{requirement.description ?? "No description"}</span></div>
                      <StatusBadge status={requirement.status} small />
                      <small className="report-scope-label">
                        Category: {requirement.category ?? "UNCLASSIFIED"}
                        {requirement.ambiguous ? " | ambiguity flagged" : ""}
                      </small>
                      {requirement.sub_requirements && requirement.sub_requirements.length > 0 && (
                        <small className="report-scope-label">
                          Scopes: {requirement.sub_requirements.join(", ")}
                        </small>
                      )}
                      {analysisId && <ArrowRight size={15} />}
                    </>
                  );
                  return analysisId ? (
                    <Link
                      className="report-requirement-row"
                      key={requirement.requirement_id}
                      to={`/results/${analysisId}/requirements/${encodeURIComponent(requirement.requirement_id)}`}
                    >
                      {content}
                    </Link>
                  ) : (
                    <div className="report-requirement-row" key={requirement.requirement_id}>
                      {content}
                    </div>
                  );
                })}
              </div>
            </Panel>
          )}
          {report?.requirement_mappings && (
            <Panel
              title="Requirement-to-code mapping"
              description="Heuristic keyword-to-AST locations for navigation only; these do not affect evidence fusion."
            >
              {!report.requirement_mappings.parsed ? (
                <p className="mapping-footnote">
                  Mapping unavailable: {report.requirement_mappings.error ?? "no parser result"}
                </p>
              ) : report.requirement_mappings.mappings.length === 0 ? (
                <p className="mapping-footnote">No keyword-matched code locations were recorded.</p>
              ) : (
                <div className="mapping-list">
                  {report.requirement_mappings.mappings.map((mapping) => (
                    <div className="mapping-row" key={mapping.requirement_id}>
                      <div className="mapping-row-heading">
                        <strong>{mapping.requirement_id}</strong>
                        <span>{mapping.matched_keywords.join(", ")}</span>
                      </div>
                      <div className="mapping-locations">
                        {mapping.locations.map((location) => (
                          <span key={`${location.name}-${location.line}`}>
                            <FileText size={13} /> {location.node_type} {location.name} · line {location.line}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          )}
          {selectedReportId && report && (
            <Panel title="HTML report preview" description="A formatted view of the requirement outcomes and supporting evidence.">
              <iframe
                className="report-iframe"
                title="TrustCode HTML verification report"
                src={htmlReportUrl ?? undefined}
                sandbox=""
              />
            </Panel>
          )}
        </div>
      ) : (
        <Panel
          title="Report history"
          description="Reports created in this browser workspace"
          action={<span className="count-pill">{history.length} saved</span>}
        >
          {history.length === 0 ? (
            <EmptyState
              icon={<FolderOpen size={23} />}
              title="No reports yet"
              description="Generated reports will be listed here after you run a verification. No sample or placeholder history is shown."
              action={<Link className="button button-primary button-sm" to="/verify"><FileText size={15} /> Run verification</Link>}
            />
          ) : (
            <div className="report-history-list">
              {history.map((item) => (
                <div className="report-history-row" key={item.reportId}>
                  <div className="report-history-icon"><FileText size={18} /></div>
                  <div className="report-history-info"><strong>{item.projectName}</strong><span>{formatDate(item.createdAt)} · {item.requirementCount} requirement{item.requirementCount === 1 ? "" : "s"} · Run {item.reportId.slice(0, 8)}</span></div>
                  <StatusBadge status={item.status} small />
                  <Link className="button button-secondary button-sm report-open" to={`/reports/${item.reportId}`}><FolderOpen size={14} /> Open</Link>
                  <button type="button" className="icon-button report-download" onClick={() => void downloadJsonReport(item.reportId)} aria-label={`Download JSON report for ${item.projectName}`}><ArrowDownToLine size={16} /></button>
                </div>
              ))}
            </div>
          )}
        </Panel>
      )}
    </div>
  );
}

function ReportCount({ label, value }: { label: string; value: number | string }) {
  return <div><strong>{value}</strong><span>{label}</span></div>;
}

function summarizeReport(report: ReportDocument) {
  const statuses = report.requirements?.map((item) => item.status) ?? [];
  if (!statuses.length) return "UNKNOWN";
  if (statuses.every((item) => item === "SATISFIED")) return "SATISFIED";
  if (statuses.includes("NOT_SATISFIED")) return "NOT_SATISFIED";
  if (statuses.includes("PARTIALLY_SATISFIED")) return "PARTIALLY_SATISFIED";
  return "UNKNOWN";
}

function formatDate(value: string) {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(parsed);
}
