"""Run the backend and the interface in a browser, without Rust: python scripts/dev.py

The session token is generated here and given to the Vite proxy, so browser code never sees it.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, default=ROOT / ".dev-data", help="data folder, kept apart from an installed IntentOS")
    p.add_argument("--port", type=int, default=8765)
    a = p.parse_args()
    env = {**os.environ, "INTENTOS_TOKEN": secrets.token_urlsafe(32), "INTENTOS_DATA_DIR": str(a.data.resolve()), "INTENTOS_DEV_BACKEND": f"http://127.0.0.1:{a.port}"}
    npm = shutil.which("npm")
    if not npm:
        print("Node.js 22 or newer is needed.")
        return 1
    children = [
        subprocess.Popen([sys.executable, "-m", "backend", "--port", str(a.port), "--dev-origin", "http://127.0.0.1:1420", "--dev-origin", "http://localhost:1420"], cwd=ROOT, env=env, start_new_session=True),
        subprocess.Popen([npm, "run", "dev", "-w", "@intentos/desktop"], cwd=ROOT, env=env, start_new_session=True),
    ]

    def stop(*_: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    print("IntentOS opens at http://127.0.0.1:1420  (Ctrl+C to stop)")
    try:
        while all(c.poll() is None for c in children):
            time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        for c in children:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(c.pid)], capture_output=True)
            else:
                os.killpg(c.pid, signal.SIGTERM)
                try:
                    c.wait(3)
                except subprocess.TimeoutExpired:
                    pass
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(c.pid, signal.SIGKILL)  # Vite can linger while a page is still connected
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
