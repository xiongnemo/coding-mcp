"""Test shell discovery and argument construction without executing fake paths."""
import base64
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from shells import Shell, discover_shells
from server import child_environment


class ShellTests(unittest.TestCase):
    def test_windows_preference_and_git_layout(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            system, path, portable = root / "Windows", root / "first", root / "PortableGit"
            powershell = system / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            cmd = system / "System32" / "cmd.exe"
            pwsh = path / "pwsh.exe"
            git = portable / "cmd" / "git.exe"
            bash = portable / "bin" / "bash.exe"
            # The WSL launcher exists but must never be selected as Git Bash.
            fake = {powershell, cmd, pwsh, git, bash, path / "bash.exe"}
            env = {"PATH": os.pathsep.join((str(path), str(portable / "cmd"))), "SYSTEMROOT": str(system)}
            found, default = discover_shells(True, env=env, executable=fake.__contains__, registry_roots=())
            self.assertEqual(default, "pwsh")
            self.assertEqual(list(found), ["pwsh", "powershell", "cmd", "git-bash"])
            self.assertEqual(found["git-bash"].executable, str(bash))
            fake.remove(pwsh)
            found, default = discover_shells(True, env=env, executable=fake.__contains__, registry_roots=())
            self.assertEqual(default, "powershell")
            fake.remove(git)
            found, default = discover_shells(True, env=env, executable=fake.__contains__, registry_roots=())
            self.assertNotIn("git-bash", found)

    def test_windows_registry_install_and_cmd_fallback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            custom = root / "custom Git"
            cmd = root / "System32" / "cmd.exe"
            fake = {custom / "cmd" / "git.exe", custom / "usr" / "bin" / "bash.exe", cmd}
            found, default = discover_shells(True, env={"SYSTEMROOT": str(root), "PATH": "."},
                                             executable=fake.__contains__, registry_roots=(custom,))
            self.assertEqual(default, "cmd")
            self.assertEqual(found["git-bash"].executable, str(custom / "usr" / "bin" / "bash.exe"))
            self.assertEqual(found["cmd"].invocation('echo "hi" & exit /b 0'), ["--cmd", str(cmd), 'echo "hi" & exit /b 0'])

    def test_windows_scoop_direct_binaries_and_active_shim(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            scoop = root / "custom scoop"
            shims = scoop / "shims"
            shims.mkdir(parents=True)
            stable = scoop / "apps" / "nemosh" / "current" / "nemosh.exe"
            nightly = scoop / "apps" / "nemosh-nightly" / "current" / "nemosh.exe"
            busybox = scoop / "apps" / "busybox" / "current" / "busybox.exe"
            standalone_ash = scoop / "apps" / "ash" / "current" / "ash.exe"
            cmd = root / "Windows" / "System32" / "cmd.exe"
            fake = {stable, nightly, busybox, standalone_ash, cmd, shims / "nemosh.exe", shims / "ash.exe"}
            (shims / "nemosh.shim").write_text(f'path = "{nightly}"\n', encoding="utf-8")
            (shims / "ash.shim").write_text(f'path = "{busybox}"\nargs = ash\n', encoding="utf-8")
            env = {"PATH": str(shims), "SYSTEMROOT": str(root / "Windows")}
            found, default = discover_shells(True, env=env, executable=fake.__contains__, registry_roots=())
            self.assertEqual(default, "cmd")
            self.assertEqual(found["nemosh"].invocation('printf "%s" hi'),
                             [str(nightly), "--noprofile", "--norc", "-c", 'printf "%s" hi'])
            self.assertEqual(found["ash"].invocation('printf "%s" hi'),
                             [str(busybox), "ash", "-c", 'printf "%s" hi'])
            fake.remove(nightly)
            fake.remove(busybox)
            found, _ = discover_shells(True, env=env, executable=fake.__contains__, registry_roots=())
            self.assertEqual(found["nemosh"].executable, str(stable))
            self.assertEqual(found["ash"].invocation("exit 7"), [str(standalone_ash), "-c", "exit 7"])
            fake.remove(stable)
            fake.remove(standalone_ash)
            found, _ = discover_shells(True, env=env, executable=fake.__contains__, registry_roots=())
            self.assertNotIn("nemosh", found)
            self.assertNotIn("ash", found)

    def test_windows_scoop_standard_locations_and_path_fallback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            profile, global_root, path = root / "user", root / "global scoop", root / "bin"
            nemosh = profile / "scoop" / "apps" / "nemosh-nightly" / "current" / "nemosh.exe"
            busybox = global_root / "apps" / "busybox" / "current" / "busybox.exe"
            fake = {nemosh, busybox, path / "nemosh.exe", path / "ash.exe"}
            env = {"USERPROFILE": str(profile), "SCOOP_GLOBAL": str(global_root), "PATH": str(path)}
            found, default = discover_shells(True, env=env, executable=fake.__contains__, registry_roots=())
            self.assertEqual(default, "nemosh")
            self.assertEqual(found["nemosh"].executable, str(nemosh))
            self.assertEqual(found["ash"].flags, ("ash", "-c"))
            fake.remove(nemosh)
            fake.remove(busybox)
            found, _ = discover_shells(True, env=env, executable=fake.__contains__, registry_roots=())
            self.assertEqual(found["nemosh"].executable, str(path / "nemosh.exe"))
            self.assertEqual(found["ash"].flags, ("-c",))

    @unittest.skipIf(os.name == "nt", "mock POSIX paths require POSIX Path semantics")
    def test_posix_default_and_path_preference(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            fake = {Path("/bin/sh"), root / "sh", root / "bash", root / "zsh", root / "fish",
                    root / "pwsh", root / "ash", root / "nemosh", Path("/usr/bin/bash"), Path("/usr/bin/dash")}
            found, default = discover_shells(False, env={"PATH": os.pathsep.join((".", str(root)))},
                                             executable=fake.__contains__)
            self.assertEqual(default, "sh")
            self.assertEqual(found["sh"].executable, "/bin/sh")
            self.assertEqual(found["bash"].executable, str(root / "bash"))
            self.assertEqual(found["bash"].invocation('printf "%s" hello')[-4:],
                             ["--noprofile", "--norc", "-c", 'printf "%s" hello'])
            self.assertEqual(found["zsh"].flags, ("-f", "-c"))
            self.assertEqual(found["fish"].flags, ("--no-config", "-c"))
            self.assertEqual(found["ash"].flags, ("-c",))
            self.assertEqual(found["nemosh"].flags, ("--noprofile", "--norc", "-c"))
            self.assertIn("pwsh", found)
            self.assertNotIn("cmd", found)

    def test_powershell_encoded_command_preserves_quotes(self):
        command = 'Write-Output "quoted α"; exit 7'
        for name in ("pwsh", "powershell"):
            shell = Shell(name, "example", "test")
            args = shell.invocation(command)
            self.assertEqual(args[1:-1], ["-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand"])
            self.assertEqual(base64.b64decode(args[-1]).decode("utf-16-le"), command)
            self.assertEqual(shell.public(), {"name": name, "description": "test"})

    def test_native_windows_environment_keeps_shell_paths_not_secrets(self):
        windows_paths = {"USERPROFILE", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "APPDATA",
                         "TEMP", "TMP", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
                         "PROGRAMW6432", "SYSTEMDRIVE"}
        secrets = {"CODING_MCP_TOKEN", "CODING_MCP_WEB_KEY", "OPENAI_API_KEY",
                   "GITHUB_TOKEN", "AZURE_CLIENT_SECRET", "AWS_SECRET_ACCESS_KEY",
                   "PSModulePath", "BASH_ENV", "ENV", "ZDOTDIR"}
        source = {name: "synthetic" for name in windows_paths | secrets | {"PATH", "SystemRoot", "WINDIR"}}
        native = child_environment(Path.cwd(), native_shell=True, windows=True, environ=source)
        self.assertTrue(windows_paths <= set(native))
        self.assertIn("SystemRoot", native)
        self.assertTrue(secrets.isdisjoint(native))
        for is_native, windows in ((False, True), (True, False)):
            filtered = child_environment(Path.cwd(), native_shell=is_native, windows=windows, environ=source)
            self.assertTrue(windows_paths.isdisjoint(filtered))
            self.assertTrue(secrets.isdisjoint(filtered))

    def test_empty_discovery(self):
        self.assertEqual(discover_shells(True, env={}, executable=lambda _: False, registry_roots=()), ({}, None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
