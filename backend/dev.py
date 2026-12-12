"""Dependency-free backend autoreload and frontend live reload dev server."""

import os, signal, subprocess, sys, threading, time
from pathlib import Path
from .db import init
from .startup_sync import run_initial_sync

ROOT = Path(__file__).resolve().parent.parent
WATCH = ROOT / "backend"


def stamp():
    return tuple(
        (str(p), p.stat().st_mtime_ns)
        for p in sorted(WATCH.rglob("*.py"))
        if p.name != "dev.py" and "__pycache__" not in p.parts
    )


if __name__ == "__main__":
    init()
    threading.Thread(
        target=run_initial_sync, name="initial-source-sync", daemon=True
    ).start()
    child = None
    previous = None
    retry_at = 0

    def stop(*_):
        raise SystemExit

    signal.signal(signal.SIGTERM, stop)
    try:
        while True:
            current = stamp()
            changed = current != previous
            crashed = child is None or child.poll() is not None
            if changed or (crashed and time.time() >= retry_at):
                if child and child.poll() is None:
                    child.terminate()
                    child.wait()
                environment = os.environ.copy()
                environment["RAIL_INITIAL_SYNC"] = "0"
                child = subprocess.Popen(
                    [sys.executable, "-m", "backend.server"], cwd=ROOT, env=environment
                )
                previous = current
                retry_at = time.time() + 3
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        if child and child.poll() is None:
            child.terminate()
            child.wait()
