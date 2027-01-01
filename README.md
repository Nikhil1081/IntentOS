# IntentOS

**Turn your intentions into actions.**

IntentOS is a desktop app that turns a plain instruction, such as “Organize my Downloads folder by file type”, into a plan you can read, approve, watch and undo. It is an execution engine with a permission system. A language model is optional: it can suggest a plan, but it never runs anything.

![A plan waiting for approval](docs/images/plan.png)

## Try it on Windows

You need [Python 3.12 or newer](https://www.python.org/downloads/) and [Node.js 22 or newer](https://nodejs.org/). In PowerShell, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
npm install
python scripts/dev.py
```

Then open http://127.0.0.1:1420. This runs the real engine on your real files, with the interface in a browser. It keeps its data in `.dev-data`.

## Get the Windows installer

Push this repository to GitHub, open **Actions → Installers → Run workflow**, and download `IntentOS-windows` when it finishes. The installer is not code-signed, so Windows SmartScreen will warn about it.

To build it on your own PC, also install [Rust and the Visual Studio C++ Build Tools](https://v2.tauri.app/start/prerequisites/), then:

```powershell
pyinstaller --noconfirm --distpath dist --workpath build scripts/intentos-backend.spec
cd apps/desktop
npx tauri build --bundles nsis --config src-tauri/tauri.release.json
```

The installer appears in `apps/desktop/src-tauri/target/release/bundle/nsis`. For the native app in development, run `npm run tauri dev` with the virtual environment active.

## Connect an AI

Without AI, IntentOS understands common wording only. For your own phrasing, open **AI settings**, choose Groq, and paste a key from [console.groq.com](https://console.groq.com/keys). It is stored in Windows Credential Manager. Ollama works too, and keeps everything on your PC.

## Things to say

- Organize my Downloads folder by file type
- Find all PDFs related to my final-year project
- Summarize the attached documents and save it as a note
- Prepare an email with my résumé attached
- Delete duplicates in Downloads
- Move files larger than 100 MB from Downloads to Documents/Large
- Generate a weekly productivity report
- Remind me to follow up on internship applications
- Run my project setup workflow

Ctrl+Shift+Space brings the installed app to the front from anywhere.

## Checks

| Command | What it covers |
|---|---|
| `pytest` | Engine, recovery, security and API |
| `npm test` | Interface logic |
| `npm run test:e2e` | The interface in a real browser, with the real engine |
| `python -m tests.benchmark.run` | 142 agent tasks; results in [docs/BENCHMARK.md](docs/BENCHMARK.md) |
| `cargo test` in `apps/desktop/src-tauri` | The desktop shell |

## Read next

- [Architecture](docs/ARCHITECTURE.md)
- [Security model and known gaps](docs/SECURITY.md)
- [What is not supported, and acceptance criteria](docs/LIMITATIONS.md)
