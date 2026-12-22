import { Link } from "react-router-dom";
import {
  ArrowLeft,
  CheckCircle2,
  CircleHelp,
  FileCode2,
  FileWarning,
  Link2,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import {
  EmptyState,
  ErrorBanner,
  PageHeading,
  Panel,
  StatusBadge,
} from "../components";
import type {
  Evidence,
  TestResult,
  VerificationResult,
} from "../types";

export function RequirementDetailsPage({
  result,
  requirementId,
  error,
}: {
  result: VerificationResult | null;
  requirementId: string;
  error: string | null;
}) {
  if (error) {
    return <div className="page-stack"><PageHeading eyebrow="REQUIREMENT DETAILS" title="Unable to load evidence" /><ErrorBanner message={error} /></div>;
  }
  if (!result) {
    return <div className="page-stack"><PageHeading eyebrow="REQUIREMENT DETAILS" title="Loading requirement" /><div className="loading-card">Loading requirement and evidence…</div></div>;
  }

  const requirement = result.requirement_assessments.find(
    (item) => item.requirement_id === requirementId,
  );
  const extracted = result.extraction.requirements.find(
    (item) => item.requirement_id === requirementId,
  );
  if (!requirement) {
    return (
      <div className="page-stack">
        <PageHeading eyebrow="REQUIREMENT DETAILS" title="Requirement not found" />
        <EmptyState icon={<CircleHelp size={22} />} title="No matching requirement" description="This requirement ID is not included in the loaded analysis result." />
        <Link className="button button-secondary" to={`/results/${result.analysis_id}`}><ArrowLeft size={15} /> Back to results</Link>
      </div>
    );
  }

  const evidence = result.normalized_evidence.filter(
    (item) => item.requirement_id === requirementId,
  );
  const tests = result.raw_analyzer_results.functional.filter(
    (item) => item.requirement_id === requirementId,
  );
  const mapping = result.requirement_mappings.mappings.find(
    (item) => item.requirement_id === requirementId,
  );
  const supporting = evidence.filter((item) => item.relationship === "SUPPORTS");
  const contradicting = evidence.filter((item) => item.relationship === "CONTRADICTS");
  const partiallySupporting = evidence.filter(
    (item) => item.relationship === "PARTIALLY_SUPPORTS",
  );
  const insufficient = evidence.filter(
    (item) => item.relationship === "INSUFFICIENT",
  );

  return (
    <div className="page-stack">
      <Link className="back-link" to={`/results/${result.analysis_id}`}><ArrowLeft size={15} /> Back to results</Link>
      <PageHeading
        eyebrow={requirement.requirement_id}
        title="Requirement details"
        description={requirement.description ?? "No requirement description was supplied."}
        action={<StatusBadge status={requirement.status} />}
      />

      {extracted && (
        <Panel title="Requirement wording" description="The extracted atomic requirement and its original natural-language input are preserved by the backend.">
          <div className="detail-gaps">
            <strong>Atomic wording · {extracted.priority} priority</strong>
            <p>{extracted.atomic_text}</p>
          </div>
          <div className="detail-gaps">
            <strong>Original input</strong>
            <p>{extracted.original_text}</p>
          </div>
          {extracted.is_ambiguous && (
            <div className="warning-banner" role="note">
              <CircleHelp size={16} />
              <div><strong>Review ambiguity</strong><p>{extracted.ambiguity_reason ?? "Clarify acceptance criteria for this requirement."}</p></div>
            </div>
          )}
        </Panel>
      )}

      <section className="requirement-hero">
        <div className="requirement-hero-icon"><FileWarning size={21} /></div>
        <div className="requirement-hero-copy">
          <span>VERIFICATION EXPLANATION</span>
          <p>{requirement.explanation}</p>
        </div>
      </section>

      <div className="detail-grid">
        <Panel title="Related code locations" description="Heuristic AST keyword matches for navigation; these do not support or contradict the requirement.">
          {!mapping || mapping.locations.length === 0 ? (
            <EmptyState icon={<FileCode2 size={21} />} title="No keyword-matched code locations" description="The mapper returned no related AST locations. This is separate from the requirement's evidence-based verdict." />
          ) : (
            <div className="code-location-list">
              {mapping.locations.map((location) => (
                <CodeMappingLocation
                  key={`${location.name}-${location.line}`}
                  name={location.name}
                  nodeType={location.node_type}
                  line={location.line}
                />
              ))}
            </div>
          )}
        </Panel>
        <Panel title="Evidence summary" description="See how each test result or code finding relates to this requirement.">
          <div className="evidence-summary-list">
            <EvidenceSummary icon={<CheckCircle2 size={17} />} label="Supporting" value={supporting.length} tone="green" />
            <EvidenceSummary icon={<XCircle size={17} />} label="Contradicting" value={contradicting.length} tone="red" />
            <EvidenceSummary icon={<CircleHelp size={17} />} label="Insufficient" value={evidence.filter((item) => item.relationship === "INSUFFICIENT").length} tone="amber" />
            <EvidenceSummary icon={<Link2 size={17} />} label="Linked test cases" value={tests.length} tone="blue" />
          </div>
          {requirement.sub_requirements && requirement.sub_requirements.length > 0 && (
            <div className="detail-gaps">
              <strong>Declared scopes</strong>
              <p>{requirement.sub_requirements.join(", ")}</p>
            </div>
          )}
          {requirement.evidence_gaps.length > 0 && (
            <div className="detail-gaps">
              <strong>Evidence gaps</strong>
              {requirement.evidence_gaps.map((gap, index) => <p key={`${index}-${gap}`}>{gap}</p>)}
            </div>
          )}
        </Panel>
      </div>

      <Panel title="Supporting evidence" description="Evidence explicitly associated with this requirement">
        <EvidenceSection evidence={supporting} empty="No supporting evidence was explicitly mapped." />
      </Panel>

      <Panel title="Contradicting evidence" description="Only direct, explicitly mapped counter-evidence is shown">
        <EvidenceSection evidence={contradicting} empty="No contradicting evidence was explicitly mapped." />
      </Panel>

      <Panel title="Partial and insufficient evidence" description="Normalized evidence that does not fully support or directly contradict the requirement">
        <EvidenceSection
          evidence={[...partiallySupporting, ...insufficient]}
          empty="No partial or insufficient evidence records were associated."
        />
      </Panel>

      <Panel title="Functional test results" description={`${tests.length} test${tests.length === 1 ? "" : "s"} explicitly mapped to ${requirement.requirement_id}`}>
        {tests.length === 0 ? (
          <EmptyState icon={<CheckCircle2 size={21} />} title="No mapped test results" description="No functional result with this requirement ID was returned." />
        ) : (
          <div className="compact-list">
            {tests.map((test, index) => <DetailTest key={`${test.test_id ?? "case"}-${index}`} test={test} />)}
          </div>
        )}
      </Panel>

      <section className="recommended-action">
        <div><ShieldAlert size={18} /><strong>Recommended next step</strong></div>
        <p>{requirement.recommended_action}</p>
      </section>
    </div>
  );
}

function CodeMappingLocation({
  name,
  nodeType,
  line,
}: {
  name: string;
  nodeType: string;
  line: number;
}) {
  return (
    <div className="code-location">
      <div className="code-file-icon"><FileCode2 size={17} /></div>
      <div><strong>{name}</strong><span>{nodeType} · line {line}</span></div>
      <span className="code-ref">AST match</span>
    </div>
  );
}

function EvidenceSummary({
  icon,
  label,
  value,
  tone,
}: {
  icon: React.ReactNode;
  label: string;
  value: number;
  tone: string;
}) {
  return <div className="evidence-summary"><span className={`evidence-summary-icon ${tone}`}>{icon}</span><span>{label}</span><strong>{value}</strong></div>;
}

function EvidenceSection({ evidence, empty }: { evidence: Evidence[]; empty: string }) {
  if (evidence.length === 0) {
    return <div className="inline-empty"><CircleHelp size={17} />{empty}</div>;
  }
  return (
    <div className="evidence-list">
      {evidence.map((item, index) => (
        <div className="evidence-row" key={item.evidence_id ?? index}>
          <div className="evidence-icon"><Link2 size={15} /></div>
          <div className="evidence-copy"><strong>{item.finding ?? "Finding text unavailable"}</strong><span>{item.evidence_id} · {item.source_tool ?? "Analyzer"}{item.sub_requirement_id ? ` · scope ${item.sub_requirement_id}` : ""}{item.file ? ` · ${item.file}` : ""}{typeof item.line_start === "number" ? `:${item.line_start}` : ""}</span></div>
          <StatusBadge status={item.relationship} small />
        </div>
      ))}
    </div>
  );
}

function DetailTest({ test }: { test: TestResult }) {
  const StatusIcon =
    test.status === "PASSED"
      ? CheckCircle2
      : test.status === "FAILED"
        ? XCircle
        : CircleHelp;
  return (
    <div className="detail-test">
      <div className="test-result-icon"><StatusIcon size={16} /></div>
      <div className="test-result-copy"><strong>{test.test_id ?? "Unnamed test"}</strong><span>{test.function ?? "Function unavailable"}{test.sub_requirement_id ? ` · scope ${test.sub_requirement_id}` : ""} · {test.execution_duration_seconds.toFixed(3)}s</span>{test.error_message && <small>{test.error_message}</small>}</div>
      <StatusBadge status={test.status} small />
      <details className="test-output-details">
        <summary>Expected and actual output</summary>
        <pre>Expected: {formatValue(test.expected_output)}{"\n"}Actual: {formatValue(test.actual_output)}</pre>
      </details>
    </div>
  );
}

function formatValue(value: unknown): string {
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value) ?? String(value);
  } catch {
    return "Unavailable";
  }
}
