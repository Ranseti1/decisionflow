"""Start only the three local DecisionFlow processes owned by this invocation."""
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    node = shutil.which("node")
    vite = ROOT / "frontend/node_modules/vite/bin/vite.js"
    if not node or not vite.is_file():
        sys.exit("Install Node.js and run npm ci in frontend first.")
    for path in ("data/processed/olist_intelligence.duckdb",
                 "models/artifacts/callback_risk_model_v12.joblib", "hillstrom/data/hillstrom.duckdb"):
        if not (ROOT / path).is_file():
            sys.exit(f"Missing {path}. Complete both bootstrap steps first.")
    for port in (8000, 8100, 5174):
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                sys.exit(f"Port {port} is in use. No services started.")
    children = []
    try:
        for cwd, app, port in [(ROOT, "backend.app.main:app", 8000),
                               (ROOT / "hillstrom", "api.main:app", 8100)]:
            children.append(subprocess.Popen([sys.executable, "-m", "uvicorn", app,
                                              "--host", "127.0.0.1", "--port", str(port)], cwd=cwd))
        children.append(subprocess.Popen([node, str(vite), "--host", "127.0.0.1", "--port", "5174"],
                                         cwd=ROOT / "frontend"))
        while all(proc.poll() is None for proc in children):
            time.sleep(0.5)
        sys.exit("A service exited. Check its output above.")
    except KeyboardInterrupt:
        pass
    finally:
        for proc in reversed(children):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    main()
