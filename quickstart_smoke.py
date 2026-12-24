"""Mocked Windows cloudflared installation decisions; no real packages installed."""
from pathlib import Path
import subprocess
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cloudflared_install import locate_or_install, search_directories, manager_commands


class InstallTests(unittest.TestCase):
    def setup_fake(self, tools, succeed=None, existing=False):
        self.calls = []
        state = {"available": existing}
        names = {name: str(Path("/fake") / name) for name in tools}
        names["cloudflared.exe"] = str(Path("/fake") / "cloudflared.exe")

        def candidates(options, directories):
            for option in options:
                if option in names and (option != "cloudflared.exe" or state["available"]):
                    yield names[option]

        def run(argv, timeout):
            name = Path(argv[0]).name
            self.calls.append(name)
            if name == "cloudflared.exe":
                return subprocess.CompletedProcess(argv, 0, "cloudflared version 2026.12.2", "")
            if name == "scoop.cmd":
                raise subprocess.TimeoutExpired(argv, timeout)
            if name == succeed:
                state["available"] = True
            # Some installers report nonzero despite successfully installing.
            return subprocess.CompletedProcess(argv, 1, "", "")
        self.addCleanup(patch.stopall)
        patch("cloudflared_install.executable_candidates", side_effect=candidates).start()
        return dict(windows=True, run=run, directories=lambda: ("/fake",),
                    report=lambda *a, **kw: None)

    def test_installed_first(self):
        opts = self.setup_fake(["scoop.cmd", "winget.exe"], existing=True)
        self.assertTrue(locate_or_install(**opts).endswith("cloudflared.exe"))
        self.assertEqual(self.calls, ["cloudflared.exe"])

    def test_fallback_order(self):
        opts = self.setup_fake(["scoop.cmd", "winget.exe", "choco.exe"], succeed="choco.exe")
        self.assertTrue(locate_or_install(**opts).endswith("cloudflared.exe"))
        self.assertEqual(self.calls, ["scoop.cmd", "winget.exe", "choco.exe", "cloudflared.exe"])

    def test_winget_good_even_nonzero(self):
        opts = self.setup_fake(["winget.exe", "choco.exe"], succeed="winget.exe")
        self.assertTrue(locate_or_install(**opts))
        self.assertEqual(self.calls, ["winget.exe", "cloudflared.exe"])

    def test_fallback_no_managers(self):
        self.assertIsNone(locate_or_install(**self.setup_fake([])))
        self.assertEqual(self.calls, [])

    def test_skip(self):
        self.assertIsNone(locate_or_install(**self.setup_fake(["scoop.cmd"]), use_package_managers=False))
        self.assertEqual(self.calls, [])

    def test_bad_probe(self):
        with patch("cloudflared_install.executable_candidates", return_value=iter(["bad", "good"])):
            def run(argv, timeout):
                return subprocess.CompletedProcess(argv, 0, "cloudflared version 1" if argv[0] == "good" else "not it", "")
            self.assertEqual(locate_or_install(windows=False, run=run, directories=lambda: ()), "good")

    def test_path_order_and_relative_skipped(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            import os
            env = {"PATH": os.pathsep.join((str(base / "first"), "", ".", str(base / "second"))),
                   "SCOOP": str(base / "scoop")}
            with patch("cloudflared_install._registry_path", return_value=[]):
                dirs = search_directories(True, env)
            self.assertEqual(dirs[:2], (str(base / "first"), str(base / "second")))
            self.assertIn(str(base / "scoop" / "shims"), dirs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
