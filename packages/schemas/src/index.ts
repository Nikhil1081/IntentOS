/** Types shared by the interface. They mirror the JSON returned by backend/api/app.py. */
export type TaskStatus =
  | "CREATED" | "PLANNING" | "AWAITING_APPROVAL" | "EXECUTING" | "VERIFYING"
  | "COMPLETED" | "FAILED" | "CANCELLED" | "PAUSED" | "RECOVERED";
export type StepStatus = "PENDING" | "AWAITING_APPROVAL" | "RUNNING" | "VERIFYING" | "SUCCEEDED" | "FAILED" | "SKIPPED" | "CANCELLED";

export interface Change { op: "move" | "copy" | "create" | "trash" | "open" | "run" | "draft" | "schedule"; source: string | null; target: string | null; detail: string }
export interface Preview { summary: string; changes: Change[] }
export interface MissingGrant { resource_type: string; resource: string; capability: string }
export interface Policy { effect: "allow" | "confirm" | "deny"; reason: string; missing: MissingGrant[] }
export interface Step {
  id: number; step_key: string; tool_name: string; title: string; status: StepStatus; input: Record<string, unknown> | null;
  preview: Preview | null; policy: Policy | null; output: Record<string, unknown> | null;
  verification: { ok: boolean; checks: { name: string; ok: boolean; detail: string }[] } | null;
  error: string | null; attempts: number; started_at: string | null; finished_at: string | null;
}
export interface TaskSummary { id: string; prompt: string; status: TaskStatus; source: string; summary: string | null; error: string | null; created_at: string; updated_at: string }
export interface Approval { hash: string; step: string | null; confirm: string[]; blocked: { step: string; reason: string; missing: MissingGrant[] }[] }
export interface Task extends TaskSummary {
  attachments: string[]; error_code: string | null; can_undo: boolean; approval: Approval | null; steps: Step[];
  plan: { goal: string; assumptions: string[]; planner: string } | null;
}

export interface GraphNode { id: string; kind: "trigger" | "action"; tool?: string | null; title: string; args: Record<string, unknown>; position: { x: number; y: number } }
export interface GraphEdge { source: string; target: string; branch: boolean | null }
export interface GraphVariable { name: string; label: string; default: unknown }
export interface Graph { nodes: GraphNode[]; edges: GraphEdge[]; variables: GraphVariable[] }
export interface WorkflowSummary { id: string; name: string; description: string; version: number; updated_at: string; steps: number; variables: GraphVariable[] }
export interface Workflow extends Omit<WorkflowSummary, "steps" | "variables"> {
  graph: Graph; versions: { version: number; created_at: string }[];
  runs: { id: string; version: number; task_id: string | null; trigger: string; status: TaskStatus; started_at: string }[];
}
export interface Template { id: string; name: string; category: string; description: string; graph: Graph }

export interface JsonSchema { type?: string; title?: string; description?: string; default?: unknown; enum?: string[]; items?: JsonSchema; anyOf?: JsonSchema[]; properties?: Record<string, JsonSchema>; required?: string[] }
export interface ToolInfo { name: string; title: string; description: string; risk: "read" | "write" | "destructive" | "external" | "execute"; input_schema: JsonSchema; output_schema: JsonSchema; timeout: number; requires_confirmation: string | null }

export interface Schedule { id: string; workflow_id: string; workflow_name: string; schedule: string; timezone: string; enabled: boolean; unattended: boolean; needs_reapproval: boolean; next_run_at: string; last_run_at: string | null; last_result: string | null }
export interface Reminder { id: string; text: string; due_at: string; status: "scheduled" | "fired" }
export interface CalendarEvent { id: string; title: string; starts_at: string; ends_at: string }
export interface Grant { id: number; resource_type: string; resource: string; capability: string; scope: "persistent" | "session"; granted_at: string }
export interface Permissions {
  grants: Grant[]; known_folders: Record<string, string>;
  applications: { id: string; name: string; path: string; args: string[] }[];
  commands: { id: string; name: string; argv: string[]; cwd: string; timeout: number }[];
  workspaces: { id: string; name: string; app_ids: string[] }[];
}
export interface DocumentRow { id: number; path: string; size: number; flagged: number; indexed_at: string; metadata: { name: string; extension: string; pages: number | null; words: number; modified: string } }
export interface SearchHit { path: string; name: string; page: number | null; text: string; score: number; flag_reason: string | null }
export interface AuditRow { seq: number; timestamp: string; actor: string; action: string; resource: string; result: string; details: Record<string, unknown>; hash: string }
export interface AuditCheck { valid: boolean; records: number; broken_at: number | null; reason: string | null }
export interface Integration { id: string; name: string; kind: string; description: string; state: "connected" | "available" | "unavailable" | "not_built"; detail: string; settings: string | null }
export interface Memory { id: number; content: string; source: string; retention: string; created_at: string; expires_at: string | null }
export interface Settings {
  read_only: boolean; halted: boolean; onboarded: boolean; auto_run_read_only_plans: boolean; provider: "none" | "groq" | "ollama" | "custom";
  groq_model: string; whisper_model: string; ollama_model: string; ollama_base_url: string; ollama_embed_model: string; custom_model: string; custom_base_url: string;
  embedder: "local" | "ollama"; send_documents_to_cloud: boolean; timezone: string; name: string; has_groq_key: boolean; has_custom_key: boolean; keys_persist: boolean;
}
export interface SystemInfo {
  version: string; platform: string; python: string; data_dir: string; database_bytes: number; recovery_bytes: number; disk_free_bytes: number; schema_version: number;
  integrity: string; credential_store: string; keys_persist: boolean; audit: AuditCheck; embedder: string; counts: Record<string, number>;
}
export interface BackendEvent { id: number; type: string; task_id?: string; step?: string; status?: string; text?: string; done?: number; total?: number; halted?: boolean; due_at?: string }
