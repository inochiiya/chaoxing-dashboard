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


def verify_autostart(root):
    startup = root / "fake Startup"
    startup.mkdir()
    script = root / "scripts/manage-autostart.ps1"
    unrelated = startup / "unrelated.lnk"
    unrelated.write_bytes(b"unrelated file")

    def action(name, code, message):
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(script), "-Action", name, "-StartupDirectory", str(startup)],
            capture_output=True, text=True, errors="replace", timeout=20,
        )
        assert result.returncode == code and message in result.stdout + result.stderr, result
        assert unrelated.read_bytes() == b"unrelated file"

    action("status", 0, "Autostart is paused")
    action("enable", 0, "Autostart is enabled")
    owned, = (path for path in startup.glob("*.lnk") if path != unrelated)
    original = owned.read_bytes()
    action("enable", 0, "Autostart is enabled")
    assert owned.read_bytes() == original

    owned.write_bytes(b"same name, different contents")
    action("pause", 1, "does not belong to this installation")
    action("enable", 1, "does not belong to this installation")
    assert owned.read_bytes() == b"same name, different contents"

    # A valid shortcut describing a different installation must also survive.
    other = root / "another installation"
    (other / "scripts").mkdir(parents=True)
    shutil.copy2(script, other / "scripts" / script.name)
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", str(other / "scripts" / script.name), "-Action", "enable",
         "-StartupDirectory", str(startup)],
        check=True, timeout=20,
    )
    other_shortcut, = (path for path in startup.glob("*.lnk") if path not in {owned, unrelated})
    other_contents = other_shortcut.read_bytes()
    owned.write_bytes(other_contents)
    action("pause", 1, "does not belong to this installation")
    assert owned.read_bytes() == other_contents

    owned.write_bytes(original)
    action("pause", 0, "Autostart is paused")
    action("pause", 0, "Autostart is paused")
    assert not owned.exists() and other_shortcut.read_bytes() == other_contents
    print("Autostart shortcut ownership and repeated operations verified.", flush=True)


def main():
    with tempfile.TemporaryDirectory(prefix="dashboard smoke ") as directory:
        root = Path(directory)
        for name in ("app.py", "start.bat", "VERSION", "requirements.txt"):
            shutil.copy2(PROJECT_ROOT / name, root)
        for name in ("backend", "scripts", "static"):
            shutil.copytree(PROJECT_ROOT / name, root / name, ignore=shutil.ignore_patterns("__pycache__"))

        verify_autostart(root)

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
            run_launcher(root, "--autostart-run", 0, "Dashboard running in background")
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
