CREATE TABLE profiles (
    id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', preferences TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    prompt TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('CREATED','PLANNING','AWAITING_APPROVAL','EXECUTING','VERIFYING',
        'COMPLETED','FAILED','CANCELLED','PAUSED','RECOVERED')),
    source TEXT NOT NULL DEFAULT 'user',
    attachments TEXT NOT NULL DEFAULT '[]',
    plan_version INTEGER NOT NULL DEFAULT 0,
    approved_hash TEXT,
    error TEXT, error_code TEXT, summary TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX idx_tasks_created ON tasks(created_at DESC);
CREATE INDEX idx_tasks_status ON tasks(status);

CREATE TABLE plans (
    id INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    version INTEGER NOT NULL, plan_json TEXT NOT NULL, plan_hash TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (task_id, version)
);
CREATE TABLE task_steps (
    id INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    plan_version INTEGER NOT NULL, step_key TEXT NOT NULL, position INTEGER NOT NULL,
    tool_name TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
    input TEXT NOT NULL DEFAULT '{}', preview TEXT, policy TEXT, output TEXT, verification TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','AWAITING_APPROVAL','RUNNING','VERIFYING',
        'SUCCEEDED','FAILED','SKIPPED','CANCELLED')),
    error TEXT, attempts INTEGER NOT NULL DEFAULT 0, started_at TEXT, finished_at TEXT,
    UNIQUE (task_id, plan_version, step_key)
);
CREATE INDEX idx_steps_task ON task_steps(task_id, plan_version, position);

CREATE TABLE approvals (
    id INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    step_id TEXT, decision TEXT NOT NULL CHECK (decision IN ('approved','rejected','auto')),
    content_hash TEXT NOT NULL, actor TEXT NOT NULL, timestamp TEXT NOT NULL
);
CREATE INDEX idx_approvals_task ON approvals(task_id);

CREATE TABLE file_ops (
    id INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    step_id TEXT NOT NULL, op TEXT NOT NULL CHECK (op IN ('move','trash','create','mkdir')),
    src TEXT, dst TEXT NOT NULL, digest TEXT,
    status TEXT NOT NULL CHECK (status IN ('pending','done','undone','failed')), created_at TEXT NOT NULL
);
CREATE INDEX idx_file_ops_task ON file_ops(task_id, id);

CREATE TABLE workflows (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, description TEXT NOT NULL DEFAULT '',
    graph_json TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE workflow_versions (
    workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE, version INTEGER NOT NULL,
    graph_json TEXT NOT NULL, graph_hash TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (workflow_id, version)
);
CREATE TABLE workflow_runs (
    id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    version INTEGER NOT NULL, task_id TEXT REFERENCES tasks(id) ON DELETE SET NULL,
    trigger TEXT NOT NULL, params TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL,
    started_at TEXT NOT NULL, finished_at TEXT
);
CREATE INDEX idx_runs_workflow ON workflow_runs(workflow_id, started_at DESC);
CREATE INDEX idx_runs_task ON workflow_runs(task_id);
CREATE TABLE schedules (
    id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    schedule TEXT NOT NULL, timezone TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
    approved_hash TEXT, next_run_at TEXT, last_run_at TEXT, last_result TEXT, created_at TEXT NOT NULL
);
CREATE INDEX idx_schedules_next ON schedules(enabled, next_run_at);

CREATE TABLE permissions (
    id INTEGER PRIMARY KEY, resource_type TEXT NOT NULL, resource TEXT NOT NULL, capability TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'persistent' CHECK (scope IN ('persistent','session')), granted_at TEXT NOT NULL,
    UNIQUE (resource_type, resource, capability)
);
CREATE TABLE applications (id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL, args TEXT NOT NULL DEFAULT '[]');
CREATE TABLE dev_commands (id TEXT PRIMARY KEY, name TEXT NOT NULL, argv TEXT NOT NULL, cwd TEXT NOT NULL, timeout INTEGER NOT NULL DEFAULT 300);
CREATE TABLE workspaces (id TEXT PRIMARY KEY, name TEXT NOT NULL, app_ids TEXT NOT NULL DEFAULT '[]');

CREATE TABLE memory_entries (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'preference', content TEXT NOT NULL, source TEXT NOT NULL,
    retention TEXT NOT NULL DEFAULT 'until_deleted', created_at TEXT NOT NULL, expires_at TEXT
);
CREATE TABLE documents (
    id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, hash TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}',
    size INTEGER NOT NULL, mtime REAL NOT NULL, flagged INTEGER NOT NULL DEFAULT 0, indexed_at TEXT NOT NULL
);
CREATE INDEX idx_documents_hash ON documents(hash);
CREATE TABLE chunks (
    id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL, page INTEGER, text TEXT NOT NULL, embedding BLOB NOT NULL, embedder TEXT NOT NULL,
    flag_reason TEXT
);
CREATE INDEX idx_chunks_doc ON chunks(document_id, ordinal);
CREATE VIRTUAL TABLE chunks_fts USING fts5(text, content='chunks', content_rowid='id', tokenize='porter unicode61');
CREATE TRIGGER chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;

CREATE TABLE reminders (
    id TEXT PRIMARY KEY, text TEXT NOT NULL, due_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','fired','dismissed')), created_at TEXT NOT NULL
);
CREATE INDEX idx_reminders_due ON reminders(status, due_at);
CREATE TABLE calendar_events (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, starts_at TEXT NOT NULL, ends_at TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'local'
);
CREATE INDEX idx_calendar_start ON calendar_events(starts_at);

CREATE TABLE audit_logs (
    seq INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
    resource TEXT NOT NULL, result TEXT NOT NULL, details TEXT NOT NULL DEFAULT '{}',
    prev_hash TEXT NOT NULL, hash TEXT NOT NULL
);
CREATE INDEX idx_audit_action ON audit_logs(action);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_logs BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_logs BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
