"""Run the Windows launcher against an isolated copy without credentials."""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import urllib.request
import venv
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_launcher(root, option, expected_code, expected_message):
    env = {key: value for key, value in os.environ.items() if not key.startswith("CHAOXING_")}
    env["PROJECT_NO_PAUSE"] = "1"
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", "start.bat", option],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=45,
    )
    output = result.stdout + result.stderr
    print(output.strip(), flush=True)
    if result.returncode != expected_code or expected_message not in output:
        raise AssertionError(f"{option} returned {result.returncode}; expected {expected_code} and {expected_message!r}")


def main():
    with tempfile.TemporaryDirectory(prefix="dashboard smoke ") as directory:
        root = Path(directory)
        for name in ("app.py", "start.bat", "VERSION", "requirements.txt"):
            shutil.copy2(PROJECT_ROOT / name, root)
        for name in ("backend", "scripts", "static"):
            shutil.copytree(PROJECT_ROOT / name, root / name, ignore=shutil.ignore_patterns("__pycache__"))

        # Select the same Python as the test runner and reuse its installed dependencies.
        venv.EnvBuilder(with_pip=False, system_site_packages=True).create(root / ".venv")
        (root / "config").mkdir()

        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            port = occupied.getsockname()[1]
            (root / "config" / "settings.json").write_text(
                json.dumps({"port": port, "open_browser": False}), encoding="utf-8"
            )
            run_launcher(root, "--background", 1, f"Port {port} is occupied or unavailable")
            run_launcher(root, "--stop", 1, "no process was verified for this directory")

        run_launcher(root, "--status", 0, "Dashboard is stopped")
        try:
            run_launcher(root, "--background", 0, "Dashboard running in background")
            run_launcher(root, "--background", 0, "This dashboard is already running")
            run_launcher(root, "--status", 0, "This dashboard is already running")

            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(f"http://127.0.0.1:{port}/api/config", timeout=5) as response:
                config = json.load(response)
            if config["hasCookie"] or config["version"] != (root / "VERSION").read_text("ascii").strip():
                raise AssertionError(f"Unexpected configuration from the test instance: {config}")
        finally:
            run_launcher(root, "--stop", 0, "Dashboard stopped")
        run_launcher(root, "--status", 0, "Dashboard is stopped")


if __name__ == "__main__":
    main()
