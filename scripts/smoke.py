"""Start the packaged engine and run real tasks through its API: python scripts/smoke.py dist/intentos-backend"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx


def main() -> int:
    exe = Path(sys.argv[1]) / ("intentos-backend.exe" if sys.platform == "win32" else "intentos-backend")
    # Not the system temp folder: on Windows that is in AppData, which the engine refuses to touch.
    with tempfile.TemporaryDirectory(dir=Path.cwd(), prefix=".smoke-", ignore_cleanup_errors=True) as tmp:
        home = Path(os.path.realpath(tmp)) / "home"
        (home / "Downloads").mkdir(parents=True)
        (home / "Downloads" / "a.pdf").write_text("x")
        token = "s" * 40
        env = {**os.environ, "INTENTOS_TOKEN": token, "INTENTOS_DATA_DIR": str(Path(tmp) / "data"), "HOME": str(home), "USERPROFILE": str(home),
               "PYTHON_KEYRING_BACKEND": "keyring.backends.fail.Keyring"}
        p = subprocess.Popen([str(exe.resolve()), "--exit-with-parent"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        port = json.loads(p.stdout.readline())["port"]
        api = httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1", headers={"authorization": f"Bearer {token}"}, timeout=60)
        api.post("/permissions", json={"resource_type": "folder", "resource": str(home / "Downloads"), "capability": "write"}).raise_for_status()
        for prompt in ("organize Downloads by type", "create a note saying hello", "remind me to test tomorrow at 9am"):
            t = api.post("/tasks", json={"prompt": prompt}).json()
            for _ in range(300):
                t = api.get(f"/tasks/{t['id']}").json()
                if t["status"] == "AWAITING_APPROVAL":
                    api.post(f"/tasks/{t['id']}/approve", json={"hash": t["approval"]["hash"], "confirmed_steps": t["approval"]["confirm"]})
                elif t["status"] in ("COMPLETED", "FAILED", "CANCELLED"):
                    break
                time.sleep(0.1)
            print(f"{'' if t['status'] == 'COMPLETED' else '::error::'}{prompt}: {t['status']} {t['error'] or t['approval'] or ''}")
            if t["status"] != "COMPLETED":
                return 1
        if not (home / "Downloads" / "Documents" / "a.pdf").exists():
            return 1
        p.stdin.close()
        return p.wait(30)


if __name__ == "__main__":
    raise SystemExit(main())
