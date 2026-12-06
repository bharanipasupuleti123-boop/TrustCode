import { useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowDownToLine,
  ArrowRight,
  BadgeCheck,
  CheckCircle2,
  CircleHelp,
  FileCode2,
  FileText,
  LoaderCircle,
  Shield,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import {
  EmptyState,
  ErrorBanner,
  PageHeading,
  Panel,
  StatusBadge,
  statusCounts,
} from "../components";
import { api } from "../api";
import type {
  AnalyzerFinding,
  Evidence,
  RequirementAssessment,
  TestResult,
  VerificationResult,
} from "../types";
import { downloadReportBlob } from "../reportFiles";

export function ResultsPage({
  result,
  error,
}: {
  result: VerificationResult | null;
  error: string | null;
}) {
  const [downloadError, setDownloadError] = useState<string | null>(null);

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

  if (error) {
    return <div className="page-stack"><PageHeading eyebrow="RESULTS" title="Unable to load analysis" /><ErrorBanner message={error} /><Link className="button button-secondary" to="/reports">Go to report history</Link></div>;
  }
  if (!result) {
    return <div className="page-stack"><PageHeading eyebrow="RESULTS" title="Loading analysis" /><div className="loading-card"><LoaderCircle size={20} className="spin" />Loading analysis…</div></div>;
  }

  const requirements = result.requirement_assessments ?? [];
  const counts = statusCounts(requirements.map((item) => item.status));
  const assessedRequirementCount = requirements.filter(
    (item) => item.status !== "UNKNOWN",
  ).length;
  const tests = result.raw_analyzer_results?.functional ?? [];
  const testCounts = {
    passed: tests.filter((test) => test.status === "PASSED").length,
    failed: tests.filter((test) => test.status === "FAILED").length,
    errors: tests.filter((test) => ["ERROR", "TIMEOUT"].includes(test.status)).length,
    notRun: tests.filter((test) => test.status === "NOT_RUN").length,
  };
  const trustScoreDetail = result.trust_score != null
    ? `Based on ${assessedRequirementCount} of ${requirements.length} requirements`
    : tests.length > 0 && testCounts.notRun === tests.length
      ? "Functional tests were not run on this host"
      : requirements.length > 0
        ? "No conclusive requirement outcomes"
        : "No requirement assessments returned";
  const securityResult = result.raw_analyzer_results?.security;
  const securityFindings = securityResult?.findings ?? [];
  const staticFindings = result.raw_analyzer_results?.static ?? [];
  const mapping = result.requirement_mappings;
  const mappingSummary = result.analyzer_summaries.mapping;
  const missingEvidence = requirements.filter(
    (item) => item.status === "UNKNOWN" || item.evidence_gaps.length > 0,
  );
  const contradictions = requirements.filter(
    (item) => item.contradicting_evidence_ids.length > 0,
  );

  return (
    <div className="page-stack">
      <PageHeading
        eyebrow="VERIFICATION RESULTS"
        title={result.project_name}
        description={`Run ${result.analysis_id} · Requirement outcomes and code findings`}
        action={
          <div className="heading-button-row">
            <button type="button" className="button button-secondary button-sm" onClick={() => void downloadJsonReport(result.report_id)}>
              <ArrowDownToLine size={15} /> JSON
            </button>
            <Link className="button button-primary button-sm" to={`/reports/${encodeURIComponent(result.report_id)}`}>
              <FileText size={15} /> View report
            </Link>
          </div>
        }
      />

      {downloadError && <ErrorBanner message={downloadError} />}
      {result.errors.length > 0 && (
        <div className="result-notices">
          {result.errors.map((message, index) => <ErrorBanner key={`${index}-${message}`} message={message} />)}
        </div>
      )}
      {result.warnings.length > 0 && (
        <div className="warning-banner"><AlertTriangle size={17} /><div><strong>Analysis warnings</strong>{result.warnings.map((message, index) => <p key={`${index}-${message}`}>{message}</p>)}</div></div>
      )}

      <section className="result-overview">
        <div className="overall-status-card">
          <div className="overall-status-icon"><ShieldCheck size={23} /></div>
          <div>
            <span>Overall trust score</span>
            <strong>{result.trust_score == null ? "N/A" : `${result.trust_score}/100`}</strong>
            <small>{trustScoreDetail}</small>
          </div>
        </div>
        <ResultMetric label="Requirements" value={requirements.length} detail={`${counts.partial} partial · ${counts.notSatisfied} unmet · ${counts.unknown} unknown`} icon={<FileText size={18} />} />
        <ResultMetric label="Functional tests" value={tests.length} detail={`${testCounts.passed} passed · ${testCounts.failed} failed · ${testCounts.errors} errors · ${testCounts.notRun} not run`} icon={<CheckCircle2 size={18} />} />
        <ResultMetric label="Analyzer findings" value={securityFindings.length + staticFindings.length} detail={`${securityFindings.length} security · ${staticFindings.length} static`} icon={<ShieldAlert size={18} />} />
      </section>
      <p className="trust-score-note">
        {result.trust_score_note ?? "Score method: satisfied = 100, partly satisfied = 50, and not satisfied = 0. Unverified requirements are excluded; N/A means no requirement had a conclusive outcome."}
      </p>

      <Panel
        title="Requirement-to-code mapping"
        description="AST keyword matches are navigation hints only; they are not functional evidence or proof of implementation."
        action={<span className="count-pill">{mapping?.mappings.length ?? 0} matched</span>}
      >
        {!mapping || !mapping.parsed ? (
          <EmptyState
            icon={<FileCode2 size={21} />}
            title="Code mapping unavailable"
            description={mapping?.error ?? "No requirement-to-code matches are available for this run."}
          />
        ) : mapping.mappings.length === 0 ? (
          <EmptyState
            icon={<CircleHelp size={21} />}
            title="No keyword-matched code locations"
            description={`${mapping.unmapped_requirement_ids.length} requirement(s) had no matching AST identifiers. This does not determine their verification status.`}
          />
        ) : (
          <div className="mapping-list">
            {mapping.mappings.map((item) => (
              <div className="mapping-row" key={item.requirement_id}>
                <div className="mapping-row-heading">
                  <Link to={`/results/${result.analysis_id}/requirements/${encodeURIComponent(item.requirement_id)}`}>
                    {item.requirement_id}
                  </Link>
                  <span>{item.matched_keywords.join(", ") || "No keywords returned"}</span>
                </div>
                <div className="mapping-locations">
                  {item.locations.map((location) => (
                    <span key={`${location.name}-${location.line}`}>
                      <FileCode2 size={13} /> {location.node_type} {location.name} · line {location.line}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
        {mappingSummary && (
          <p className="mapping-footnote">
            {mappingSummary.mapping_count ?? 0} mapped · {mappingSummary.unmapped_requirement_count ?? 0} unmatched · {mappingSummary.location_count ?? 0} AST locations
          </p>
        )}
      </Panel>

      <div className="results-grid">
        <Panel
          title="Requirement status"
          description="Evidence is associated only through explicit requirement IDs."
          action={<span className="count-pill">{requirements.length} total</span>}
          className="requirements-panel"
        >
          {requirements.length === 0 ? (
            <EmptyState icon={<CircleHelp size={22} />} title="No requirement assessments" description="No requirement outcomes are available for this run. Review the submitted requirements and try another analysis." />
          ) : (
            <div className="requirement-table-wrap">
              <table className="data-table">
                <thead><tr><th>Requirement</th><th>Status</th><th>Evidence</th><th aria-label="Open details" /></tr></thead>
                <tbody>
                  {requirements.map((item) => (
                    <RequirementRow key={item.requirement_id} requirement={item} analysisId={result.analysis_id} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel title="Analyzer status" description="Tool availability is distinct from findings." className="analyzer-panel">
          <div className="analyzer-list">
            <AnalyzerRow label="Functional tests" summary={result.analyzer_summaries.functional} icon={<CheckCircle2 size={17} />} />
            <AnalyzerRow label="Static analysis" summary={result.analyzer_summaries.static} icon={<FileCode2 size={17} />} />
            <AnalyzerRow label="Security analysis" summary={result.analyzer_summaries.security} icon={<Shield size={17} />} />
            <AnalyzerRow label="Requirement mapping" summary={mappingSummary} icon={<FileCode2 size={17} />} />
          </div>
          {securityResult?.error_message && (
            <div className="analyzer-message"><ShieldAlert size={15} /><span>{securityResult.error_message}</span></div>
          )}
        </Panel>
      </div>

      <div className="results-grid results-grid-equal">
        <Panel title="Functional test results" description={`${tests.length} test case${tests.length === 1 ? "" : "s"} returned by the runner`} className="test-results-panel">
          {tests.length === 0 ? (
            <EmptyState icon={<CheckCircle2 size={21} />} title="No functional tests submitted" description="This run did not include test cases. Requirement outcomes reflect the evidence available for this run." />
          ) : (
            <div className="compact-list">
              {tests.map((test, index) => <TestResultRow key={`${test.test_id ?? "test"}-${index}`} test={test} />)}
            </div>
          )}
        </Panel>
        <Panel title="Security findings" description={securityResult?.finding_status ?? "Analyzer status unavailable"} className="security-results-panel">
          {securityFindings.length === 0 ? (
            <EmptyState
              icon={<ShieldCheck size={21} />}
              title={securityResult?.status === "COMPLETED" ? "No findings reported" : "Security scan unavailable"}
              description={securityResult?.status === "COMPLETED" ? "No security findings were reported. This does not guarantee the code is secure." : securityResult?.error_message ?? "No security findings are available for this run."}
            />
          ) : <EvidenceList findings={securityFindings} />}
        </Panel>
      </div>

      <Panel title="Static analysis findings" description={`${staticFindings.length} structural or syntax observations`}>
        {staticFindings.length === 0 ? (
          <EmptyState icon={<FileCode2 size={21} />} title="No static findings returned" description="The current static analyzer reports Python structure and parser errors; it is not a type checker or full linter." />
        ) : <EvidenceList findings={staticFindings} />}
      </Panel>

      <Panel
        title="Normalized evidence & provenance"
        description="Evidence IDs, relationships, and source tools returned by the normalizer. Heuristic code mappings are listed separately."
        action={<span className="count-pill">{result.normalized_evidence.length} records</span>}
      >
        {result.normalized_evidence.length === 0 ? (
          <EmptyState
            icon={<CircleHelp size={21} />}
            title="No normalized evidence"
            description="No evidence records are available. Requirements without supporting evidence remain unverified."
          />
        ) : (
          <EvidenceList findings={result.normalized_evidence} />
        )}
      </Panel>

      <div className="results-grid results-grid-equal">
        <Panel title="Missing evidence" description="Requirements without sufficient mapped evidence">
          {missingEvidence.length === 0 ? (
            <div className="inline-empty"><BadgeCheck size={18} /> No evidence gaps were returned for these requirements.</div>
          ) : (
            <div className="gap-list">{missingEvidence.map((item) => <GapItem key={item.requirement_id} item={item} />)}</div>
          )}
        </Panel>
        <Panel title="Contradictory evidence" description="Only explicit contradiction relationships are listed">
          {contradictions.length === 0 ? (
            <div className="inline-empty"><CheckCircle2 size={18} /> No mapped contradictions were returned.</div>
          ) : (
            <div className="gap-list">{contradictions.map((item) => <GapItem key={item.requirement_id} item={item} contradictory />)}</div>
          )}
        </Panel>
      </div>

      <div className="results-footnote">
        <ShieldCheck size={15} />
        A “Satisfied” result means available mapped evidence supports the requirement within the tested scope. It is not proof of correctness.
      </div>
    </div>
  );
}

function ResultMetric({
  label,
  value,
  detail,
  icon,
}: {
  label: string;
  value: number;
  detail: string;
  icon: React.ReactNode;
}) {
  return <div className="result-metric"><div className="metric-icon">{icon}</div><span>{label}</span><strong>{value}</strong><small>{detail}</small></div>;
}

function RequirementRow({
  requirement,
  analysisId,
}: {
  requirement: RequirementAssessment;
  analysisId: string;
}) {
  const evidenceCount =
    requirement.supporting_evidence_ids.length +
    requirement.contradicting_evidence_ids.length +
    requirement.partially_supporting_evidence_ids.length +
    requirement.insufficient_evidence_ids.length;
  return (
    <tr>
      <td><Link className="requirement-link" to={`/results/${analysisId}/requirements/${encodeURIComponent(requirement.requirement_id)}`}><strong>{requirement.requirement_id}</strong><span>{requirement.description || "No description supplied"}</span></Link></td>
      <td><StatusBadge status={requirement.status} small /></td>
      <td><span className="evidence-count">{evidenceCount} record{evidenceCount === 1 ? "" : "s"}</span></td>
      <td><Link className="table-arrow" to={`/results/${analysisId}/requirements/${encodeURIComponent(requirement.requirement_id)}`} aria-label={`View ${requirement.requirement_id} details`}><ArrowRight size={16} /></Link></td>
    </tr>
  );
}

function AnalyzerRow({
  label,
  summary,
  icon,
}: {
  label: string;
  summary?: VerificationResult["analyzer_summaries"][string];
  icon: React.ReactNode;
}) {
  return (
    <div className="analyzer-row">
      <div className="analyzer-icon">{icon}</div>
      <div className="analyzer-copy"><strong>{label}</strong><span>{summary?.finding_status ?? `${summary?.finding_count ?? summary?.result_count ?? 0} result${(summary?.finding_count ?? summary?.result_count ?? 0) === 1 ? "" : "s"}`}</span></div>
      <StatusBadge status={summary?.status ?? "UNKNOWN"} small />
    </div>
  );
}

function TestResultRow({ test }: { test: TestResult }) {
  return (
    <div className="test-result-row">
      <div className={`test-result-icon test-${test.status.toLowerCase()}`}>
        {test.status === "PASSED" ? <CheckCircle2 size={16} /> : test.status === "FAILED" ? <XCircle size={16} /> : <AlertTriangle size={16} />}
      </div>
      <div className="test-result-copy">
        <strong>{test.test_id ?? "Unnamed test"}</strong>
        <span>{test.requirement_id ?? "Unmapped requirement"}{test.sub_requirement_id ? ` · scope ${test.sub_requirement_id}` : ""} · {test.execution_duration_seconds.toFixed(3)}s</span>
        {test.error_message && <small>{test.error_message}</small>}
      </div>
      <StatusBadge status={test.status} small />
    </div>
  );
}

function EvidenceList({
  findings,
}: {
  findings: Array<Evidence | AnalyzerFinding>;
}) {
  return (
    <div className="evidence-list">
      {findings.map((item, index) => (
        <div className="evidence-row" key={item.evidence_id ?? `${item.source_tool}-${index}`}>
          <div className="evidence-icon"><FileCode2 size={15} /></div>
          <div className="evidence-copy">
            <strong>{item.finding ?? "Finding text unavailable"}</strong>
            <span>{item.evidence_id ? `${item.evidence_id} · ` : ""}{item.source_tool ?? "Analyzer"}{item.requirement_id ? ` · ${item.requirement_id}` : ""}{item.sub_requirement_id ? ` · scope ${item.sub_requirement_id}` : ""}{item.file ? ` · ${item.file}` : ""}{typeof item.line_start === "number" ? `:${item.line_start}` : ""}{item.confidence ? ` · ${item.confidence} confidence` : ""}</span>
          </div>
          {item.relationship && <StatusBadge status={item.relationship} small />}
          {item.severity && <span className={`severity severity-${item.severity.toLowerCase()}`}>{item.severity}</span>}
        </div>
      ))}
    </div>
  );
}

function GapItem({
  item,
  contradictory = false,
}: {
  item: RequirementAssessment;
  contradictory?: boolean;
}) {
  return (
    <div className="gap-item">
      <div className={`gap-icon ${contradictory ? "gap-danger" : ""}`}>{contradictory ? <XCircle size={16} /> : <CircleHelp size={16} />}</div>
      <div><strong>{item.requirement_id}</strong><p>{contradictory ? item.explanation : item.evidence_gaps.join(" ") || item.explanation}</p></div>
    </div>
  );
}
