"""Real HTTP + MCP end-to-end smoke test, no external services."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from urllib import error, request

HERE = Path(__file__).resolve().parent
TOKEN = secrets.token_urlsafe(32)


class Client:
    def __init__(self, port, token=TOKEN, endpoint="/mcp"):
        self.url = f"http://127.0.0.1:{port}{endpoint}"
        self.token = token
        self.version = "2025-03-26"

    def http(self, raw, headers=None):
        fields = {"Accept": "application/json, text/event-stream",
                  "Content-Type": "application/json", "MCP-Protocol-Version": self.version}
        if self.token:
            fields["Authorization"] = "Bearer " + self.token
        fields.update(headers or {})
        with request.urlopen(request.Request(self.url, raw, fields), timeout=8) as res:
            return res.read()

    def rpc(self, method, params=None, *, notification=False):
        envelope = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notification:
            envelope["id"] = 1
        raw = self.http(json.dumps(envelope).encode())
        if notification:
            return raw
        msg = json.loads(raw)
        if "error" in msg:
            raise ValueError(msg["error"])
        return msg["result"]

    def initialize(self):
        res = self.rpc("initialize", {"protocolVersion": self.version, "capabilities": {},
                                      "clientInfo": {"name": "smoke", "version": "0.1"}})
        self.version = res["protocolVersion"]
        self.rpc("notifications/initialized", notification=True)
        return res

    def call(self, name, **args):
        res = self.rpc("tools/call", {"name": name, "arguments": args})
        if res.get("isError"):
            raise ValueError(res)
        if "structuredContent" in res:
            return res["structuredContent"]
        return json.loads(res["content"][0]["text"])


class Smoke(unittest.TestCase):
    def launch(self, *args, web_key=None, entrypoint=HERE / "server.py", entry_args=()):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        capture_dir = TemporaryDirectory(prefix="coding-mcp-smoke-")
        self.addCleanup(self.cleanup_capture, capture_dir)
        capture = Path(capture_dir.name) / "startup.txt"
        env = {**os.environ, "CODING_MCP_TOKEN": TOKEN}
        env.pop("CODING_MCP_WEB_KEY", None)
        if web_key and "--web-key-file" not in args:
            env["CODING_MCP_WEB_KEY"] = web_key
        with capture.open("wb") as log:
            p = subprocess.Popen(
                [sys.executable, str(entrypoint), *entry_args, "--port", str(port), *args],
                env=env,
                stdout=log, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
            )
        self.addCleanup(self.stop, p)
        if web_key:
            c = Client(port, None, "/mcp/" + web_key)
        else:
            c = Client(port) if "--web-demo" not in args else None
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if p.poll() is not None:
                self.fail(f"server exited {p.returncode}")
            if c is None:
                pattern = rf"^MCP URL: http://127\.0\.0\.1:{port}(/mcp/[A-Za-z0-9_-]{{43}})$"
                match = re.search(pattern, capture.read_text(encoding="utf-8"), re.MULTILINE)
                if match is None:
                    time.sleep(0.05)
                    continue
                c = Client(port, None, match.group(1))
            try:
                c.initialize()
                break
            except error.URLError:
                time.sleep(0.05)
        else:
            self.fail("server startup timed out")
        c.trace_file = capture
        return c, port, p

    @staticmethod
    def cleanup_capture(directory):
        # Windows may release inherited output handles shortly after the
        # launcher returns. Retry only the test-owned temporary directory.
        for attempt in range(30):
            try:
                directory.cleanup()
                return
            except PermissionError:
                if os.name != "nt" or attempt == 29:
                    raise
                time.sleep(0.1)

    @staticmethod
    def stop(p):
        if p.poll() is not None:
            return
        if os.name == "nt":
            try:
                p.send_signal(signal.CTRL_BREAK_EVENT)
                p.wait(timeout=5)
                return
            except (OSError, subprocess.TimeoutExpired):
                # Only our test-owned process tree, never another server.
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               check=False, timeout=5)
                p.wait(timeout=5)
                return
        p.terminate()
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()

    def complete(self, c, jid, cursor=0, wait_limit_s=35):
        chunks = []
        deadline = time.monotonic() + wait_limit_s
        while time.monotonic() < deadline:
            chunk = c.call("job_read", job_id=jid, cursor=cursor,
                           wait_ms=500 if wait_limit_s > 35 else 0)
            chunks.extend(e["text"] for e in chunk["entries"])
            cursor = chunk["next_cursor"]
            if chunk["status"] != "running" and not chunk["has_more"]:
                return chunk, "".join(chunks)
            time.sleep(0.05)
        self.fail("job did not finish")

    def test_web_fixture_has_no_shell_or_freeform_write(self):
        c, port, _ = self.launch("--web-demo")
        old_path = "/" + c.url.split("/", 3)[3]
        for path in ("/mcp", "/mcp/" + "x" * 43, old_path + "/"):
            with self.assertRaises(error.HTTPError) as ex:
                Client(port, None, path).rpc("tools/list")
            self.assertEqual(ex.exception.code, 404)
        other, port2, _ = self.launch("--web-demo")
        self.assertNotEqual(old_path, "/" + other.url.split("/", 3)[3])
        with self.assertRaises(error.HTTPError) as ex:
            Client(port2, None, old_path).rpc("tools/list")
        self.assertEqual(ex.exception.code, 404)
        with self.assertRaises(error.HTTPError):
            c.http(b"{}", {"Origin": "https://unexpected.invalid"})
        tools = {t["name"]: t for t in c.rpc("tools/list")["tools"]}
        self.assertEqual(set(tools), {"workspace_info", "read_file", "edit_file",
                                      "demo_test_start", "job_read", "job_cancel",
                                      "workspace_files", "search_text", "workspace_diff"})
        info = c.call("workspace_info")
        self.assertIsNone(info["default_shell"])
        self.assertFalse(info["ssh_enabled"])
        self.assertEqual(info["ssh_profile_count"], 0)
        self.assertEqual(info["shells"], [])
        self.assertFalse(tools["edit_file"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["read_file"]["annotations"]["readOnlyHint"])
        with self.assertRaises(ValueError):
            c.call("edit_file", path="test-state.txt", old_text="FAIL", new_text="anything")
        with self.assertRaises(ValueError):
            c.call("read_file", path="../server.py")
        c.call("edit_file", path="test-state.txt", old_text="FAIL", new_text="PASS")
        jid = c.call("demo_test_start", request_id="secret-path-test")["job_id"]
        end, log = self.complete(c, jid)
        self.assertEqual(end["exit_code"], 0)
        self.assertIn("PASS", log)

    def test_demo_project_fix(self):
        c, _, _ = self.launch("--web-demo")
        files = c.call("workspace_files", pattern="*.py")["files"]
        self.assertEqual(files, ["src/answer.py"])
        self.assertEqual(c.call("workspace_files", directory="tests")["files"],
                         ["tests/expected.txt"])
        matches = c.call("search_text", query="return 41", pattern="*.py")["matches"]
        self.assertEqual((matches[0]["path"], matches[0]["line"]), ("src/answer.py", 2))
        self.assertEqual(c.call("read_file", path="tests/expected.txt")["text"].strip(), "42")
        self.assertFalse(c.call("workspace_diff", path="src/answer.py")["changed"])
        failed = c.call("demo_test_start", request_id="code-before", profile="project")["job_id"]
        end, _ = self.complete(c, failed)
        self.assertEqual(end["exit_code"], 1)
        with self.assertRaises(ValueError):
            c.call("edit_file", path="src/answer.py", old_text="return 41", new_text="arbitrary")
        c.call("edit_file", path="src/answer.py", old_text="return 41", new_text="return 42")
        diff = c.call("workspace_diff", path="src/answer.py")
        self.assertIn("-    return 41", diff["diff"])
        self.assertIn("+    return 42", diff["diff"])
        self.assertFalse(diff["truncated"])
        jid = c.call("demo_test_start", request_id="code-after", profile="project")["job_id"]
        end, log = self.complete(c, jid)
        self.assertEqual(end["exit_code"], 0)
        self.assertIn("PASS", log)
        self.assertEqual(c.call("read_file", path="test-state.txt")["text"].strip(), "FAIL")

    def test_fixed_key_file_environment_and_trace(self):
        key = secrets.token_urlsafe(32)
        d = TemporaryDirectory(prefix="coding-mcp-key-")
        self.addCleanup(d.cleanup)
        path = Path(d.name) / "key.txt"
        path.write_bytes(b"\xef\xbb\xbf" + key.encode("ascii") + b"\r\n")
        c, port, proc = self.launch("--web-demo", "--web-key-file", str(path), web_key=key)
        result = c.call("read_file", path="test-state.txt")
        self.assertEqual(result["text"].strip(), "FAIL")
        # Authorization and Cookie must never appear in diagnostics.
        header_secret = "never-log-this-header"
        c.http(json.dumps({"jsonrpc": "2.0", "method": "ping", "id": 12}).encode(),
               {"Authorization": "Bearer " + header_secret, "Cookie": header_secret})
        with self.assertRaises(error.HTTPError) as ex:
            Client(port, None).rpc("tools/list")
        self.assertEqual(ex.exception.code, 404)
        self.stop(proc)
        raw = c.trace_file.read_text(encoding="utf-8")
        self.assertNotIn(key, raw)
        self.assertNotIn(header_secret, raw)
        records = [json.loads(line.removeprefix("MCP_TRACE ")) for line in raw.splitlines()
                   if line.startswith("MCP_TRACE ")]
        trace = next(e["trace"] for e in records if e["event"] == "request_body"
                     and (e.get("body") or {}).get("params", {}).get("name") == "read_file")
        reply = next(e for e in records if e["trace"] == trace and e["event"] == "response")
        self.assertEqual(reply["status"], 200)
        self.assertTrue(reply["complete"])
        self.assertIn("FAIL", json.dumps(reply["body"]))
        self.assertTrue(any(e.get("status") == 404 for e in records))
        # Start a new server with the same key via the other configuration method.
        second, _, proc2 = self.launch("--web-demo", web_key=key)
        self.assertEqual(second.call("workspace_info")["mode"], "demo")
        self.stop(proc2)

    def test_http_tool_workflow(self):
        c, port, _ = self.launch("--demo")
        with self.assertRaises(error.HTTPError) as ex:
            Client(port, None).rpc("tools/list")
        self.assertEqual(ex.exception.code, 401)
        with self.assertRaises(error.HTTPError):
            c.http(b"{}", {"Origin": "https://unexpected.invalid"})
        self.assertEqual(c.call("read_file", path="test-state.txt")["text"].strip(), "FAIL")
        failed = c.call("demo_test_start", request_id="failing-test")["job_id"]
        end, log = self.complete(c, failed)
        self.assertEqual(end["exit_code"], 1)
        self.assertIn("FAIL", log)
        c.call("edit_file", path="test-state.txt", old_text="FAIL", new_text="PASS")
        self.assertEqual(c.call("demo_test_start", request_id="failing-test")["job_id"], failed)
        # Concurrent retries must all get one job; launch must not wait for it.
        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(lambda _: c.call("demo_test_start", request_id="passing-test")["job_id"], range(4)))
        self.assertLess(time.monotonic() - start, 2.5)
        self.assertEqual(len(set(ids)), 1)
        jid = ids[0]
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            head = c.call("job_read", job_id=jid)
            if head["entries"]:
                break
            time.sleep(0.05)
        self.assertIn("start", "".join(e["text"] for e in head["entries"]))
        self.assertEqual(head["status"], "running")
        fresh = Client(port)
        fresh.initialize()
        end, tail = self.complete(fresh, jid, head["next_cursor"])
        self.assertEqual(end["exit_code"], 0)
        self.assertNotIn("start", tail)
        self.assertIn("PASS", tail)
        cancelled = fresh.call("demo_test_start", request_id="cancel-test")["job_id"]
        fresh.call("job_cancel", job_id=cancelled)
        end, _ = self.complete(fresh, cancelled)
        self.assertEqual(end["status"], "cancelled")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "native mode refuses root")
    def test_trusted_native_shell(self):
        with TemporaryDirectory(prefix="native-é-") as d:
            root = Path(d)
            (root / "测试.txt").write_bytes(b"before\r\n" if os.name == "nt" else b"before\n")
            (root / ".env").write_text("NATIVE_SCAN_SENTINEL=yes", encoding="utf-8")
            (root / "long.txt").write_bytes(b"x" * 65537)
            if os.name != "nt":
                (root / "outside.txt").symlink_to(Path(d).parent / "not-in-workspace")
            c, _, proc = self.launch("--trusted-local-shell", d, "--shell-default-timeout", "20", "--shell-max-timeout", "90")
            self.assertEqual(c.call("workspace_info")["connector_version"], "0.2.11")
            self.assertFalse(c.call("workspace_info")["ssh_enabled"])
            self.assertFalse({"ssh_profiles", "ssh_exec", "ssh_start"} & {t["name"] for t in c.rpc("tools/list")["tools"]})
            self.assertEqual(c.call("read_file", path="测试.txt")["text"], "before\r\n" if os.name == "nt" else "before\n")
            self.assertEqual(set(c.call("workspace_files")["files"]), {"测试.txt", "long.txt"})
            self.assertEqual(c.call("search_text", query="before")["matches"][0]["path"], "测试.txt")
            self.assertFalse(c.call("workspace_diff", path="测试.txt")["tracked"])
            c.call("edit_file", path="测试.txt", old_text="before", new_text="after")
            self.assertEqual((root / "测试.txt").read_bytes(), b"after\r\n" if os.name == "nt" else b"after\n")
            self.assertIn("+after", c.call("workspace_diff", path="测试.txt")["diff"])
            created = c.call("create_file", path="new.py", text="print('hello')\n")
            self.assertTrue(created["updated"])
            with self.assertRaises(ValueError):
                c.call("create_file", path="new.py", text="overwrite")
            self.assertIn("+print('hello')", c.call("workspace_diff", path="new.py")["diff"])
            c.call("edit_file", path="new.py", old_text="print('hello')", new_text="")
            self.assertEqual(c.call("read_file", path="new.py")["text"], "\n")
            c.call("create_file", path="empty.txt", text="")
            self.assertEqual((root / "empty.txt").stat().st_size, 0)
            for bad in ("../outside.txt", ".git/new.txt", "missing/child.txt"):
                with self.assertRaises(ValueError):
                    c.call("create_file", path=bad, text="x")
            if os.name != "nt":
                (root / "alias.txt").symlink_to(root / "测试.txt")
                with self.assertRaises(ValueError):
                    c.call("read_file", path="alias.txt")
            info = c.call("workspace_info")
            names = {item["name"] for item in info["shells"]}
            default = info["default_shell"]
            self.assertIn(default, names)
            self.assertTrue(all("description" in item and "executable" not in item for item in info["shells"]))
            if os.name != "nt":
                self.assertEqual(default, "sh")
            command = "Write-Output TEST" if os.name == "nt" else "printf 'TEST\\n'"
            first = c.call("shell_exec", command=command, request_id="native", wait_ms=5000)
            jid = first["job_id"]
            self.assertEqual(c.call("shell_start", command=command, request_id="native", shell=default)["job_id"], jid)
            for other in sorted(names - {default}):
                with self.assertRaises(ValueError):
                    c.call("shell_start", command=command, request_id="native", shell=other)
            for invalid in ("arbitrary.exe", "/bin/sh", "git-bash" if os.name != "nt" else "sh"):
                with self.assertRaises(ValueError):
                    c.call("shell_exec", command=command, request_id="bad-shell", shell=invalid)
            end, out = self.complete(c, jid)
            self.assertEqual(end["exit_code"], 0)
            self.assertIn("TEST", out)
            self.assertEqual(end["timeout_s"], 20)
            self.assertEqual(c.call("workspace_info")["shell_max_timeout_s"], 90)
            with self.assertRaises(ValueError):
                c.call("shell_exec", command=command, request_id="invalid-timeout", timeout_s=91)
            if os.name != "nt":
                self.assertEqual(first["status"], "succeeded")
            with self.assertRaises(ValueError):
                c.call("shell_start", command=command + " ", request_id="native")
            with self.assertRaises(ValueError):
                c.call("shell_exec", command=command, request_id="invalid-wait", wait_ms=5001)
            mixed = ("[Console]::Out.WriteLine('OUT'); [Console]::Error.WriteLine('ERR'); exit 7" if os.name == "nt"
                     else "printf OUT; printf ERR >&2; exit 7")
            page = c.call("shell_exec", command=mixed, request_id="streams", wait_ms=0)
            tail, _ = self.complete(c, page["job_id"], cursor=page["next_cursor"])
            result = c.call("job_read", job_id=page["job_id"], cursor=0)
            self.assertEqual(tail["exit_code"], 7)
            self.assertIn("OUT", "".join(e["text"] for e in result["entries"] if e["stream"] == "stdout"))
            self.assertIn("ERR", "".join(e["text"] for e in result["entries"] if e["stream"] == "stderr"))
            for path in ("../outside", "C:/Windows/test.txt", "x.txt:stream", ".git/config"):
                with self.assertRaises(ValueError):
                    c.call("read_file", path=path)
            slow = "Start-Sleep -Seconds 10" if os.name == "nt" else "sleep 10"
            yielded = c.call("shell_exec", command=slow, request_id="timeout", timeout_s=1, wait_ms=0)
            self.assertEqual(yielded["status"], "running")
            timed = yielded["job_id"]
            end, _ = self.complete(c, timed)
            self.assertEqual(end["status"], "timed_out")
            self.assertEqual(end["timeout_s"], 1)
            cancel = c.call("shell_exec", command=slow, request_id="cancel-local", wait_ms=0)
            c.call("job_cancel", job_id=cancel["job_id"])
            end, _ = self.complete(c, cancel["job_id"])
            self.assertEqual(end["status"], "cancelled")
            for name in sorted(names):
                if name in {"pwsh", "powershell"}:
                    quote_command = 'Write-Output "quoted value"; exit 0'
                elif name == "cmd":
                    quote_command = 'echo "quoted value" & exit /b 0'
                else:
                    quote_command = 'printf "%s\\n" "quoted value"'
                # Shell cold-start costs can be substantial on Windows CI
                # (especially Windows PowerShell 5.1). Test the actual shell
                # with a separate bounded startup budget; do not change the
                # server's default or the explicit timeout/cancel assertions.
                probe_timeout = 90 if name == "powershell" else 60
                started = c.call("shell_exec", command=quote_command, request_id="probe-" + name,
                                 shell=name, timeout_s=probe_timeout, wait_ms=1000)
                end, output = self.complete(c, started["job_id"], wait_limit_s=probe_timeout + 15)
                self.assertEqual(end["timeout_s"], probe_timeout)
                if os.name == "nt" and name in {"pwsh", "powershell"} and end["exit_code"] != 0:
                    # Diagnostic only: never retry or relax the actual MCP
                    # assertion. Compare a fixed harmless command in a direct
                    # process with sanitized and normal harness environments.
                    # Do not log env values or arbitrary process output.
                    from server import child_environment
                    from shells import discover_shells
                    available, _ = discover_shells()
                    diagnostic_env = child_environment(root, native_shell=True)
                    safe_status = {key: end.get(key) for key in
                                   ("status", "exit_code", "elapsed_s", "timeout_s", "output_incomplete")}
                    print("PowerShell native probe failed:", name, safe_status,
                          "captured chars:", len(output), file=sys.stderr)
                    for label, env in (("sanitized", diagnostic_env), ("normal", None)):
                        started_at = time.monotonic()
                        try:
                            direct = subprocess.run(available[name].invocation(quote_command), cwd=root,
                                                    env=env, stdin=subprocess.DEVNULL,
                                                    capture_output=True, timeout=45, check=False)
                            print("PowerShell direct startup:", label,
                                  "exit:", direct.returncode,
                                  "elapsed_s:", round(time.monotonic() - started_at, 2),
                                  "stdout_bytes:", len(direct.stdout),
                                  "stderr_bytes:", len(direct.stderr),
                                  "expected_marker:", b"quoted value" in direct.stdout,
                                  file=sys.stderr)
                        except (OSError, subprocess.SubprocessError) as exc:
                            print("PowerShell direct startup:", label, type(exc).__name__,
                                  "elapsed_s:", round(time.monotonic() - started_at, 2), file=sys.stderr)
                self.assertEqual(end["status"], "succeeded",
                                 (name, end["status"], end["exit_code"], end["elapsed_s"], len(output)))
                self.assertEqual(end["exit_code"], 0, (name, end["status"], end["elapsed_s"], len(output)))
                self.assertIn("quoted value", output, name)
            for name in sorted(names & {"nemosh", "ash"}):
                # Verify the actual POSIX argument grammar, separate streams,
                # exit status, and job lifecycle for these newly supported shells.
                page = c.call("shell_exec", command='printf "%s\\n" "a b"; printf ERR >&2; exit 7',
                              request_id=name + "-streams", shell=name, wait_ms=0)
                end, _ = self.complete(c, page["job_id"])
                result = c.call("job_read", job_id=page["job_id"])
                self.assertEqual(end["exit_code"], 7, name)
                self.assertIn("a b", "".join(e["text"] for e in result["entries"] if e["stream"] == "stdout"))
                self.assertIn("ERR", "".join(e["text"] for e in result["entries"] if e["stream"] == "stderr"))
                timed = c.call("shell_start", command="sleep 10", request_id=name + "-timeout",
                               shell=name, timeout_s=1)
                end, _ = self.complete(c, timed["job_id"])
                self.assertEqual(end["status"], "timed_out", name)
                cancelled = c.call("shell_start", command="sleep 10", request_id=name + "-cancel",
                                   shell=name)
                c.call("job_cancel", job_id=cancelled["job_id"])
                end, _ = self.complete(c, cancelled["job_id"])
                self.assertEqual(end["status"], "cancelled", name)
            if "cmd" in names:
                page = c.call("shell_exec", command='echo "OUT" & echo ERR 1>&2 & exit /b 7',
                              request_id="cmd-streams", shell="cmd", wait_ms=0)
                end, _ = self.complete(c, page["job_id"])
                output = c.call("job_read", job_id=page["job_id"])
                self.assertEqual(end["exit_code"], 7)
                self.assertIn("OUT", "".join(e["text"] for e in output["entries"] if e["stream"] == "stdout"))
                self.assertIn("ERR", "".join(e["text"] for e in output["entries"] if e["stream"] == "stderr"))
            self.stop(proc)  # release cwd before Windows temp cleanup


if __name__ == "__main__":
    unittest.main(verbosity=2)
