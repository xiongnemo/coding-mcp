"""Real loopback MCP HTTP and subprocess jobs against a synthetic SSH client.

No SSH host, credentials, real keys, or external network are used.
"""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib import error

import smoke
from smoke import Client, TOKEN
from ssh_profiles import SshProfile, SshProfiles, SSH_OPTIONS, read_profiles

HERE = Path(__file__).resolve().parent
FIXTURE = {"nas-test": {"host": "fixture-nas", "workspace": "/volume1/Tom's project"},
           "other": {"host": "fixture-other", "workspace": "/other/workspace"}}


def fake_ssh(args):
    """Exercise the real subprocess/HTTP lifecycle on every client OS."""
    if tuple(args[:-2]) != SSH_OPTIONS or args[-2] not in ("fixture-nas", "fixture-other"):
        print("unexpected SSH argv", file=sys.stderr)
        return 99
    if os.environ.get("CODING_MCP_TOKEN") or os.environ.get("CODING_MCP_WEB_KEY"):
        print("connector credential leaked to SSH client", file=sys.stderr)
        return 99
    if sys.stdin.read() != "":
        print("unexpected SSH stdin", file=sys.stderr)
        return 99
    parts = shlex.split(args[-1])
    if len(parts) != 8 or parts[:4] != ["exec", "timeout", "-k", "2"] or parts[5:7] != ["/bin/sh", "-c"]:
        print("unexpected remote command", file=sys.stderr)
        return 99
    deadline = int(parts[4])
    cd, command = parts[-1].split("\n", 1)
    cd_parts = shlex.split(cd)
    if cd_parts[0] != "cd" or cd_parts[2:] != ["||", "exit", "1"]:
        print("invalid working directory wrapper", file=sys.stderr)
        return 99
    print(f"{args[-2]}:{cd_parts[1]}:{deadline}:{command}", flush=True)
    if command == "fixture-timeout":
        sys.stdout.flush()
        return 124
    if command == "fixture-fail":
        print("fixture stderr", file=sys.stderr, flush=True)
        return 7
    if command == "fixture-hold":
        time.sleep(60)
    return 0


class SshSmoke(unittest.TestCase):
    launch = smoke.Smoke.launch
    complete = smoke.Smoke.complete
    stop = staticmethod(smoke.Smoke.stop)
    cleanup_capture = staticmethod(smoke.Smoke.cleanup_capture)

    def config(self, tmp, data=FIXTURE):
        root = Path(tmp).resolve() / "project"
        root.mkdir(exist_ok=True)
        path = root.parent / "profiles.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        if os.name != "nt":
            path.chmod(0o600)
        return root, path

    def test_profile_file_validation_and_quoting(self):
        with TemporaryDirectory() as tmp:
            root, path = self.config(tmp)
            parsed = read_profiles(path, root)
            self.assertEqual(list(parsed), ["nas-test", "other"])
            with patch("ssh_profiles.find_ssh", return_value=["fixture-ssh"]):
                profiles = SshProfiles(parsed, {})
            command = "printf '%s' \"hello';\"; printf unicode-é"
            argv = profiles.prepare("nas-test", command, "my 'subdir", 42)
            self.assertEqual(argv[:-2], ["fixture-ssh", *SSH_OPTIONS])
            self.assertEqual(argv[-2], "fixture-nas")
            parts = shlex.split(argv[-1])
            self.assertEqual(parts[:-1], ["exec", "timeout", "-k", "2", "42", "/bin/sh", "-c"])
            cd, script = parts[-1].split("\n", 1)
            self.assertEqual(shlex.split(cd), ["cd", "/volume1/Tom's project/my 'subdir", "||", "exit", "1"])
            self.assertEqual(script, command)
            for target in ("-oProxyCommand=evil", "someone@host", "host;evil", "", "../host"):
                with self.subTest(host=target), self.assertRaises(ValueError):
                    SshProfile("ok", target, "/project")
            for target in ("/", "/a/../b", "/a//b", "relative", "/a/.", "/a\\b", "/a\nb"):
                with self.subTest(workspace=target), self.assertRaises(ValueError):
                    SshProfile("ok", "test", target)
            for cwd in ("../out", "/other", ".", "a/../b", "a//b", "a\\b", ""):
                with self.subTest(cwd=cwd), self.assertRaises(ValueError):
                    profiles.prepare("nas-test", "true", cwd, 5)
            for timeout in (0, -1, 901, "3", True):
                with self.assertRaises(ValueError):
                    profiles.prepare("other", "true", None, timeout)
            with self.assertRaises(ValueError):
                profiles.prepare("new-host", "true", None, 5)
            with self.assertRaises(ValueError):
                profiles.prepare("other", "before\x00after", None, 5)
            for data in (
                {}, [], {"bad name": FIXTURE["other"]},
                {"x": {"host": "fixture", "workspace": "/ok", "password": "invalid"}},
                {"x": {"host": "fixture", "workspace": 5}},
            ):
                _, path = self.config(tmp, data)
                with self.assertRaises(ValueError):
                    read_profiles(path, root)
            path.write_text('{"x":{"host":"a","host":"b","workspace":"/ok"}}', encoding="utf-8")
            with self.assertRaises(ValueError):
                read_profiles(path, root)
            _, path = self.config(tmp)
            inside = root / "profiles.json"
            shutil.copyfile(path, inside)
            with self.assertRaises(ValueError):
                read_profiles(inside, root)
            if os.name != "nt":
                path.chmod(0o666)
                with self.assertRaises(ValueError):
                    read_profiles(path, root)
                path.chmod(0o600)
                alias = path.with_suffix(".link")
                alias.symlink_to(path)
                with self.assertRaises(ValueError):
                    read_profiles(alias, root)

    @unittest.skipIf(os.name == "nt" or not shutil.which("timeout"), "requires local POSIX timeout fixture")
    def test_remote_wrapper_executes_in_quoted_cwd_and_fails_closed(self):
        # Run only the generated POSIX script locally in our disposable
        # directory, not an SSH client or remote host.
        with TemporaryDirectory(prefix="ssh-quote-") as tmp:
            root = Path(tmp).resolve()
            workspace = root / "Tom's workspace"
            workspace.mkdir()
            (workspace / "sub dir").mkdir()
            profile = SshProfile("fixture", "fixture-host", str(workspace))
            with patch("ssh_profiles.find_ssh", return_value=["fixture-ssh"]):
                profiles = SshProfiles({"fixture": profile}, {})
            script = profiles.prepare("fixture", "pwd; printf 'literal\\n'", "sub dir", 3)[-1]
            out = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=8)
            self.assertEqual(out.returncode, 0)
            self.assertEqual(out.stdout.splitlines(), [str(workspace / "sub dir"), "literal"])
            script = profiles.prepare("fixture", "printf BAD; printf ALSO_BAD", "absent", 3)[-1]
            out = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=8)
            self.assertNotEqual(out.returncode, 0)
            self.assertEqual(out.stdout, "")
            script = profiles.prepare("fixture", "sleep 8; printf BAD", None, 1)[-1]
            start = time.monotonic()
            out = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=6)
            self.assertEqual(out.returncode, 124)
            self.assertEqual(out.stdout, "")
            self.assertLess(time.monotonic() - start, 6)

    def test_modes_refuse_ssh_profiles_at_startup(self):
        from server import build
        with TemporaryDirectory() as tmp:
            root, path = self.config(tmp)
            for mode in (["--demo"], ["--web-demo"], ["--remote-shell", "--workspace", str(root)]):
                out = subprocess.run(
                    [sys.executable, str(HERE / "server.py"), *mode, "--ssh-profiles", str(path)],
                    capture_output=True, text=True, timeout=12,
                    env={**os.environ, "CODING_MCP_TOKEN": TOKEN})
                self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
                self.assertIn("--ssh-profiles requires --trusted-local-shell", out.stderr)
            with self.assertRaises(ValueError):
                build(root, ssh=object())
            with self.assertRaises(ValueError):
                build(root, native_shell=True, remote=object(), ssh=object())

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "native mode refuses root")
    def test_loopback_ssh_jobs_use_only_configured_targets(self):
        with TemporaryDirectory() as tmp:
            root, path = self.config(tmp)
            c, port, _ = self.launch("--trusted-local-shell", str(root), "--ssh-profiles", str(path),
                "--shell-default-timeout", "20", "--shell-max-timeout", "30",
                entrypoint=Path(__file__).resolve(), entry_args=("--fixture-server",))
            info = c.call("workspace_info")
            self.assertTrue(info["ssh_enabled"])
            self.assertEqual(info["ssh_profile_count"], 2)
            catalog = {t["name"]: t for t in c.rpc("tools/list")["tools"]}
            self.assertTrue({"ssh_start", "ssh_exec", "ssh_profiles", "shell_exec",
                             "workspace_files", "job_read", "job_cancel"} <= set(catalog))
            self.assertEqual(set(catalog["ssh_exec"]["inputSchema"]["properties"]["profile"]["enum"]), set(FIXTURE))
            self.assertFalse({"host", "password", "key", "port"} &
                             set(catalog["ssh_exec"]["inputSchema"]["properties"]))
            self.assertTrue(catalog["ssh_exec"]["annotations"]["destructiveHint"])
            self.assertTrue(catalog["ssh_exec"]["annotations"]["openWorldHint"])
            with self.assertRaises(error.HTTPError) as ex:
                Client(port, "incorrect").rpc("tools/list")
            self.assertEqual(ex.exception.code, 401)
            for headers in ({"X-Forwarded-For": "203.0.113.10"}, {"CF-Connecting-IP": "203.0.113.10"},
                            {"Forwarded": "for=203.0.113.10"}, {"Via": "proxy"}):
                with self.assertRaises(error.HTTPError) as ex:
                    c.http(b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}', headers)
                self.assertEqual(ex.exception.code, 403)
            public = c.call("ssh_profiles")
            self.assertFalse(public["sandboxed"])
            self.assertEqual({x["name"] for x in public["profiles"]}, set(FIXTURE))
            head = c.call("ssh_exec", profile="nas-test", command="fixture-fail",
                          request_id="ssh-job", cwd="a subdir", wait_ms=0)
            self.assertEqual(c.call("ssh_start", profile="nas-test", command="fixture-fail",
                                     cwd="a subdir", request_id="ssh-job")["job_id"], head["job_id"])
            end, _ = self.complete(c, head["job_id"], head["next_cursor"])
            self.assertEqual((end["status"], end["exit_code"], end["timeout_s"]), ("failed", 7, 20))
            logs = c.call("job_read", job_id=head["job_id"], cursor=0)["entries"]
            self.assertIn("fixture-nas:/volume1/Tom's project/a subdir:20:fixture-fail",
                          "".join(e["text"] for e in logs if e["stream"] == "stdout"))
            self.assertIn("fixture stderr", "".join(e["text"] for e in logs if e["stream"] == "stderr"))
            for kwargs in ({"profile": "other", "command": "fixture-fail", "cwd": "a subdir"},
                           {"profile": "nas-test", "command": "fixture-new", "cwd": "a subdir"},
                           {"profile": "nas-test", "command": "fixture-fail", "cwd": "different"},
                           {"profile": "nas-test", "command": "fixture-fail", "cwd": "a subdir", "timeout_s": 5}):
                with self.assertRaises(ValueError):
                    c.call("ssh_start", request_id="ssh-job", **kwargs)
            with self.assertRaises(ValueError):
                c.call("shell_start", request_id="ssh-job", command="fixture-fail")
            for kwargs in ({"profile": "unknown"}, {"profile": "-evil"}, {"profile": "other", "cwd": "../out"},
                           {"profile": "other", "timeout_s": 31}, {"profile": "other", "wait_ms": 5001}):
                with self.assertRaises(ValueError):
                    c.call("ssh_exec", command="true", request_id="invalid", **kwargs)
            f = c.call("ssh_exec", profile="other", command="fixture-timeout", request_id="timeout", timeout_s=2)
            end, _ = self.complete(c, f["job_id"], f["next_cursor"])
            self.assertEqual((end["status"], end["exit_code"], end["timeout_s"]), ("timed_out", 124, 2))
            jid = c.call("ssh_start", profile="other", command="fixture-hold", request_id="cancel")["job_id"]
            c.call("job_cancel", job_id=jid)
            end, _ = self.complete(c, jid)
            self.assertEqual(end["status"], "cancelled")
            # Trusted local request and response bodies stay out of diagnostics.
            trace = c.trace_file.read_text(encoding="utf-8")
            self.assertNotIn("fixture-fail", trace)
            self.assertNotIn(TOKEN, trace)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--ssh-fixture":
        sys.exit(fake_ssh(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "--fixture-server":
        sys.argv.pop(1)
        # Test-only dependency injection: do not add a production CLI option for
        # arbitrary executables. The server CLI, Guard and Jobs all run normally.
        import ssh_profiles
        ssh_profiles.find_ssh = lambda: [sys.executable, str(Path(__file__).resolve()), "--ssh-fixture"]
        from server import main
        main()
    else:
        unittest.main(verbosity=2)
