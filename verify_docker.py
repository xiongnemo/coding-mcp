"""Optional real Docker verification with an isolated, synthetic folder."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from remote import DockerRunner

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--image", default="python:3.12-slim")
args = parser.parse_args()
with TemporaryDirectory(prefix="coding-mcp-docker-check-") as d:
    path = Path(d).resolve()
    (path / "probe.txt").write_text("workspace-ok", encoding="utf-8")
    runner = DockerRunner(path, args.image)
    command = (
        "test \"$(cat probe.txt)\" = workspace-ok && "
        "test ! -w /workspace && test -w /tmp && test ! -e /var/run/docker.sock && "
        "test \"$(ls /sys/class/net)\" = lo && printf 'ISOLATED_WORKSPACE_OK\\n'"
    )
    argv, cleanup = runner.prepare(command, "local-check", 10, "")
    try:
        subprocess.run(argv, env=runner.env, cwd=path, check=True, timeout=25)
    finally:
        cleanup()
