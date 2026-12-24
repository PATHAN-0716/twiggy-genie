"""Run a temporary isolated HTTP server on an OS-selected port."""

import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


@contextmanager
def isolated():
    with tempfile.TemporaryDirectory() as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        env = dict(
            os.environ,
            TWIGGY_DB=str(Path(tmp) / "checks.sqlite3"),
            ORDER_STEP_SECONDS="8",
            PYTHONUTF8="1",
            GENIE_MODEL_URL="",
        )
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "twiggy.main:app",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
            env=env,
        )
        try:
            with httpx.Client(trust_env=False) as client:
                for _ in range(150):
                    if proc.poll() is not None:
                        raise RuntimeError("Test server stopped")
                    try:
                        if client.get(base + "/health", timeout=1).is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.2)
                else:
                    raise TimeoutError("Test server did not start")
            yield base
        finally:
            proc.terminate()
            proc.wait(timeout=10)
