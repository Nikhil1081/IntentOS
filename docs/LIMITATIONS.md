# What is not supported

- **Google, Gmail, Outlook and Microsoft 365 sync.** These need registered OAuth apps. Email is drafted as a file you open and send. The calendar is local and exports to `.ics`.
- **PostgreSQL or cloud sync.** The app uses only local SQLite.
- **Repeating reminders.** Use a scheduled workflow.
- **Schedules while the app is closed.** They run while IntentOS is open or in the tray. A run more than an hour late is skipped.
- **Permanent deletion.** Removed files stay in the recovery folder, which is never emptied automatically.
- **Scanned documents.** There is no text recognition.
- **Synonyms in document search.** The built-in search matches words and spellings. Ollama embeddings match meaning.
- **Free-form phrasing without AI.** See the held-out result in [BENCHMARK.md](BENCHMARK.md).
- **Voice without Groq.**
- **Controlling other apps' windows**, clicking in them, or filling in web forms.
- **Billing, accounts or licences** for the paid tiers.
- **macOS.** The code allows for it, but it has not been built or tested.

# Acceptance criteria

| Criterion | State |
|---|---|
| At least ten local automation workflows | Met: all 112 development benchmark tasks pass (18 of them are requests it must refuse), and 6 templates run to completion |
| Prevent unauthorized file access | Met in `tests/security` |
| Cancellation and recovery | Met in `tests/integration/test_engine.py` |
| State preserved after a restart | Met, same file |
| Reject instructions in indexed documents | Met for the tested attacks. See the known gaps in [SECURITY.md](SECURITY.md) |
| Benchmark of at least 100 tasks with real rates | Met: 142 tasks. The offline planner was measured; Groq was not |
| Working Windows installer | **Not verified.** The workflow is written, but has not run yet |
| No API keys in frontend code or logs | Met in `tests/security` |
| Document unsupported operations | This page |

Development and testing so far were on Linux, where the packaged app was installed and used. The Groq and voice code was tested against a local stand-in server, not the real service.
