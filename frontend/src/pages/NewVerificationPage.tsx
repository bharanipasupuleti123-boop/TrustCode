import { useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  AlertCircle,
  Braces,
  ChevronDown,
  ChevronUp,
  Code2,
  FlaskConical,
  FileCode2,
  FileJson2,
  FilePlus2,
  Info,
  LoaderCircle,
  Play,
  ShieldCheck,
  Upload,
  X,
} from "lucide-react";
import { ErrorBanner, PageHeading } from "../components";
import { api, type VerifyPayload } from "../api";
import type { RequirementExtraction } from "../types";
import demoScenario from "../demoScenario";

const SOURCE_MAX = 1_000_000;
const REQUIREMENTS_MAX = 50_000;
const BODY_MAX = 2_500_000;
const TEST_CASES_MAX = 500_000;

const sampleSource = `def calculate_total(items):
    """Return the sum of item prices."""
    return sum(items)
`;

interface FormErrors {
  projectName?: string;
  requirements?: string;
  sourceCode?: string;
  testCases?: string;
  requirementScopes?: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isTestCase(
  value: unknown,
): value is VerifyPayload["test_cases"][number] {
  if (!isRecord(value)) return false;
  return (
    typeof value.test_id === "string" &&
    value.test_id.trim().length > 0 &&
    value.test_id.length <= 128 &&
    typeof value.function === "string" &&
    value.function.trim().length > 0 &&
    value.function.length <= 256 &&
    Array.isArray(value.args) &&
    value.args.length <= 100 &&
    "expected" in value &&
    (value.requirement_id === undefined ||
      value.requirement_id === null ||
      (typeof value.requirement_id === "string" &&
        value.requirement_id.trim().length > 0 &&
        value.requirement_id.length <= 128)) &&
    (value.sub_requirement_id === undefined ||
      value.sub_requirement_id === null ||
      (typeof value.sub_requirement_id === "string" &&
        value.sub_requirement_id.trim().length > 0 &&
        value.sub_requirement_id.length <= 128)) &&
    (value.expected_behavior_valid === undefined ||
      value.expected_behavior_valid === null ||
      typeof value.expected_behavior_valid === "boolean")
  );
}

function isTestCaseArray(
  value: unknown,
): value is VerifyPayload["test_cases"] {
  return Array.isArray(value) && value.every(isTestCase);
}

function isRequirementScopes(value: unknown): value is Record<string, string[]> {
  return (
    isRecord(value) &&
    Object.keys(value).length <= 100 &&
    Object.entries(value).every(
      ([requirementId, scopes]) =>
        /^REQ-\d{3,}$/.test(requirementId) &&
        Array.isArray(scopes) &&
        scopes.length > 0 &&
        scopes.every(
          (scope) =>
            typeof scope === "string" &&
            scope.trim() === scope &&
            scope.length > 0 &&
            scope.length <= 128,
        ) &&
        new Set(scopes).size === scopes.length,
    )
  );
}

export function NewVerificationPage({
  initialPayload,
  onSubmit,
  isRunning,
  backendAvailable,
  backendError,
  executionEnabled,
}: {
  initialPayload: VerifyPayload | null;
  onSubmit: (payload: VerifyPayload) => Promise<void>;
  isRunning: boolean;
  backendAvailable: boolean;
  backendError: string | null;
  executionEnabled: boolean;
}) {
  const [projectName, setProjectName] = useState(initialPayload?.project_name ?? "");
  const [requirements, setRequirements] = useState(initialPayload?.requirements ?? "");
  const [sourceCode, setSourceCode] = useState(initialPayload?.source_code ?? "");
  const [testCasesJson, setTestCasesJson] = useState(() =>
    JSON.stringify(initialPayload?.test_cases ?? [], null, 2),
  );
  const [requirementScopesJson, setRequirementScopesJson] = useState(() =>
    JSON.stringify(initialPayload?.requirement_scopes ?? {}, null, 2),
  );
  const [testTimeout, setTestTimeout] = useState(
    initialPayload?.configuration?.test_timeout ?? 5,
  );
  const [securityTimeout, setSecurityTimeout] = useState(
    initialPayload?.configuration?.security_timeout ?? 30,
  );
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [errors, setErrors] = useState<FormErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [extractionPreview, setExtractionPreview] = useState<RequirementExtraction | null>(null);
  const [extractionError, setExtractionError] = useState<string | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [sourceFilename, setSourceFilename] = useState("");
  const [testFilename, setTestFilename] = useState("");
  const [testCaseCount, setTestCaseCount] = useState(
    initialPayload?.test_cases.length ?? 0,
  );
  const sourceInput = useRef<HTMLInputElement>(null);
  const testsInput = useRef<HTMLInputElement>(null);

  function handleSourceUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".py")) {
      setErrors((current) => ({ ...current, sourceCode: "Choose a .py file." }));
      event.target.value = "";
      return;
    }
    if (file.size > SOURCE_MAX) {
      setErrors((current) => ({
        ...current,
        sourceCode: "Python files must be 1 MB or smaller.",
      }));
      event.target.value = "";
      return;
    }
    void file.text().then((text) => {
      setSourceCode(text);
      setSourceFilename(file.name);
      setErrors((current) => ({ ...current, sourceCode: undefined }));
    }).catch(() => {
      setErrors((current) => ({
        ...current,
        sourceCode: "The selected Python file could not be read.",
      }));
    });
    event.target.value = "";
  }

  function handleTestUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".json")) {
      setErrors((current) => ({ ...current, testCases: "Choose a .json file." }));
      event.target.value = "";
      return;
    }
    if (file.size > TEST_CASES_MAX) {
      setErrors((current) => ({
        ...current,
        testCases: "Test-case JSON files must be 500 KB or smaller.",
      }));
      event.target.value = "";
      return;
    }
    void file.text().then((text) => {
      try {
        const parsed: unknown = JSON.parse(text);
        const cases = Array.isArray(parsed)
          ? parsed
          : isRecord(parsed)
            ? parsed.test_cases
            : null;
        if (!Array.isArray(cases)) {
          throw new Error("JSON must contain an array of test cases.");
        }
        const badIndex = cases.findIndex((testCase) => !isTestCase(testCase));
        if (badIndex >= 0) {
          throw new Error(
            `Test case ${badIndex + 1} exceeds the allowed field limits or is missing test_id, function, args (array), and expected.`,
          );
        }
        if (cases.length > 500) {
          throw new Error("You can submit up to 500 test cases.");
        }
        setTestCasesJson(JSON.stringify(cases, null, 2));
        setTestCaseCount(cases.length);
        setTestFilename(file.name);
        setErrors((current) => ({ ...current, testCases: undefined }));
      } catch (error) {
        setErrors((current) => ({
          ...current,
          testCases:
            error instanceof Error ? error.message : "Invalid JSON test-case file.",
        }));
      }
    }).catch(() => {
      setErrors((current) => ({
        ...current,
        testCases: "The selected JSON file could not be read.",
      }));
    });
    event.target.value = "";
  }

  function useSampleSource() {
    setSourceCode(sampleSource);
    setSourceFilename("");
    setErrors((current) => ({ ...current, sourceCode: undefined }));
  }

  async function previewExtraction() {
    if (!requirements.trim() || extracting || isRunning) return;
    setExtracting(true);
    setExtractionError(null);
    setExtractionPreview(null);
    try {
      const result = await api.extractRequirements(requirements);
      setExtractionPreview(result);
    } catch (error: unknown) {
      setExtractionError(
        error instanceof Error
          ? error.message
          : "Requirement extraction could not be completed.",
      );
    } finally {
      setExtracting(false);
    }
  }

  function loadDemoScenario() {
    setProjectName(demoScenario.project_name);
    setRequirements(demoScenario.requirements);
    setSourceCode(demoScenario.source_code);
    setTestCasesJson(JSON.stringify(demoScenario.test_cases, null, 2));
    setRequirementScopesJson(
      JSON.stringify(demoScenario.requirement_scopes, null, 2),
    );
    setTestCaseCount(demoScenario.test_cases.length);
    setSourceFilename("");
    setTestFilename("");
    setTestTimeout(demoScenario.configuration.test_timeout);
    setSecurityTimeout(demoScenario.configuration.security_timeout);
    setErrors({});
    setFormError(null);
    setExtractionPreview(null);
    setExtractionError(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    let testCases: unknown;
    try {
      const parsed: unknown = JSON.parse(testCasesJson);
      testCases = Array.isArray(parsed)
        ? parsed
        : isRecord(parsed) && Array.isArray(parsed.test_cases)
          ? parsed.test_cases
          : isRecord(parsed) && Array.isArray(parsed.tests)
            ? parsed.tests
            : parsed;
    } catch {
      setErrors((current) => ({ ...current, testCases: "Enter valid JSON." }));
      return;
    }
    let requirementScopes: unknown;
    try {
      requirementScopes = JSON.parse(requirementScopesJson);
    } catch {
      setErrors((current) => ({
        ...current,
        requirementScopes: "Enter valid JSON for the requirement scopes.",
      }));
      return;
    }
    const nextErrors: FormErrors = {};
    if (!projectName.trim()) nextErrors.projectName = "Enter a project name.";
    if (projectName.trim().length > 120) {
      nextErrors.projectName = "Project names must be 120 characters or fewer.";
    }
    if (!requirements.trim()) {
      nextErrors.requirements = "Add at least one natural-language requirement.";
    } else if (requirements.length > REQUIREMENTS_MAX) {
      nextErrors.requirements = "Requirements must be 50,000 characters or fewer.";
    }
    if (!sourceCode.trim()) {
      nextErrors.sourceCode = "Add Python code or upload a .py file.";
    } else if (sourceCode.length > SOURCE_MAX) {
      nextErrors.sourceCode = "Python source must be 1 MB or smaller.";
    }
    if (errors.sourceCode) nextErrors.sourceCode = errors.sourceCode;
    if (!Array.isArray(testCases)) {
      nextErrors.testCases = "Test cases must be a JSON array.";
    } else if (testCases.length > 500) {
      nextErrors.testCases = "You can submit up to 500 test cases.";
    } else {
      const badIndex = testCases.findIndex((item) => !isTestCase(item));
      if (badIndex >= 0) {
        nextErrors.testCases =
          `Test case ${badIndex + 1} exceeds the allowed field limits or is missing test_id, function, args (array), and expected.`;
      } else {
        const invalidScopeLink = testCases.findIndex(
          (item) =>
            isRecord(item) &&
            item.sub_requirement_id !== undefined &&
            item.sub_requirement_id !== null &&
            typeof item.requirement_id !== "string",
        );
        if (invalidScopeLink >= 0) {
          nextErrors.testCases =
            `Test case ${invalidScopeLink + 1} needs a requirement_id when sub_requirement_id is supplied.`;
        }
      }
      if (errors.testCases) nextErrors.testCases = errors.testCases;
    }
    if (!isRequirementScopes(requirementScopes)) {
      nextErrors.requirementScopes =
        "Scopes must be a JSON object mapping REQ IDs to unique, non-empty scope ID arrays.";
    }
    const requestSize = new Blob([
      JSON.stringify({
        project_name: projectName,
        requirements,
        source_code: sourceCode,
        test_cases: testCases,
        requirement_scopes: requirementScopes,
        configuration: {
          test_timeout: testTimeout,
          security_timeout: securityTimeout,
        },
      }),
    ]).size;
    if (requestSize > BODY_MAX) {
      nextErrors.sourceCode =
        "The combined request is larger than 2.5 MB. Reduce the source code or test data.";
    }
    if (Object.keys(nextErrors).length > 0) {
      setErrors(nextErrors);
      return;
    }
    if (!isTestCaseArray(testCases) || !isRequirementScopes(requirementScopes)) {
      return;
    }

    try {
      await onSubmit({
        project_name: projectName.trim(),
        requirements: requirements.trim(),
        source_code: sourceCode,
        test_cases: testCases,
        requirement_scopes: requirementScopes,
        configuration: {
          test_timeout: testTimeout,
          security_timeout: securityTimeout,
        },
      });
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Unable to submit verification.");
    }
  }

  const lineCount = Math.max(1, sourceCode.split("\n").length);

  return (
    <div className="page-stack">
      <PageHeading
        eyebrow="NEW VERIFICATION"
        title="Verify a Python project"
        description="Submit source code, requirements, and optional test cases for analysis."
        action={
          <button
            className="button button-secondary button-sm"
            type="button"
            onClick={loadDemoScenario}
          >
            <FlaskConical size={15} /> Load example
          </button>
        }
      />

      {!backendAvailable && (
        <ErrorBanner
          message={
            backendError
              ? `The analysis service is unavailable: ${backendError}`
              : "Analysis is temporarily unavailable. You can prepare this form and try again shortly."
          }
        />
      )}
      {backendAvailable && !executionEnabled && (
        <div className="warning-banner" role="status">
          <ShieldCheck size={17} />
          <div>
            <strong>Functional tests are unavailable</strong>
            <p>
              A secure test environment is unavailable right now. Source checks can
              still run, but supplied test cases will be marked not run.
            </p>
          </div>
        </div>
      )}
      {backendAvailable && executionEnabled && (
        <div className="warning-banner" role="status">
          <ShieldCheck size={17} />
          <div>
            <strong>Functional tests are available</strong>
            <p>
              Supplied test cases run in an isolated environment with limits on
              files, network access, and runtime.
            </p>
          </div>
        </div>
      )}
      {formError && <ErrorBanner message={formError} />}

      <form className="verification-form" onSubmit={(event) => void submit(event)} noValidate>
        <div className="form-main-column">
          <section className="form-section">
            <div className="section-title-row">
              <div className="section-step">01</div>
              <div>
                <h2>Project details</h2>
                <p>Name this analysis run.</p>
              </div>
            </div>
            <label className="field-label" htmlFor="project-name">Project name <span className="required-mark">*</span></label>
            <input
              id="project-name"
              className={`text-input ${errors.projectName ? "input-invalid" : ""}`}
              placeholder="e.g. Invoice service"
              value={projectName}
              maxLength={120}
              onChange={(event) => {
                setProjectName(event.target.value);
                setErrors((current) => ({ ...current, projectName: undefined }));
              }}
              aria-invalid={Boolean(errors.projectName)}
              aria-describedby={errors.projectName ? "project-name-error" : undefined}
            />
            {errors.projectName && <FieldError id="project-name-error">{errors.projectName}</FieldError>}
          </section>

          <section className="form-section">
            <div className="section-title-row">
              <div className="section-step">02</div>
              <div>
                <h2>Requirements</h2>
                <p>Enter one expected behavior per line or sentence.</p>
              </div>
            </div>
            <label className="field-label" htmlFor="requirements">Natural-language requirements <span className="required-mark">*</span></label>
            <textarea
              id="requirements"
              className={`text-area requirement-area ${errors.requirements ? "input-invalid" : ""}`}
              placeholder={"The service calculates the total of all item prices.\nThe service rejects an empty item list."}
              value={requirements}
              maxLength={REQUIREMENTS_MAX}
              onChange={(event) => {
                setRequirements(event.target.value);
                setExtractionPreview(null);
                setExtractionError(null);
                setErrors((current) => ({ ...current, requirements: undefined }));
              }}
              aria-invalid={Boolean(errors.requirements)}
              aria-describedby={errors.requirements ? "requirements-error" : "requirements-hint"}
            />
            <div className="field-foot">
              {errors.requirements ? (
                <FieldError id="requirements-error">{errors.requirements}</FieldError>
              ) : (
                <span id="requirements-hint" className="field-hint"><Info size={13} /> Each statement is extracted as a separate requirement.</span>
              )}
              <span className="char-count">{requirements.length.toLocaleString()} / {REQUIREMENTS_MAX.toLocaleString()}</span>
            </div>
            <div className="extraction-preview-actions">
              <button
                className="button button-secondary button-sm"
                type="button"
                onClick={() => void previewExtraction()}
                disabled={!requirements.trim() || extracting || isRunning || !backendAvailable}
              >
                {extracting ? <LoaderCircle size={15} className="spin" /> : <Braces size={15} />}
                {extracting ? "Extracting…" : "Preview extracted requirements"}
              </button>
              {extractionPreview && (
                <span className="field-hint" aria-live="polite">
                  {extractionPreview.total_requirements} atomic requirement{extractionPreview.total_requirements === 1 ? "" : "s"}
                  {" · "}{extractionPreview.ambiguous_count} flagged for review
                </span>
              )}
            </div>
            {extractionError && <ErrorBanner message={extractionError} />}
            {extractionPreview && (
              <div className="extraction-preview-list" aria-live="polite">
                {extractionPreview.requirements.map((requirement) => (
                  <article className="extraction-preview-item" key={requirement.requirement_id}>
                    <div className="mapping-row-heading">
                      <strong>{requirement.requirement_id}</strong>
                      <span>{requirement.priority} priority</span>
                    </div>
                    <p>{requirement.atomic_text}</p>
                    {requirement.is_ambiguous && (
                      <p className="warning-copy">
                        Review: {requirement.ambiguity_reason ?? "This requirement may need clearer acceptance criteria."}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="form-section">
            <div className="section-title-row">
              <div className="section-step">03</div>
              <div>
                <h2>Python source</h2>
                <p>Paste the source or upload a Python file.</p>
              </div>
            </div>
            <div className="editor-toolbar">
              <div className="editor-tab"><Code2 size={15} /> {sourceFilename || "submission.py"} <span className="tab-dot" /></div>
              <div className="toolbar-actions">
                <button className="subtle-button" type="button" onClick={useSampleSource}>Use example</button>
                <button className="subtle-button" type="button" onClick={() => sourceInput.current?.click()}><Upload size={14} /> Upload .py</button>
                <input ref={sourceInput} className="visually-hidden" type="file" accept=".py,text/x-python,text/plain" onChange={handleSourceUpload} aria-label="Upload Python source file" />
              </div>
            </div>
            <div className={`code-editor ${errors.sourceCode ? "editor-invalid" : ""}`}>
              <div className="line-numbers" aria-hidden="true">
                {Array.from({ length: lineCount }, (_, index) => <span key={index}>{index + 1}</span>)}
              </div>
              <textarea
                aria-label="Python source code"
                aria-invalid={Boolean(errors.sourceCode)}
                aria-describedby={errors.sourceCode ? "source-code-error" : "source-code-hint"}
                spellCheck={false}
                autoCapitalize="off"
                autoCorrect="off"
                className="code-input"
                placeholder={sampleSource}
                maxLength={SOURCE_MAX}
                value={sourceCode}
                onChange={(event) => {
                  setSourceCode(event.target.value);
                  setSourceFilename("");
                  setErrors((current) => ({ ...current, sourceCode: undefined }));
                }}
              />
            </div>
            <div className="field-foot">
              {errors.sourceCode ? (
                <FieldError id="source-code-error">{errors.sourceCode}</FieldError>
              ) : (
                <span id="source-code-hint" className="field-hint"><ShieldCheck size={13} /> Python syntax is checked before verification.</span>
              )}
              <span className="char-count">{new Blob([sourceCode]).size.toLocaleString()} bytes / {SOURCE_MAX.toLocaleString()}</span>
            </div>
          </section>

          <section className="form-section">
            <div className="section-title-row">
              <div className="section-step">04</div>
              <div>
                <h2>Functional test cases <span className="optional-label">Optional</span></h2>
                <p>Provide JSON tests with a test ID, function, arguments, and expected value.</p>
              </div>
            </div>
            <div className="testcase-toolbar">
              <div className="editor-tab"><Braces size={15} /> Test cases JSON</div>
              <button className="subtle-button" type="button" onClick={() => testsInput.current?.click()}>
                <Upload size={14} /> Upload JSON
              </button>
              <input ref={testsInput} className="visually-hidden" type="file" accept=".json,application/json" onChange={handleTestUpload} aria-label="Upload JSON test cases" />
            </div>
            {testFilename && (
              <div className="upload-chip">
                <FileJson2 size={15} /><span>{testFilename} · {testCaseCount} test case{testCaseCount === 1 ? "" : "s"}</span>
                <button type="button" aria-label="Clear uploaded test file" onClick={() => { setTestFilename(""); setTestCasesJson("[]"); setTestCaseCount(0); }}><X size={14} /></button>
              </div>
            )}
            <textarea
              aria-label="JSON test cases"
              aria-invalid={Boolean(errors.testCases)}
              aria-describedby={errors.testCases ? "test-cases-error" : "test-cases-hint"}
              spellCheck={false}
              className={`text-area json-editor ${errors.testCases ? "input-invalid" : ""}`}
              maxLength={TEST_CASES_MAX}
              value={testCasesJson}
              onChange={(event) => {
                setTestCasesJson(event.target.value);
                setTestFilename("");
                setErrors((current) => ({ ...current, testCases: undefined }));
                try {
                  const parsed: unknown = JSON.parse(event.target.value);
                  setTestCaseCount(Array.isArray(parsed) ? parsed.length : 0);
                } catch {
                  setTestCaseCount(0);
                }
              }}
            />
            {errors.testCases ? (
              <FieldError id="test-cases-error">{errors.testCases}</FieldError>
            ) : (
              <p id="test-cases-hint" className="field-hint"><Info size={13} /> Accepted format: a JSON array. Use <code>requirement_id</code> to explicitly map a test.</p>
            )}
          </section>

          <section className="form-section">
            <div className="section-title-row">
              <div className="section-step">05</div>
              <div>
                <h2>Requirement scopes <span className="optional-label">Optional</span></h2>
                <p>Declare separately verifiable parts when a requirement has multiple scopes. IDs must match the extracted REQ identifiers.</p>
              </div>
            </div>
            <label className="field-label" htmlFor="requirement-scopes">Scope declarations JSON</label>
            <textarea
              id="requirement-scopes"
              aria-label="Requirement scope declarations JSON"
              spellCheck={false}
              className={`text-area json-editor ${errors.requirementScopes ? "input-invalid" : ""}`}
              value={requirementScopesJson}
              onChange={(event) => {
                setRequirementScopesJson(event.target.value);
                setErrors((current) => ({ ...current, requirementScopes: undefined }));
              }}
              aria-invalid={Boolean(errors.requirementScopes)}
              aria-describedby={errors.requirementScopes ? "requirement-scopes-error" : "requirement-scopes-hint"}
            />
            {errors.requirementScopes ? (
              <FieldError id="requirement-scopes-error">{errors.requirementScopes}</FieldError>
            ) : (
              <p id="requirement-scopes-hint" className="field-hint"><Info size={13} /> Example: <code>{"{\"REQ-001\":[\"create\",\"update\"]}"}</code>. Scope declarations affect partial-coverage decisions only when test evidence identifies a declared scope.</p>
            )}
          </section>
        </div>

        <aside className="form-side-column">
          <div className="run-card">
            <div className="run-card-heading">
              <div className="run-card-icon"><Play size={18} fill="currentColor" /></div>
              <div><strong>Ready to verify?</strong><span>Review the request summary</span></div>
            </div>
            <div className="request-summary">
              <SummaryLine icon={<FilePlus2 size={15} />} label="Project" value={projectName.trim() || "Not set"} />
              <SummaryLine icon={<FileCode2 size={15} />} label="Source" value={sourceCode ? `${new Blob([sourceCode]).size.toLocaleString()} bytes` : "Not added"} />
              <SummaryLine icon={<FileJson2 size={15} />} label="Requirements" value={requirements.trim() ? "Provided" : "Not added"} />
              <SummaryLine icon={<Braces size={15} />} label="Test cases" value={`${testCaseCount} supplied`} />
              <SummaryLine icon={<Braces size={15} />} label="Scope declarations" value={requirementScopesJson.trim() && requirementScopesJson.trim() !== "{}" ? "Provided" : "None"} />
            </div>
            <button
              className="button button-primary run-button"
              type="submit"
              disabled={isRunning || !backendAvailable}
            >
              {isRunning ? <LoaderCircle size={17} className="spin" /> : <Play size={16} fill="currentColor" />}
              {isRunning ? "Verification running…" : "Run verification"}
            </button>
            <p className="run-note"><ShieldCheck size={14} /> Compare requirements with test outcomes, source findings, and security observations.</p>
          </div>

          <div className="config-card">
            <button
              type="button"
              className="config-toggle"
              onClick={() => setAdvancedOpen((open) => !open)}
              aria-expanded={advancedOpen}
            >
              <span><ChevronDown size={16} className={advancedOpen ? "rotate-180" : ""} /> Advanced configuration</span>
              {advancedOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
            </button>
            {advancedOpen && (
              <div className="config-fields">
                <label>
                  <span>Functional test timeout</span>
                  <div className="number-control">
                    <input type="number" min={0.1} max={30} step={0.5} value={testTimeout} onChange={(event) => setTestTimeout(Math.min(30, Math.max(0.1, Number(event.target.value) || 0.1)))} />
                    <small>sec</small>
                  </div>
                </label>
                <label>
                  <span>Security scan timeout</span>
                  <div className="number-control">
                    <input type="number" min={0.1} max={120} step={1} value={securityTimeout} onChange={(event) => setSecurityTimeout(Math.min(120, Math.max(0.1, Number(event.target.value) || 0.1)))} />
                    <small>sec</small>
                  </div>
                </label>
                <p>Timeouts are capped to keep each analysis within a safe runtime.</p>
              </div>
            )}
          </div>

          <div className="privacy-note">
            <ShieldCheck size={17} />
            <div><strong>Source and report handling</strong><p>Your source is sent to the configured analysis service, where a temporary working copy is used. Reports are saved for later access and may include findings, source excerpts, and test outputs.</p></div>
          </div>
        </aside>
      </form>
    </div>
  );
}

function SummaryLine({
  icon,
  label,
  value,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
}) {
  return <div className="summary-line"><span>{icon}{label}</span><strong>{value}</strong></div>;
}

function FieldError({ children, id }: { children: string; id?: string }) {
  return <span id={id} className="field-error"><AlertCircle size={13} />{children}</span>;
}
