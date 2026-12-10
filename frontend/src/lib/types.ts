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
  target_name: string;
  target_url: string;
  generator_provider: ProviderId;
  judge_provider: ProviderId;
  status: RunStatus;
  stage: string | null;
  progress: RunProgress;
  overall_verdict: "PASS" | "FAIL" | null;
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
