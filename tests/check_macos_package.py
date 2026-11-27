"""Verify that a relocated release app can run its worker with its own Python."""

import json
from pathlib import Path
import platform
import plistlib
import subprocess
import sys
from tempfile import TemporaryDirectory


def check_package(app):
    contents = app / "Contents"
    resources = contents / "Resources"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    python_path = Path(info["PythonExecutable"])
    if python_path.is_absolute():
        raise AssertionError("Release points at a build-machine Python interpreter")
    interpreter = resources / python_path
    architecture = subprocess.check_output(
        [str(interpreter), "-I", "-B", "-c", "import platform; print(platform.machine())"],
        env={}, text=True, timeout=30,
    ).strip()
    if architecture != platform.machine():
        raise AssertionError(f"Bundled Python architecture is {architecture}")

    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "掃描測試"
        root.mkdir()
        (root / "原檔.txt").write_bytes(b"smoke test")
        (root / "副本.txt").write_bytes(b"smoke test")
        request = {"action": "scan", "root": str(root), "recursive": True, "extensions": "txt"}
        process = subprocess.run(
            [str(interpreter), "-I", "-B", str(resources / "scanner.py")],
            input=json.dumps(request), capture_output=True, env={}, text=True, check=True, timeout=30,
        )
        messages = [json.loads(line) for line in process.stdout.splitlines()]
        if messages[-1].get("type") != "result" or len(messages[-1]["groups"]) != 1:
            raise AssertionError(f"Unexpected bundled worker response: {messages}")
        if not messages[-1]["volume"]["uuid"]:
            raise AssertionError("The bundled worker could not use the native volume library")

    print(f"Relocated {app.name} can scan with its bundled {architecture} Python.")


if __name__ == "__main__":
    check_package(Path(sys.argv[1]))
