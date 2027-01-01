# Security model

## What it protects against

| Threat | Defence |
|---|---|
| The model proposes something harmful | It can only name listed tools. There is no shell tool. Permissions are decided by code. |
| A document or website contains instructions | Its text never reaches the planner. Values derived from it cannot be used as a path, address, recipient, app or command. Suspicious passages are left out of summaries. |
| Access outside chosen folders | Paths are resolved through links and `..` and compared with the grants, before approval and again at each file. Credential files are always blocked. |
| The plan changes after approval | Approval is tied to a hash of the plan and its previews. |
| Another website or program calls the local API | It listens on 127.0.0.1 only, with a random token per start, and checks the Host and Origin headers. |
| Leaked keys | Keys live in the system credential store. The interface is told only whether one exists. Logs and audit records are redacted, and child programs do not inherit keys. |
| Lost files | Nothing is overwritten. Removed files move to a recovery folder, and Undo restores them. |
| An edited history | Audit records are chained with HMAC signatures, and an anchor file detects records cut from the end. |

`tests/security` attempts each of these.

## Known gaps

- **Software running as you.** A program under your own account can read the same files and could forge the audit log. IntentOS does not defend against that.
- **Detection of hidden instructions is a list of patterns**, in English, and will miss some. The protection that matters is that document text cannot control a tool.
- **A short gap remains** between checking a path and using it. Another program would have to swap a folder for a link within that moment.
- **Website addresses are checked before the request**, so a hostile DNS server could change its answer in between.
- **Saved commands and applications run with your full rights.** Add only ones you trust.
- **Without a system credential store** (some Linux setups), keys last until the app closes and the audit key is an owner-only file.
- The installers are not code-signed, and nobody outside the project has reviewed this code.

With Groq, your instruction, saved preferences, folder paths and the names of approved apps and commands are sent to Groq. Document text is sent only if you turn that on.
