"""Run an isolated fixture plus an optional temporary Cloudflare HTTPS tunnel.

This intentionally cannot expose a real workspace or a native shell.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.request import Request, urlopen

import httpx

from cloudflared_install import find_cloudflared, locate_or_install, verified

ROOT = Path(__file__).resolve().parent
CLOUDFLARED_VERSION = "2026.12.2"
# Official release asset SHA-256 manifest:
# https://github.com/cloudflare/cloudflared/releases/tag/2026.12.2
ASSETS = {
    "cloudflared-linux-amd64": "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2",
    "cloudflared-linux-arm64": "4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947",
    "cloudflared-darwin-amd64.tgz": "9baf2bba0c2d8e7cf4e78e7a452cd69a045d4c02d4b46e2267d2bb8e5230bbe7",
    "cloudflared-darwin-arm64.tgz": "fc141a98e7ea45a691b9c5b72fde614b1e5f17bf4ae3e499084a8da6d6595082",
    "cloudflared-windows-amd64.exe": "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264",
    "cloudflared-windows-386.exe": "017709a6d7e6bebb1e6691a0e856002a78ba1431531a31495ce85a04c69305b1",
}
DOMAIN = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com\b")


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def asset_name(system: str, machine: str) -> str:
    os_name = {"Linux": "linux", "Darwin": "darwin", "Windows": "windows"}.get(system)
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64",
            "i386": "386", "i686": "386", "x86": "386"}.get(machine.lower())
    suffix = {"darwin": ".tgz", "windows": ".exe"}.get(os_name, "")
    name = f"cloudflared-{os_name}-{arch}{suffix}"
    if name not in ASSETS:
        raise RuntimeError(f"No pinned cloudflared binary for {system}/{machine}; install cloudflared yourself.")
    return name


def private_write(path: Path, text: str) -> None:
    # Never overwrite existing files. On Windows the selected private directory's
    # inherited ACL applies; keep the directory under your user profile.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii", newline="\n") as f:
        f.write(text)


def key_for(path: Path) -> str:
    if path.is_symlink():
        raise ValueError("Key file cannot be a symbolic link")
    if not path.exists():
        private_write(path, secrets.token_urlsafe(32))
    if not path.is_file():
        raise ValueError("Key file must be a regular file")
    if os.name != "nt" and path.stat().st_mode & 0o077:
        raise ValueError("Key file permissions must not allow group or other access")
    with path.open("rb") as f:
        key = f.read(1025).decode("utf-8-sig").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", key):
        raise ValueError("Invalid key file: expected 43–128 base64url characters")
    return key


def cloudflared_binary(state: Path, *, use_package_managers=True) -> str:
    windows = os.name == "nt"
    found = find_cloudflared(windows)
    if found:
        return found
    # A verified cached upstream release also counts as installed: do not
    # rerun failed package managers during every subsequent quickstart.
    cache = state / "tools" / CLOUDFLARED_VERSION
    try:
        name = asset_name(platform.system(), platform.machine())
        cached_asset = cache / name
        cached = cached_asset.is_file() and digest(cached_asset) == ASSETS[name]
    except RuntimeError:
        # A package manager may support an architecture not in our pinned list.
        cached = False
    if not cached and windows and use_package_managers:
        found = locate_or_install(windows=True)
        if found:
            return found
    name = asset_name(platform.system(), platform.machine())
    cache.mkdir(parents=True, exist_ok=True)
    executable = cache / ("cloudflared.exe" if os.name == "nt" else "cloudflared")
    asset = cache / name
    # Verify cached bytes, even after a previous successful download. A macOS
    # archive is re-extracted from its verified bytes before execution.
    if not asset.is_file() or digest(asset) != ASSETS[name]:
        print(f"Downloading pinned cloudflared {CLOUDFLARED_VERSION} ({name})...", flush=True)
        with tempfile.TemporaryDirectory(dir=cache) as d:
            candidate = Path(d) / name
            url = f"https://github.com/cloudflare/cloudflared/releases/download/{CLOUDFLARED_VERSION}/{name}"
            with urlopen(Request(url, headers={"User-Agent": "coding-mcp-quickstart"}), timeout=45) as response:
                with candidate.open("xb") as out:
                    total = 0
                    while chunk := response.read(1024 * 1024):
                        total += len(chunk)
                        if total > 100 * 1024 * 1024:
                            raise RuntimeError("Cloudflared asset exceeds download limit")
                        out.write(chunk)
            if digest(candidate) != ASSETS[name]:
                raise RuntimeError("Cloudflared digest mismatch; refusing to run downloaded binary")
            os.replace(candidate, asset)
    if name.endswith(".tgz"):
        with tarfile.open(asset, "r:gz") as tar:
            members = [m for m in tar.getmembers() if m.isfile() and Path(m.name).name == "cloudflared"]
            if len(members) != 1 or members[0].size > 100 * 1024 * 1024:
                raise RuntimeError("Unexpected cloudflared archive content")
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
                with tar.extractfile(members[0]) as src:
                    shutil.copyfileobj(src, tmp)
                temp = Path(tmp.name)
            os.replace(temp, executable)
    else:
        if asset != executable:
            shutil.copyfile(asset, executable)
    if os.name != "nt":
        executable.chmod(0o700)
    if not verified(str(executable)):
        raise RuntimeError("Verified official cloudflared asset did not pass the version probe")
    return str(executable)


def allocate_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def launch(argv, log: Path, *, env=None) -> subprocess.Popen:
    with log.open("xb") as stream:
        return subprocess.Popen(argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=stream, stderr=subprocess.STDOUT,
                                start_new_session=os.name != "nt",
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)


def stop(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=6)
    except (OSError, subprocess.TimeoutExpired):
        if proc.poll() is not None:
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.wait(timeout=5)


def check_mcp(url: str, *, local: bool = False) -> bool:
    """Verify actual initialization and a tool result without logging the URL."""
    headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-03-26"}
    with httpx.Client(timeout=5, headers=headers, trust_env=not local) as c:
        def rpc(method, params=None):
            result = c.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
            result.raise_for_status()
            return result.json()["result"]
        version = rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                      "clientInfo": {"name": "coding-mcp-quickstart", "version": "1"}})
        c.headers["MCP-Protocol-Version"] = version["protocolVersion"]
        c.post(url, json={"jsonrpc": "2.0", "method": "notifications/initialized"}).raise_for_status()
        names = {t["name"] for t in rpc("tools/list")["tools"]}
        if {"shell_start", "shell_exec", "create_file"} & names:
            raise RuntimeError("Refusing to expose an unrestricted workspace")
        info = rpc("tools/call", {"name": "workspace_info", "arguments": {}})
        data = info.get("structuredContent") or json.loads(info["content"][0]["text"])
        return data.get("mode") == "demo" and data.get("workspace") == "disposable-demo"


def wait_local(proc, url: str) -> None:
    for _ in range(80):
        if proc.poll() is not None:
            break
        try:
            if check_mcp(url, local=True):
                return
        except (httpx.TransportError, httpx.HTTPStatusError, KeyError, ValueError):
            pass
        time.sleep(0.25)
    raise RuntimeError("Fixture MCP did not initialize; check server.log")


def wait_tunnel(proc, log: Path) -> str:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        text = log.read_text(encoding="utf-8", errors="replace")
        match = DOMAIN.search(text)
        if match and "Registered tunnel connection" in text:
            return match.group(0)
        time.sleep(0.25)
    raise RuntimeError("Quick Tunnel did not register; check tunnel.log")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tunnel", choices=("cloudflared", "none"), default="cloudflared",
                        help="cloudflared or bring your own HTTPS tunnel")
    parser.add_argument("--port", type=int, default=0, help="0 picks an unused loopback port")
    parser.add_argument("--key-file", type=Path, help="optional persistent private key file; otherwise random per launch")
    parser.add_argument("--state-dir", type=Path, default=ROOT / ".quickstart", help="private local logs and tool cache")
    parser.add_argument("--url-file", type=Path, help="optional new private file for full URL (no overwrite)")
    parser.add_argument("--check-only", action="store_true", help="local smoke test only; never start a tunnel")
    parser.add_argument("--no-package-manager", action="store_true",
                        help="skip Windows package-manager installs; use existing cloudflared or pinned download")
    args = parser.parse_args()

    def request_stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, request_stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, request_stop)
    if not 0 <= args.port <= 65535:
        parser.error("invalid port")
    if args.check_only and args.tunnel != "none":
        parser.error("--check-only requires --tunnel none")
    if args.url_file is not None and args.url_file.exists():
        parser.error("--url-file must not already exist")
    state = args.state_dir.expanduser().resolve()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run-", dir=state))
    server = tunnel = None
    # This temporary key is removed when the supervisor stops. Only the logs
    # remain; the user may explicitly choose a separate persistent key file.
    with tempfile.TemporaryDirectory(prefix="coding-mcp-key-") as keydir:
        key_path = args.key_file.expanduser().absolute() if args.key_file else Path(keydir) / "key"
        try:
            key = key_for(key_path)
            port = args.port or allocate_port()
            env = {**os.environ}; env.pop("CODING_MCP_WEB_KEY", None)
            server = launch([sys.executable, str(ROOT / "server.py"), "--web-demo", "--port", str(port),
                             "--web-key-file", str(key_path)], run / "server.log", env=env)
            local = f"http://127.0.0.1:{port}/mcp/{key}"
            wait_local(server, local)
            print(f"Local disposable MCP ready on port {port}. Logs: {run}", flush=True)
            if args.check_only:
                print("Fixture-only MCP test passed.", flush=True)
                return
            if args.tunnel == "cloudflared":
                binary = cloudflared_binary(state, use_package_managers=not args.no_package_manager)
                tunnel = launch([binary, "tunnel", "--url", f"http://127.0.0.1:{port}",
                                 "--http-host-header", f"127.0.0.1:{port}"], run / "tunnel.log")
                public = wait_tunnel(tunnel, run / "tunnel.log") + "/mcp/" + key
                verified = False
                for _ in range(10):
                    try:
                        if check_mcp(public):
                            verified = True
                            break
                    except (httpx.HTTPError, KeyError, ValueError):
                        time.sleep(1)
                print("Public HTTPS preflight passed." if verified else
                      "Tunnel registered, but public preflight could not complete from this host; test in Web Chat.", flush=True)
                url = public
            else:
                url = local
                print("Bring your own HTTPS tunnel; set its origin Host to 127.0.0.1:" + str(port), flush=True)
            if args.url_file:
                private_write(args.url_file.expanduser().resolve(), url + "\n")
            print("\nPRIVATE MCP URL (keep this secret):\n" + url + "\n", flush=True)
            print("Demo only. Press Ctrl+C to stop the server and tunnel.", flush=True)
            while server.poll() is None and (tunnel is None or tunnel.poll() is None):
                time.sleep(0.5)
            raise RuntimeError("Server or tunnel exited; inspect the local logs")
        except KeyboardInterrupt:
            print("Stopping quickstart...", flush=True)
        except (OSError, RuntimeError, ValueError, httpx.HTTPError) as exc:
            detail = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            print(f"Quickstart failed: {detail}; inspect {run}", file=sys.stderr)
            raise SystemExit(1) from None
        finally:
            try:
                stop(tunnel)
            finally:
                stop(server)


if __name__ == "__main__":
    main()
