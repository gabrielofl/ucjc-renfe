"""Run every service locally as its own process, for development (make dev).

    python scripts/dev.py            # Postgres + Ollama in docker compose, the 4 services here
    python scripts/dev.py --no-docker  # use an already running Postgres and Ollama (.env)
    python scripts/dev.py --reload     # restart a service when its code changes

Gateway and UI at http://127.0.0.1:8000. Logs are prefixed with the service name.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = [("collector", 8001), ("rag", 8002), ("agent", 8003), ("gateway", 8000)]
COLORS = {"collector": 33, "rag": 35, "agent": 36, "gateway": 32}


def pipe(name: str, stream) -> None:
    for line in iter(stream.readline, ""):
        print(f"\033[{COLORS[name]}m{name:>9}\033[0m | {line}", end="", flush=True)


def main() -> None:
    if "--no-docker" not in sys.argv:
        subprocess.run(["docker", "compose", "up", "-d", "--wait", "postgres", "ollama"], cwd=ROOT, check=True)
    # Same job as in docker compose: download the models first (instant once they are in Ollama).
    subprocess.run([sys.executable, "-m", "services.models.pull"], cwd=ROOT, check=True)
    reload = ["--reload"] if "--reload" in sys.argv else []
    procs = []
    for name, port in SERVICES:
        p = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", f"services.{name}.main:app", "--port", str(port), *reload],
            cwd=ROOT, env=os.environ.copy(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        threading.Thread(target=pipe, args=(name, p.stdout), daemon=True).start()
        procs.append(p)
    print("\nUI: http://127.0.0.1:8000   (Ctrl+C para parar)\n", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait()


if __name__ == "__main__":
    main()
