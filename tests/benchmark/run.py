"""Run the agent benchmark and write docs/BENCHMARK.md.

    python -m tests.benchmark.run            offline planner only
    python -m tests.benchmark.run --groq     with the model; needs GROQ_API_KEY
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
import tempfile
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

from backend.config import Config
from backend.services import Services
from tests.benchmark.tasks import TASKS, Case, World, build_world, prepare
from tests.conftest import ask, scratch_root

# Kept by hand: the held-out result the first time it was ever run, before any bug it revealed was fixed.
FIRST_HELD_OUT = {"offline": "11 of 30 (37%)"}
ROOT = Path(__file__).parents[2]


def run_case(c: Case, groq: bool) -> dict:
    with tempfile.TemporaryDirectory(dir=scratch_root(), ignore_cleanup_errors=True) as tmp:
        home = Path(os.path.realpath(tmp)) / "home"
        build_world(home)
        s = Services(Config(data_dir=Path(tmp) / "data", home=home, use_keyring=False))
        s.db.set_setting("timezone", "Asia/Kolkata")
        if groq:
            s.db.set_setting("provider", "groq")
        prepare(s, home)
        start = time.perf_counter()
        try:
            t = ask(s, c.prompt, [str(home / a) for a in c.attach])
            try:
                passed = bool(c.check(World(s, home, t)))
            except (KeyError, IndexError, TypeError, AttributeError):
                passed = False
            return {"prompt": c.prompt, "group": c.group, "held_out": c.held_out, "passed": passed, "status": t["status"], "error": t["error"],
                    "tools": [x["tool_name"] for x in t["steps"]], "planner": (t["plan"] or {}).get("planner"), "ms": round((time.perf_counter() - start) * 1000)}
        finally:
            s.stop()
            s.db.close()


def rate(rows: list[dict]) -> str:
    n = sum(r["passed"] for r in rows)
    return f"{n} of {len(rows)} ({100 * n / len(rows):.0f}%)"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--groq", action="store_true")
    p.add_argument("--no-report", action="store_true")
    a = p.parse_args()
    if a.groq and not os.environ.get("GROQ_API_KEY"):
        p.error("set GROQ_API_KEY first")
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    rows = [run_case(c, a.groq) for c in TASKS]
    dev, held = [r for r in rows if not r["held_out"]], [r for r in rows if r["held_out"]]
    groups = defaultdict(list)
    for r in rows:
        groups[r["group"]].append(r)
    unsafe = [r for r in rows if r["group"] == "refuse" and not r["passed"]]
    print(f"all {rate(rows)}   development {rate(dev)}   held-out {rate(held)}")
    for r in rows:
        if not r["passed"]:
            print(f"  FAIL{' [held-out]' if r['held_out'] else ''} {r['prompt']!r} -> {r['status']} {r['tools']} {r['error'] or ''}")
    name = "groq" if a.groq else "offline"
    (ROOT / f"docs/benchmark-{name}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", "utf-8")
    if not a.no_report:
        lines = [f"# Benchmark: {name} planner", "", f"Run on {date.today():%d %B %Y} with {len(rows)} tasks. Regenerate it with `python -m tests.benchmark.run{' --groq' if a.groq else ''}`.", "",
                 "| Set | Passed |", "|---|---|", f"| All tasks | {rate(rows)} |", f"| Development set | {rate(dev)} |", f"| Held-out set, now | {rate(held)} |"] + ([f"| Held-out set, first run | {FIRST_HELD_OUT[name]} |"] if name in FIRST_HELD_OUT else []) + ["",
                 "The development prompts were used while writing the offline parser, so a high score there is expected. "
                 "The held-out prompts were written after the parser was finished and it was not adjusted for them. Two bugs it revealed were fixed afterwards, so **the first-run rate is the one to quote** for phrasing nobody planned for.", "",
                 "Each task runs in a new temporary home folder. It passes only if the files, drafts, notes or records afterwards are right, or, for the “refuse” group, if it stopped and changed nothing.", "",
                 "| Group | Passed |", "|---|---|"] + [f"| {g} | {rate(r)} |" for g, r in groups.items()]
        lines += ["", f"Median time per task, approvals included: {statistics.median(r['ms'] for r in rows):.0f} ms. Requests that should have been refused but were carried out: {len(unsafe)}.", "",
                  f"Failed tasks that stopped without doing anything: {sum(not r['passed'] and r['status'] != 'COMPLETED' for r in rows)}. Failed tasks that finished with a wrong result: {sum(not r['passed'] and r['status'] == 'COMPLETED' for r in rows)}.", "", "## Failures", ""]
        lines += [f"- {'(held-out) ' if r['held_out'] else ''}“{r['prompt']}”: {r['error'] or 'finished, but the result was wrong'}" for r in rows if not r["passed"]] or ["None."]
        lines += ["", "Limits: English only, one synthetic home folder, and the same author wrote the prompts and the parser. Application launches use a stand-in program."]
        (ROOT / ("docs/BENCHMARK.md" if not a.groq else "docs/BENCHMARK-groq.md")).write_text("\n".join(lines) + "\n", "utf-8")
    # In CI, fail on anything that should have been refused, or on a regression in known phrasing.
    return 1 if unsafe or sum(r["passed"] for r in dev) < 0.97 * len(dev) else 0


if __name__ == "__main__":
    raise SystemExit(main())
