"""Discover only named, non-interactive shells at server startup.

PATH and standard install locations are controlled by the local operator; this
is not a sandbox. No candidate is launched during discovery.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
from typing import Literal

ShellName = Literal["sh", "bash", "zsh", "fish", "dash", "ksh", "tcsh", "pwsh",
                    "powershell", "cmd", "git-bash"]


@dataclass(frozen=True)
class Shell:
    name: str
    executable: str
    description: str
    flags: tuple[str, ...] = ()

    def invocation(self, command: str) -> list[str]:
        if self.name in {"pwsh", "powershell"}:
            # EncodedCommand is the documented UTF-16LE representation. It
            # avoids Windows command-line re-quoting of the user's script.
            encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
            return [self.executable, "-NoLogo", "-NoProfile", "-NonInteractive",
                    "-EncodedCommand", encoded]
        if self.name == "cmd":
            # cmd has its own grammar, not the Windows C-runtime argv grammar.
            # The Windows Job Object helper builds its raw command line.
            return ["--cmd", self.executable, command]
        return [self.executable, *self.flags, command]

    def public(self):
        return {"name": self.name, "description": self.description}


def _git_registry_roots():
    if os.name != "nt":
        return ()
    import winreg
    roots = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for subkey in (r"SOFTWARE\GitForWindows", r"SOFTWARE\WOW6432Node\GitForWindows"):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, "InstallPath")
                if isinstance(value, str):
                    roots.append(value)
            except OSError:
                pass
    return tuple(roots)


def discover_shells(windows=None, *, env=None, executable=None, registry_roots=None):
    """Return insertion-ordered shell mapping and effective default ID.

    The helpers are injectable so Windows discovery is testable on Linux.
    """
    windows = os.name == "nt" if windows is None else windows
    env = os.environ if env is None else env
    executable = (lambda p: shutil.which(str(p)) is not None) if executable is None else executable
    paths = tuple(Path(p.strip('"')) for p in env.get("PATH", "").split(os.pathsep)
                  if p and Path(p.strip('"')).is_absolute())
    found: dict[str, Shell] = {}

    def first(candidates):
        for path in candidates:
            if path.is_absolute() and executable(path):
                return str(path)
        return None

    def lookup(name):
        return tuple(path / name for path in paths)

    def add(name, candidates, description, flags=()):
        actual = first(candidates)
        if actual is not None:
            found[name] = Shell(name, actual, description, flags)

    if windows:
        system = Path(env.get("SYSTEMROOT") or env.get("WINDIR") or r"C:\Windows")
        program_roots = tuple(Path(env[k]) for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")
                              if env.get(k))
        add("pwsh", (*lookup("pwsh.exe"),
                     *(root / "PowerShell" / version / "pwsh.exe"
                       for root in program_roots for version in ("7", "7-preview"))),
            "PowerShell (pwsh); non-interactive, no profile.")
        add("powershell", (system / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe",
                           *lookup("powershell.exe")),
            "Windows PowerShell; non-interactive, no profile.")
        add("cmd", (system / "System32" / "cmd.exe", *lookup("cmd.exe")),
            "Windows Command Prompt (cmd.exe); AutoRun disabled.")

        # Do not accept a bare Windows bash.exe on PATH: Windows ships a WSL
        # launcher with that name. Only inspect Git for Windows install roots.
        git_roots = [root / "Git" for root in program_roots]
        if env.get("LOCALAPPDATA"):
            git_roots.append(Path(env["LOCALAPPDATA"]) / "Programs" / "Git")
        if env.get("USERPROFILE"):
            git_roots.append(Path(env["USERPROFILE"]) / "scoop" / "apps" / "git" / "current")
        for key in ("SCOOP", "SCOOP_GLOBAL"):
            if env.get(key):
                git_roots.append(Path(env[key]) / "apps" / "git" / "current")
        git_roots.extend(Path(root) for root in
                         (_git_registry_roots() if registry_roots is None else registry_roots))
        # Portable Git and package-manager installs may appear as .../cmd/git.exe
        # or .../bin/git.exe. Require the corresponding Git executable and a
        # Git installation layout, never an arbitrary PATH bash.exe.
        for path in paths:
            if path.name.casefold() in {"cmd", "bin", "mingw64", "mingw32"} and executable(path / "git.exe"):
                git_roots.append(path.parent)
                if path.parent.name.casefold() in {"mingw64", "mingw32"}:
                    git_roots.append(path.parent.parent)
        git_candidates = []
        for root in git_roots:
            if (executable(root / "cmd" / "git.exe") or executable(root / "bin" / "git.exe")
                    or executable(root / "mingw64" / "bin" / "git.exe")
                    or executable(root / "mingw32" / "bin" / "git.exe")):
                git_candidates.extend((root / "bin" / "bash.exe", root / "usr" / "bin" / "bash.exe"))
        add("git-bash", git_candidates, "Git for Windows Bash (not WSL); non-interactive, no profiles.",
            ("--noprofile", "--norc", "-c"))
    else:
        # Preserve existing /bin/sh default even if PATH contains another sh.
        add("sh", (Path("/bin/sh"), *lookup("sh")), "POSIX sh; non-interactive.", ("-c",))
        for name, desc, flags in (
            ("bash", "GNU Bash; non-interactive, no profiles.", ("--noprofile", "--norc", "-c")),
            ("zsh", "Z shell; user startup files disabled.", ("-f", "-c")),
            ("fish", "Fish shell; configuration disabled.", ("--no-config", "-c")),
            ("dash", "Dash POSIX shell; non-interactive.", ("-c",)),
            ("ksh", "Korn shell; non-interactive.", ("-c",)),
            ("tcsh", "TENEX C shell; startup files disabled.", ("-f", "-c")),
            ("pwsh", "PowerShell (pwsh); non-interactive, no profile.", ()),
        ):
            extras = (Path("/opt/microsoft/powershell/7/pwsh"),) if name == "pwsh" else ()
            add(name, (*lookup(name), Path("/bin") / name, Path("/usr/bin") / name,
                       Path("/usr/local/bin") / name, Path("/opt/homebrew/bin") / name, *extras), desc, flags)
    return found, next(iter(found), None)


REMOTE_SHELL = Shell("sh", "/bin/sh", "Offline Linux container POSIX sh; read-only project mount.", ("-c",))
