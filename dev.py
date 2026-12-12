"""Launch independent, auto-reloading backend and frontend dev servers."""

import os, signal, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv" / "bin" / "python"
if VENV.exists() and Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
    os.execv(str(VENV), [str(VENV), *sys.argv])

environment = os.environ.copy()
database_port = environment.get("POSTGRES_HOST_PORT", "5433")
environment.setdefault(
    "DATABASE_URL",
    f"postgresql://rail:change-me@127.0.0.1:{database_port}/rail",
)
children = []


def stop(*_):
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, stop)
try:
    subprocess.run(
        ["docker", "compose", "up", "-d", "--wait", "postgres"], cwd=ROOT, check=True
    )
    children.append(
        subprocess.Popen([sys.executable, "-m", "backend.dev"], env=environment)
    )
    children.append(
        subprocess.Popen([sys.executable, "-m", "frontend.dev_server"], env=environment)
    )
    print("Frontend: http://127.0.0.1:5173 | Backend API: http://127.0.0.1:8001")
    while all(p.poll() is None for p in children):
        time.sleep(1)
except KeyboardInterrupt:
    pass
finally:
    for process in children:
        if process.poll() is None:
            process.terminate()
    for process in children:
        process.wait()
