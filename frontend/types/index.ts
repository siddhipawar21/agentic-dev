export type Project = {
  id: string;
  name: string;
  description: string;
  requirements: string;
  technology_preferences: string;
  repository: string;
  evaluation_criteria: string;
  max_iterations: number;
  created_at: string;
};

export type WorkflowRun = {
  id: string;
  project_id: string;
  session_id: string;
  status: string;
  phase?: string;
  plan?: Record<string, unknown> | null;
  plan_approved?: boolean;
  demo_mode: boolean;
  demo_scenario?: string;
  iteration_count: number;
  max_iterations: number;
  error_message: string;
  final_output: Record<string, unknown> | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
};

export type AgentEvent = {
  id: number;
  run_id: string;
  session_id: string;
  project_id: string;
  agent: string;
  event: string;
  status: string;
  iteration: number;
  payload: Record<string, unknown> | null;
  timestamp: string;
};

export type StreamEvent = {
  event: string;
  agent?: string;
  status?: string;
  iteration?: number;
  run_id?: string;
  project_id?: string;
  payload?: Record<string, unknown>;
  timestamp?: string;
  demo_mode?: boolean;
};

export type Evaluation = {
  id: number;
  run_id: string;
  iteration: number;
  status: string;
  score: number | null;
  criteria: Array<Record<string, unknown>>;
  failures: string[];
  feedback: string[];
  demo_simulated: boolean;
  created_at: string;
};

export type Stats = {
  projects: number;
  active_runs: number;
  successful_evaluations: number;
  agent_executions: number;
  memory_entries: number;
};

export type Health = {
  status: string;
  demo_mode: boolean;
  llm_configured: boolean;
  llm_message: string;
  version: string;
  memory_storage_mode?: string;
  sqlite_connected?: boolean;
  chroma_connected?: boolean;
  google_oauth_configured?: boolean;
  auth_required?: boolean;
  isolation_mode?: string;
};

export type RuntimeStatus = {
  state: string;
  app_type?: string;
  port?: number | null;
  health?: string;
  preview_url?: string | null;
  logs?: string;
  error?: string;
  isolation?: string | null;
  last_updated?: string | null;
  demo_simulated?: boolean;
};
