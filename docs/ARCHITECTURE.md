# Architecture

```mermaid
flowchart LR
  UI["Interface<br/>React"] <-->|"HTTP + events<br/>127.0.0.1, token"| API["API<br/>FastAPI"]
  Shell["Desktop shell<br/>Tauri, Rust"] -->|starts, gives token| API
  Shell --- UI
  API --> Plan["Planning<br/>LangGraph"]
  Plan -.->|"optional"| LLM["Groq / Ollama"]
  Plan --> Policy["Policy engine"]
  Policy --> Engine["Execution engine"]
  Engine --> Tools["30 typed tools"]
  Tools --> Verify["Verification"]
  Engine <--> DB[("SQLite")]
```

## Life of a task

`CREATED → PLANNING → AWAITING_APPROVAL → EXECUTING → VERIFYING → COMPLETED`, plus `FAILED`, `CANCELLED`, `PAUSED` and `RECOVERED`. The allowed moves are a table in `backend/execution/state.py`. Each change is one database transaction, together with its audit record.

1. **Planning** (`backend/agents`). Offline rules try first. They must understand the whole instruction or they give up, so a plan is never partial. If they give up and a provider is set, the model proposes a plan as JSON. Invalid plans go back to it with the reason, three times at most.
2. **Policy and preview.** Every step gets a deterministic decision and a concrete preview. Searches run ahead of time so that “move the results” can list real files. Plan and previews are hashed together.
3. **Approval** is for that hash. If anything changes, the old approval is refused. Steps that remove files, draft messages or read the clipboard need their own tick. If a step's targets can only be known later, the task stops there and asks again.
4. **Execution.** Permissions are checked again just before each step and each file. File tools carry out exactly the approved list.
5. **Verification** looks at the disk or the database, not at what the tool reported.
6. **Recovery.** Temporary failures of repeatable steps are retried up to three times. After a crash, repeatable steps continue using the file journal, and others pause and ask.

## Where things are

| Spec component | Code |
|---|---|
| Intent Agent | `agents/rules.py`, `agents/planning.py` (`intent`) |
| Planner Agent | `agents/planning.py` (`model`, `check`) |
| Policy Engine | `policies/engine.py`, `policies/paths.py` |
| Executor Agent | `execution/engine.py` |
| Verification Agent | `agents/verifier.py` and each tool's `verify` |
| Recovery Agent | `agents/recovery.py`, `Engine.recover` |
| Memory Agent | `agents/planning.py` (`recall`), `memory/` |

Only planning uses LangGraph. Execution is plain code over SQLite, because that is easier to recover and to test, and no model takes part in it.

## Adding a tool

Add a `Tool` in `backend/tools` with input and output models, a risk level, the permissions it needs, `run` and `verify`. Use `Journal` for file changes so Undo and crash recovery work. List the inputs that may hold document text in `untrusted_ok`; all others refuse it. Planning, the workflow editor and the API pick the tool up by themselves.
