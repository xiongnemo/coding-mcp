"""Test OAuth challenge, policy and remote MCP lifecycle with a local fake runner."""
import asyncio
import json
import os
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from remote import DockerRunner, OAuth, RemoteAuth
from server import build


def config():
    return OAuth("https://connector.example/mcp", "https://login.example/realm",
                 "https://login.example/realm/introspect", "service", "secret", "nemo")


class FakeRunner:
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC"}}

    def prepare(self, command, request_id, timeout, relative_cwd):
        assert command == "printf TEST" and relative_cwd == "tests"
        return [sys.executable, "-I", "-c", "print('TEST')"], lambda: None


class RemoteTests(unittest.IsolatedAsyncioTestCase):
    def test_claims_fail_closed(self):
        oauth = config()
        info = dict(active=True, aud=[oauth.resource], iss=oauth.issuer, sub="nemo",
                    scope="workspace:execute", exp=time.time() + 60)
        self.assertTrue(oauth.matches(info))
        for change in [{"active": False}, {"iss": "https://other.example"},
                       {"aud": ["https://other.example/mcp"]}, {"sub": "someone"},
                       {"scope": "read"}, {"exp": 0}, {"exp": float("nan")},
                       {"nbf": time.time() + 20}]:
            self.assertFalse(oauth.matches({**info, **change}), change)

    def test_no_redirect_or_network_fallback(self):
        oauth = config()
        with patch("remote.build_opener", side_effect=OSError):
            self.assertFalse(oauth.verify("opaque-test-token"))

    def test_docker_command_policy_without_daemon(self):
        class Completed:
            def __init__(self, stdout):
                self.stdout = stdout
        with TemporaryDirectory() as d, patch("remote.shutil.which", return_value="docker"), patch(
                "remote.subprocess.run", side_effect=[Completed("linux"), Completed("sha256:" + "a" * 64 + " linux")]):
            runner = DockerRunner(Path(d), "python:3.12-slim")
            args, _ = runner.prepare("printf 'test'", "id-01", 4, "tests")
        for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                     "--pull=never", "--pids-limit=128"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--workdir") + 1], "/workspace/tests")
        self.assertIn("readonly,bind-recursive=disabled", args[args.index("--mount") + 1])
        self.assertEqual(args[-4:], ["4s", "/bin/sh", "-c", "printf 'test'"])

    async def test_remote_mcp_roundtrip(self):
        oauth = config()
        oauth.verify = lambda token: token == "known-test-token"
        with TemporaryDirectory() as d:
            root = Path(d).resolve()
            (root / "tests").mkdir()
            (root / "tests" / "with.txt").write_text("hello", encoding="utf-8")
            (root / ".env").write_text("DEMO_SECRET", encoding="utf-8")
            app, jobs = build(root, native_shell=True, remote=FakeRunner())
            try:
                async with app.router.lifespan_context(app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=RemoteAuth(app, oauth)),
                    base_url="http://127.0.0.1:8765",
                    headers={"Accept": "application/json, text/event-stream",
                             "MCP-Protocol-Version": "2025-11-25"},
                ) as c:
                    metadata = await c.get(oauth.metadata_path)
                    self.assertEqual(metadata.json()["resource"], oauth.resource)
                    for hdr in ({}, {"Authorization": "Bearer wrong-token"}):
                        res = await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                                           headers=hdr)
                        self.assertEqual(res.status_code, 401)
                        self.assertIn(oauth.metadata_url, res.headers["WWW-Authenticate"])
                    c.headers["Authorization"] = "Bearer known-test-token"

                    async def rpc(method, params=None):
                        res = await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1,
                                                        "method": method, "params": params or {}})
                        self.assertEqual(res.status_code, 200, res.text)
                        return res.json()["result"]

                    async def call(name, **args):
                        return await rpc("tools/call", {"name": name, "arguments": args})

                    ns = await rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                                  "clientInfo": {"name": "preview-smoke", "version": "1"}})
                    self.assertIn("instructions", ns)
                    catalog = {tool["name"]: tool for tool in (await rpc("tools/list"))["tools"]}
                    self.assertIn("shell_start", catalog)
                    self.assertIn("shell_exec", catalog)
                    self.assertFalse({"ssh_profiles", "ssh_exec", "ssh_start"} & set(catalog))
                    result = await call("workspace_info")
                    info = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                    self.assertEqual(info["default_shell"], "sh")
                    self.assertFalse(info["ssh_enabled"])
                    self.assertEqual([s["name"] for s in info["shells"]], ["sh"])
                    self.assertTrue((await call("shell_exec", command="printf TEST", request_id="host-shell",
                                                cwd="tests", shell="pwsh"))["isError"])
                    self.assertNotIn("demo_test_start", catalog)
                    self.assertIn("create_file", catalog)
                    self.assertIn("job_id", catalog["shell_start"]["outputSchema"]["properties"])
                    self.assertTrue(catalog["shell_start"]["annotations"]["destructiveHint"])
                    self.assertTrue((await call("read_file", path=".env"))["isError"])
                    self.assertTrue((await call("create_file", path=".env", text="no"))["isError"])
                    self.assertFalse((await call("create_file", path="tests/new.txt", text="new"))["isError"])
                    self.assertTrue((await call("create_file", path="tests/new.txt", text="overwrite"))["isError"])
                    self.assertEqual((root / "tests/new.txt").read_text(), "new")
                    self.assertTrue((await call("shell_start", command="printf TEST", request_id="bad",
                                                cwd="../outside"))["isError"])
                    self.assertTrue((await call("shell_exec", command="printf TEST", request_id="over-limit",
                                                timeout_s=601, cwd="tests"))["isError"])
                    started = (await call("shell_exec", command="printf TEST", request_id="test-id",
                                          cwd="tests", wait_ms=0))["structuredContent"]
                    repeated = (await call("shell_start", command="printf TEST", request_id="test-id",
                                           cwd="tests", shell="sh"))["structuredContent"]
                    self.assertEqual(started["job_id"], repeated["job_id"])
                    for _ in range(40):
                        status = (await call("job_read", job_id=started["job_id"]))["structuredContent"]
                        if status["status"] != "running":
                            break
                        await asyncio.sleep(0.05)
                    self.assertEqual(status["exit_code"], 0)
                    self.assertIn("TEST", "".join(p["text"] for p in status["entries"]))
            finally:
                jobs.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
