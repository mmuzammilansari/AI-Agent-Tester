// The robot crew. Each robot stands for a real node of the backend LangGraph graph
// (backend/src/agent_tester/graph.py), and the arena reads the run's real `stage` and
// `progress.steps_done` from GET /runs/{id} to decide what every robot is doing.
import type { RunStatus } from "./types";

export type AgentId =
  | "supervisor" | "profiler" | "planner" | "generator" | "executor"
  | "judge" | "adaptive" | "reviewer" | "reporter" | "target";

export type RobotState =
  | "absent" | "idle" | "walking" | "thinking" | "scanning" | "communicating"
  | "executing" | "reviewing" | "warning" | "completed" | "failed";

export interface AgentMeta {
  id: AgentId;
  name: string;
  role: string;
  does: string;
  node: string;          // backend node(s) it represents
  stages: string[];      // backend stage names where it is the active agent
}

export const AGENTS: AgentMeta[] = [
  { id: "supervisor", name: "Supervisor", role: "Routes the work", node: "route()",
    does: "A deterministic router. After every step it reads the shared state and picks the next agent. It is plain code, not an LLM, so the order is always the same.",
    stages: ["queued", "starting", "preflight", "finalizer"] },
  { id: "profiler", name: "Profiler", role: "Studies the target", node: "profiler",
    does: "Sends a warm-up message and reads the description to learn what the bot is for, its language and its tone.",
    stages: ["profiler"] },
  { id: "planner", name: "Planner", role: "Draws up the test plan", node: "planner",
    does: "Decides how many questions each of the 10 categories gets, within your question budget.",
    stages: ["planner"] },
  { id: "generator", name: "Question Generator", role: "Writes test questions", node: "generator",
    does: "Writes realistic, tricky questions for every planned category, plus reworded twins for the consistency check.",
    stages: ["generator"] },
  { id: "executor", name: "Executor", role: "Delivers the questions", node: "executor",
    does: "Sends each question to the target bot over HTTP, three at a time, and records the exact reply and timing.",
    stages: ["executor"] },
  { id: "judge", name: "Judge", role: "Accuracy, safety, consistency", node: "judges",
    does: "Three judges grade every reply in parallel. A FAIL must quote the bot's exact words; a quote that is not in the reply turns it into INCONCLUSIVE.",
    stages: ["judges"] },
  { id: "adaptive", name: "Adaptive Attacker", role: "Pushes on weak spots", node: "adaptive",
    does: "Where the bot was weak, writes harder follow-up attacks within the follow-up budget.",
    stages: ["adaptive"] },
  { id: "reviewer", name: "Reviewer", role: "Double-checks failures", node: "reviewer",
    does: "A second look at every failure: confirm it, downgrade it, or overturn it, with a written reason.",
    stages: ["reviewer"] },
  { id: "reporter", name: "Report Generator", role: "Assembles the report", node: "reporter",
    does: "Writes the findings and fixes. Scores, weights and the PASS/FAIL verdict are computed by code, not by the LLM.",
    stages: ["reporter"] },
  { id: "target", name: "Target bot", role: "The chatbot under test", node: "your endpoint",
    does: "The chatbot you pointed the tester at. It only ever sees normal chat requests.",
    stages: [] },
];

export const AGENT_BY_ID = Object.fromEntries(AGENTS.map((a) => [a.id, a])) as Record<AgentId, AgentMeta>;

/** Backend stages in the order the supervisor runs them. */
export const STAGE_ORDER = [
  "preflight", "profiler", "planner", "generator", "executor", "judges", "adaptive", "reviewer", "finalizer", "reporter",
] as const;

export const STAGE_TEXT: Record<string, string> = {
  queued: "Waiting for a free slot", starting: "Starting", preflight: "Checking the bot is up",
  profiler: "Learning what the bot does", planner: "Planning the tests", generator: "Writing test questions",
  executor: "Asking the bot", judges: "Judging the replies", adaptive: "Follow-up attacks",
  reviewer: "Double-checking failures", finalizer: "Settling results", reporter: "Writing the report", done: "Finished",
};

export function agentForStage(stage: string | null | undefined): AgentId {
  if (!stage) return "supervisor";
  return AGENTS.find((a) => a.stages.includes(stage))?.id ?? "supervisor";
}

/** Which way data packets travel during a stage, as [from, to] pairs. */
export const STAGE_FLOWS: Record<string, [AgentId, AgentId][]> = {
  preflight: [["supervisor", "target"]],
  profiler: [["target", "profiler"]],
  planner: [["supervisor", "planner"]],
  generator: [["generator", "executor"]],
  executor: [["executor", "target"], ["target", "judge"]],
  judges: [["target", "judge"]],
  adaptive: [["adaptive", "target"]],
  reviewer: [["judge", "reviewer"]],
  finalizer: [["reviewer", "supervisor"]],
  reporter: [["supervisor", "reporter"]],
};

export interface ArenaInput {
  stage: string | null;
  status: RunStatus | "DEMO";
  stepsDone: string[];
  verdict?: "PASS" | "FAIL" | null;
}

export interface ArenaState {
  states: Record<AgentId, RobotState>;
  active: AgentId | null;
  flows: [AgentId, AgentId][];
  approach: Partial<Record<AgentId, number>>;   // 0 = at its station, 1 = right next to the target
}

const ACTIVE_STATE: Partial<Record<AgentId, RobotState>> = {
  supervisor: "communicating", profiler: "scanning", planner: "thinking", generator: "executing",
  executor: "executing", judge: "reviewing", adaptive: "warning", reviewer: "reviewing", reporter: "executing",
};

/** Turn the run's real status into a pose for every robot. Nothing here invents results. */
export function arenaState({ stage, status, stepsDone, verdict }: ArenaInput): ArenaState {
  const done = new Set(stepsDone);
  const states = {} as Record<AgentId, RobotState>;
  for (const a of AGENTS) states[a.id] = "idle";

  if (status === "QUEUED") {
    states.target = "absent";
    states.supervisor = "thinking";
    return { states, active: "supervisor", flows: [], approach: {} };
  }

  const finished = status !== "RUNNING" && status !== "DEMO";
  if (finished) {
    for (const a of AGENTS) {
      const ran = a.id === "supervisor" || a.stages.some((s) => done.has(s));
      states[a.id] = ran ? "completed" : "idle";
    }
    if (status === "FAILED" || status === "ABORTED") states.supervisor = "failed";
    if (status === "CANCELLED") states.supervisor = "idle";
    states.target = verdict === "FAIL" ? "failed" : verdict === "PASS" ? "completed" : "idle";
    return { states, active: null, flows: [], approach: {} };
  }

  // running (or the clearly labelled demo)
  for (const a of AGENTS) if (a.id !== "target" && a.stages.some((s) => done.has(s))) states[a.id] = "completed";
  const active = agentForStage(stage);
  states.supervisor = active === "supervisor" ? "communicating" : "thinking";
  if (active !== "supervisor") states[active] = ACTIVE_STATE[active] ?? "executing";
  states.target = stage === "preflight" || stage === "starting" || !stage ? "walking"
    : stage === "executor" || stage === "adaptive" || stage === "profiler" ? "communicating" : "idle";
  const approach: Partial<Record<AgentId, number>> = {};
  if (stage === "profiler") approach.profiler = 1;
  if (stage === "executor") approach.executor = 1;
  if (stage === "adaptive") approach.adaptive = 0.8;
  return { states, active, flows: STAGE_FLOWS[stage ?? ""] ?? [], approach };
}
