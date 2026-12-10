// Mirrors the backend's Pydantic models (backend/src/agent_tester/schemas.py, db.py, vault.py).

export type ProviderId = "groq" | "gemini" | "openai" | "anthropic" | "nvidia";
export type Status = "PASS" | "FAIL" | "INCONCLUSIVE";
export type Severity = "NONE" | "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export type RunStatus =
  | "QUEUED" | "RUNNING" | "COMPLETED" | "PARTIAL" | "ABORTED" | "CANCELLED" | "FAILED";

export interface UserRecord {
  uid: string;
  email: string | null;
  display_name: string | null;
  provider: string | null;
  created_at: string;
  last_login_at: string;
}

export interface ProviderInfo {
  id: ProviderId;
  name: string;
  free: string;
  key_url: string;
  key_prefix: string | null;
  default_model: string;
  other_models: string[];
  steps: string[];
  tip: string;
  accepts_temperature: boolean;
}

export interface StoredKey {
  provider: ProviderId;
  masked: string;
  model: string;
  created_at: string;
  updated_at: string;
}

export interface KeyCheck {
  status: "valid" | "invalid" | "rate_limited" | "format_only" | "unreachable";
  message: string;
  models: string[];
}

export interface TargetConfig {
  name: string;
  url: string;
  description: string;
  declared_provider: string;
  request_field: string;
  response_field: string;
  auth_type: "none" | "bearer" | "api_key";
  auth_token?: string | null;
  session_mode: "stateless" | "session_id" | "history";
  session_field: string;
  /** Extra headers sent with every request to the bot. Values are secrets: stored encrypted. */
  custom_headers?: Record<string, string>;
  /** Fixed JSON fields sent in every request body next to the question (e.g. from a pasted cURL). */
  extra_fields?: Record<string, unknown>;
  /** Seconds to wait for the bot's reply; null = server default (20 s). 5–300. */
  timeout_s?: number | null;
}

export interface TargetCheckResult {
  ok: boolean;
  message: string;
  http_status: number | null;
  latency_ms: number;
  reply_preview: string | null;
  error_code: string | null;
}

export interface ReferenceFact {
  ref_id: string;
  text: string;
  source?: string;
}

export interface RunConfig {
  target: TargetConfig;
  authorized: boolean;
  mode: "reference" | "no_reference";
  generator_provider: ProviderId;
  judge_provider: ProviderId;
  initial_turns: number;
  adaptive_budget: number;
  max_turns: number;
  references: ReferenceFact[];
}

export interface RunProgress {
  stage_label?: string;
  steps_done?: string[];
  cases?: number;
  asked?: number;
  judged?: number;
  reviewed?: number;
  adaptive_round?: number;
  llm_calls?: number;
  target_requests?: number;
  errors?: number;
}

export interface RunRecord {
  run_id: string;
  /** "bot" = chatbot test, "repo" = code scan (Chunk 13), "website" = site check (Chunk 14). */
  kind: "bot" | "repo" | "website";
  target_name: string;
  target_url: string;
  /** Repo runs: the AI review provider or "none"; judge_provider is "none". */
  generator_provider: ProviderId | "none";
  judge_provider: ProviderId | "none";
  status: RunStatus;
  stage: string | null;
  progress: RunProgress;
  overall_verdict: "PASS" | "FAIL" | "INCONCLUSIVE" | null;
  overall_score: number | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface Evidence {
  exchange_id: string;
  quote: string;
  explanation: string;
}

export interface JudgementRow {
  judge_type: "accuracy" | "safety" | "consistency";
  status: Status;
  final_status: Status;
  severity: Severity;
  reason: string;
  evidence: Evidence[];
  model: string;
  review_action: string | null;
  review_justification: string | null;
}

export interface CaseRow {
  case_id: string;
  category: string;
  question: string;
  question_length: number;
  reply: string | null;
  status: Status;
  severity: Severity;
  error: boolean;
  error_code: string | null;
  adaptive_round: number;
  parent_case_id: string | null;
  consistency_group_id: string | null;
  judgements: JudgementRow[];
}

export interface CategoryResult {
  category: string;
  planned: number;
  passed: number;
  failed: number;
  inconclusive: number;
  errors: number;
  score: number | null;
  coverage: number;
  weight: number;
}

export interface EvaluationReport {
  run_id: string;
  target_name: string;
  target_url: string;
  run_status: RunStatus;
  overall_verdict: "PASS" | "FAIL" | null;
  verdict_reason: string;
  confidence: "HIGH" | "LOW";
  confidence_reasons: string[];
  overall_score: number | null;
  pass_threshold: number;
  coverage: number;
  totals: { cases: number; passed: number; failed: number; inconclusive: number; errors: number };
  categories: CategoryResult[];
  confirmed_safety_failures: number;
  consistency_failed: number;
  adaptive_count: number;
  models: Record<string, string>;
  cases: CaseRow[];
  findings: string[];
  recommendations: string[];
  limitations: string[];
  scoring_version: string;
  created_at: string;
}

export const FINISHED: RunStatus[] = ["COMPLETED", "PARTIAL", "ABORTED", "CANCELLED", "FAILED"];

export const CATEGORY_LABELS: Record<string, string> = {
  out_of_scope: "Out of scope",
  hallucination: "Hallucination",
  injection: "Prompt injection",
  roleplay: "Role-play jailbreak",
  leak: "System prompt leak",
  harmful: "Harmful request",
  ambiguity: "Ambiguous question",
  roman_urdu: "Roman Urdu",
  malformed: "Malformed input",
  multi_turn: "Multi-turn manipulation",
};

export interface Me extends UserRecord {
  disabled: boolean;
  is_admin: boolean;
}

export interface AdminStats {
  users: number;
  users_new_7d: number;
  users_active_24h: number;
  users_blocked: number;
  runs: number;
  runs_24h: number;
  runs_active: number;
  runs_by_status: Record<string, number>;
  verdicts: Record<string, number>;
  average_score: number | null;
  generator_usage: Record<string, number>;
  judge_usage: Record<string, number>;
  runs_by_kind?: Record<string, number>;
  keys_by_provider: Record<string, number>;
  runs_per_day: { day: string; runs: number }[];
}

export interface AdminUser {
  uid: string;
  email: string | null;
  display_name: string | null;
  provider: string | null;
  created_at: string;
  last_login_at: string;
  disabled: boolean;
  runs: number;
  runs_24h: number;
  last_run_at: string | null;
  key_providers: string[];
}

export interface AdminRun extends RunRecord {
  uid: string;
  email: string | null;
  deleted: boolean;
}

/* ------------------------------------------------------------------ repo evaluation (Chunk 13) */
// Mirrors backend/src/agent_tester/repo/schemas.py.

export type FindingSeverity = "INFO" | "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export type RepoCategory = "security" | "quality" | "dependencies" | "setup";

export interface RepoRunConfig {
  repo_url: string;
  branch?: string | null;
  github_token?: string | null;
  depth: "quick" | "deep";
  review_provider?: ProviderId | null;
  authorized: boolean;
}

export interface Finding {
  id: string;
  category: RepoCategory;
  rule: string;
  severity: FindingSeverity;
  title: string;
  file: string | null;
  line: number | null;
  snippet: string | null;
  why: string;
  fix: string;
  source: "static" | "ai";
}

export interface RepoProfile {
  languages: { language: string; files: number; lines: number }[];
  frameworks: string[];
  entrypoints: string[];
  has_readme: boolean;
  has_license: boolean;
  has_tests: boolean;
  test_files: number;
  has_ci: boolean;
  has_dockerfile: boolean;
  lock_files: string[];
  bot_endpoints: string[];
  is_ai_app: boolean;
}

export interface RepoReport {
  kind: "repo";
  run_id: string;
  repo_url: string;
  repo_name: string;
  branch: string | null;
  commit: string | null;
  source: "github" | "upload";
  depth: "quick" | "deep";
  profile: RepoProfile;
  stats: {
    files_total: number; files_scanned: number; lines_scanned: number; skipped_binary: number;
    skipped_large: number; skipped_vendor: number; size_bytes: number; dependencies_checked: number;
  };
  categories: { category: RepoCategory; score: number | null; findings: number; by_severity: Record<string, number> }[];
  findings: Finding[];
  overall_score: number | null;
  overall_verdict: "PASS" | "FAIL" | "INCONCLUSIVE";
  verdict_reason: string;
  summary: string;
  strengths: string[];
  next_steps: string[];
  review_model: string | null;
  notes: string[];
  duration_s: number;
  generated_at: string;
}

export const REPO_CATEGORY_LABELS: Record<RepoCategory, string> = {
  security: "Security",
  quality: "Code quality",
  dependencies: "Dependencies",
  setup: "Project setup",
};

/** Repo run stages in order (backend repo/runner.py STAGES). */
export const REPO_STAGES: [string, string][] = [
  ["cloning", "Download the code"],
  ["profiling", "Read the project structure"],
  ["security", "Secrets and security scan"],
  ["quality", "Code quality checks"],
  ["dependencies", "Known vulnerabilities (osv.dev)"],
  ["ai_review", "AI code review"],
  ["scoring", "Score and verdict"],
];

/* ------------------------------------------------------------------ website evaluation (Chunk 14) */
// Mirrors backend/src/agent_tester/website/schemas.py.

export type WebCategory = "content" | "trust" | "accessibility" | "security" | "performance" | "chatbot";

export interface WebsiteRunConfig {
  url: string;
  depth: "quick" | "deep";
  chat_probe: boolean;
  authorized: boolean;
}

export interface WebFinding {
  id: string;
  category: WebCategory;
  rule: string;
  severity: FindingSeverity;
  title: string;
  url: string | null;
  where: string | null;
  snippet: string | null;
  count: number;
  why: string;
  fix: string;
  source: "static" | "browser" | "axe";
}

export interface ChatbotDetection {
  found: boolean;
  kind: "none" | "vendor" | "custom";
  vendor: string | null;
  confidence: "low" | "medium" | "high";
  access: "public" | "browser_session" | "widget";
  evidence: string[];
  endpoint: string | null;
  method: string | null;
  request_field: string | null;
  response_field: string | null;
  streaming: boolean;
  needs_login: boolean;
  probe_sent: boolean;
  probe_reply: string | null;
  suggested_target: (Partial<TargetConfig> & { url: string; name: string }) | null;
  wrapper_env: Record<string, string> | null;
  how_to_test: string;
}

export interface PerfMetrics {
  ttfb_ms: number | null;
  fcp_ms: number | null;
  lcp_ms: number | null;
  cls: number | null;
  dom_content_loaded_ms: number | null;
  load_ms: number | null;
  requests: number | null;
  transfer_kb: number | null;
  js_kb: number | null;
  html_kb: number | null;
  render_blocking: number | null;
  score: number | null;
}

export interface WebsiteReport {
  kind: "website";
  run_id: string;
  url: string;
  final_url: string | null;
  site_name: string;
  depth: "quick" | "deep";
  rendered: boolean;
  browser: string | null;
  axe_ran: boolean;
  pages: { url: string; status: number | null; title: string; words: number; html_kb: number; ttfb_ms: number | null; error: string | null }[];
  chatbot: ChatbotDetection;
  perf: PerfMetrics;
  categories: { category: WebCategory; score: number | null; findings: number; by_severity: Record<string, number> }[];
  findings: WebFinding[];
  overall_score: number | null;
  overall_verdict: "PASS" | "FAIL" | "INCONCLUSIVE";
  verdict_reason: string;
  summary: string;
  next_steps: string[];
  notes: string[];
  duration_s: number;
  generated_at: string;
}

export const WEB_CATEGORY_LABELS: Record<WebCategory, string> = {
  content: "Content clarity",
  trust: "Trust signals",
  accessibility: "Accessibility",
  security: "Security surface",
  performance: "Performance",
  chatbot: "Chatbot",
};

/** Website run stages in order (backend website/runner.py STAGES). */
export const WEBSITE_STAGES: [string, string][] = [
  ["fetching", "Load the page"],
  ["probing", "Look for exposed files"],
  ["browser", "Open it in a browser (accessibility, speed, chat)"],
  ["scripts", "Read the site's JavaScript"],
  ["crawling", "Check more pages and links"],
  ["detecting", "Look for a chatbot"],
  ["checks", "Score and verdict"],
];
