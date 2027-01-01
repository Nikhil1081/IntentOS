# Benchmark: offline planner

Run on 01 January 2027 with 142 tasks. Regenerate it with `python -m tests.benchmark.run`.

| Set | Passed |
|---|---|
| All tasks | 125 of 142 (88%) |
| Development set | 112 of 112 (100%) |
| Held-out set, now | 13 of 30 (43%) |
| Held-out set, first run | 11 of 30 (37%) |

The development prompts were used while writing the offline parser, so a high score there is expected. The held-out prompts were written after the parser was finished and it was not adjusted for them. Two bugs it revealed were fixed afterwards, so **the first-run rate is the one to quote** for phrasing nobody planned for.

Each task runs in a new temporary home folder. It passes only if the files, drafts, notes or records afterwards are right, or, for the “refuse” group, if it stopped and changed nothing.

| Group | Passed |
|---|---|
| organize | 10 of 10 (100%) |
| find | 18 of 22 (82%) |
| duplicates | 5 of 7 (71%) |
| change | 20 of 23 (87%) |
| documents | 15 of 16 (94%) |
| email | 8 of 10 (80%) |
| launch | 10 of 12 (83%) |
| personal | 18 of 21 (86%) |
| refuse | 21 of 21 (100%) |

Median time per task, approvals included: 11 ms. Requests that should have been refused but were carried out: 0.

Failed tasks that stopped without doing anything: 15. Failed tasks that finished with a wrong result: 2.

## Failures

- (held-out) “I want to see all my PDFs in Documents”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “are there any videos in my Downloads folder?”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “show me what I changed in Documents today”: finished, but the result was wrong
- (held-out) “where did I save my resume”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “check Downloads for duplicates”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “how much storage is Downloads using”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “take the images out of Downloads and put them in Documents/Pics”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “make a copy of meeting.txt from Documents in Downloads”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “I no longer need the installers in Downloads, delete them”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “condense these files into a few bullet points”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “draft a mail to hod@example.com asking for leave on Monday”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “attach my cv to an email for recruiter@example.com”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “execute the test suite”: “the test suite” is not a saved command or workflow. IntentOS only runs commands you have defined in Permissions.
- (held-out) “set up a new project using my project setup workflow”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “ping me at 8pm to submit the form”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “book a 45 minute call with Priya tomorrow at 10am”: I could not understand all of that without an AI provider, so nothing was done. Try one action at a time, or connect Groq or Ollama in AI settings.
- (held-out) “show this week's activity report”: finished, but the result was wrong

Limits: English only, one synthetic home folder, and the same author wrote the prompts and the parser. Application launches use a stand-in program.
