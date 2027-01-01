"""Backend process. Started by the desktop app, or by scripts/dev.py during development."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
import threading


def main() -> None:
    parser = argparse.ArgumentParser(prog="intentos-backend")
    parser.add_argument("--port", type=int, default=0, help="0 picks a free port")
    parser.add_argument("--exit-with-parent", action="store_true", help="stop when standard input closes")
    parser.add_argument("--dev-origin", action="append", default=[])
    args = parser.parse_args()
    token = os.environ.pop("INTENTOS_TOKEN", "") or secrets.token_urlsafe(32)

    import uvicorn

    from backend.api.app import create_app
    from backend.config import Config
    from backend.services import Services

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", args.port))  # loopback only, by design there is no option to change this
    sock.listen(64)  # connections made before the server is up wait instead of failing

    app = create_app(Services(Config()), token, set(args.dev_origin))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=3))

    if args.exit_with_parent:
        def watch() -> None:
            sys.stdin.buffer.read()
            server.should_exit = True

        threading.Thread(target=watch, daemon=True).start()

    # The desktop app reads this line to learn the port. The token is never printed.
    print(json.dumps({"ready": True, "port": sock.getsockname()[1]}), flush=True)
    server.run(sockets=[sock])
    sys.stdout.flush()
    os._exit(0)  # a tool thread that ignored its stop signal must not keep the process alive


if __name__ == "__main__":
    main()
