"""Starts the API and n8n without Docker. Needs Python 3.11+ and Node 24+. Stop with Ctrl+C.

n8n's data is kept in .local, apart from any other n8n on this computer.
"""
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
WINDOWS = os.name == "nt"


def up(url):
    try:
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=2).status == 200
    except OSError:
        return False


def main():
    if not (ROOT / ".env").exists():
        shutil.copy(ROOT / ".env.example", ROOT / ".env")
    sys.path.insert(0, str(ROOT))
    from api import config  # noqa: F401  (reads .env into the environment)
    if not shutil.which("n8n"):
        sys.exit("n8n is not installed. Run: npm install -g n8n@2.50.20")
    for port in (8000, 5678):
        if up(f"http://127.0.0.1:{port}/{'health' if port == 8000 else 'healthz'}"):
            sys.exit(f"Something is already running on port {port}. Stop it first.")
    env = os.environ | {"N8N_USER_FOLDER": str(ROOT / ".local"), "N8N_LISTEN_ADDRESS": "127.0.0.1", "N8N_DIAGNOSTICS_ENABLED": "false"}
    (ROOT / ".local").mkdir(exist_ok=True)
    subprocess.run(["node", str(ROOT / "scripts" / "setup_n8n.mjs")], env=env, check=True)
    running = [subprocess.Popen([sys.executable, "-m", "uvicorn", "api.main:app", "--port", "8000"], cwd=ROOT, env=env),
               subprocess.Popen("n8n start" if WINDOWS else ["n8n", "start"], cwd=ROOT, env=env, shell=WINDOWS)]
    try:
        while not (up("http://127.0.0.1:8000/health") and up("http://127.0.0.1:5678/healthz/readiness")):
            if any(p.poll() is not None for p in running):
                sys.exit("One of the services stopped. Read the messages above.")
            time.sleep(1)
        print("\nReady.  Staff page: http://127.0.0.1:8000   n8n: http://127.0.0.1:5678\n", flush=True)
        while all(p.poll() is None for p in running):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in running:
            if p.poll() is None:
                if WINDOWS:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
                else:
                    p.terminate()
        [p.wait(timeout=20) for p in running]


if __name__ == "__main__":
    main()
