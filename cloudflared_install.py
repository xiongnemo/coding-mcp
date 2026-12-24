"""Find a working cloudflared, then try existing Windows package managers.

No package-manager bootstrap or explicit elevation. The caller supplies the
verified upstream-release fallback. All package names/arguments are static.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

PROBE_TIMEOUT = 8
INSTALL_TIMEOUT = 180
VERSION_PATTERN = re.compile(r"\bcloudflared\s+version\s+\S+", re.I)


def _registry_path():
    """PATH written after this process started (read only, never modify it)."""
    if os.name != "nt":
        return []
    import winreg
    extra = []
    for hive, key in ((winreg.HKEY_CURRENT_USER, "Environment"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        try:
            with winreg.OpenKey(hive, key) as reg:
                raw, _ = winreg.QueryValueEx(reg, "Path")
            if isinstance(raw, str):
                extra.extend(winreg.ExpandEnvironmentStrings(raw).split(os.pathsep))
        except OSError:
            pass
    return extra


def search_directories(windows=False, env=None):
    """Respect inherited PATH first; then known Windows shim/link directories."""
    env = os.environ if env is None else env
    directories = env.get("PATH", "").split(os.pathsep)
    if windows:
        directories.extend(_registry_path())
        home = env.get("USERPROFILE")
        local = env.get("LOCALAPPDATA")
        system = env.get("ProgramData") or env.get("PROGRAMDATA")
        roots = [env.get("SCOOP"), str(Path(home) / "scoop") if home else None,
                 env.get("SCOOP_GLOBAL"), str(Path(system) / "scoop") if system else None]
        for root in roots:
            if root:
                directories.extend((str(Path(root) / "shims"),
                                    str(Path(root) / "apps" / "cloudflared" / "current")))
        if local:
            directories.extend(str(Path(local) / name) for name in (
                "Microsoft/WindowsApps", "Microsoft/WinGet/Links", "Programs/cloudflared"))
        for root in (env.get("ChocolateyInstall"), str(Path(system) / "chocolatey") if system else None):
            if root:
                directories.append(str(Path(root) / "bin"))
        for key in ("ProgramFiles", "ProgramFiles(x86)", "PROGRAMFILES", "PROGRAMFILES(X86)"):
            if env.get(key):
                directories.append(str(Path(env[key]) / "cloudflared"))
    # Ignore empty/relative PATH entries: don't run a candidate from the current
    # checkout just because a tool name matches.
    return tuple(dict.fromkeys(p for p in (os.path.expandvars(d.strip('"')) for d in directories)
                               if p and os.path.isabs(p)))


def executable_candidates(names, directories):
    """Yield every match, so one broken shim doesn't mask a later good one."""
    seen = set()
    for directory in directories:
        for name in names:
            candidate = shutil.which(str(Path(directory) / name), path=directory)
            if candidate and os.path.normcase(candidate) not in seen:
                seen.add(os.path.normcase(candidate))
                yield candidate


def _run(argv, timeout):
    # On Windows the helper owns a kill-on-close Job Object. A timed-out package
    # manager cannot leave ordinary descendants running in our background job.
    if os.name == "nt":
        argv = [getattr(sys, "_base_executable", sys.executable), "-I",
                str(Path(__file__).with_name("win_job.py").resolve()), *argv]
    # Keep command diagnostics in the invoking terminal, but no stdin prompt or
    # elevation request of our own; subprocess never uses shell=True.
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, errors="replace", timeout=timeout, check=False)


def verified(candidate, run=_run):
    try:
        result = run([candidate, "--version"], PROBE_TIMEOUT)
        return result.returncode == 0 and bool(VERSION_PATTERN.search(result.stdout + "\n" + result.stderr))
    except (OSError, subprocess.SubprocessError):
        return False


def find_cloudflared(windows=False, *, directories=None, run=_run):
    names = ("cloudflared.exe", "cloudflared") if windows else ("cloudflared",)
    for candidate in executable_candidates(names, search_directories(windows) if directories is None else directories):
        if verified(candidate, run):
            return candidate
    return None


def manager_commands(directories):
    """Scoop → WinGet (user scope) → Chocolatey; no global Scoop install."""
    scoop = next(executable_candidates(("scoop.cmd", "scoop.exe", "scoop"), directories), None)
    if scoop:
        yield "Scoop", [scoop, "install", "cloudflared"]
    else:
        # Some installations only expose a PowerShell shim. Follow the local
        # execution policy (do not bypass it).
        scoop_ps = next((str(Path(d) / "scoop.ps1") for d in directories
                         if (Path(d) / "scoop.ps1").is_file()), None)
        powershell = next(executable_candidates(("pwsh.exe", "powershell.exe"), directories), None)
        if scoop_ps and powershell:
            yield "Scoop", [powershell, "-NoProfile", "-NonInteractive", "-File", scoop_ps,
                            "install", "cloudflared"]
    winget = next(executable_candidates(("winget.exe", "winget"), directories), None)
    if winget:
        yield "WinGet", [winget, "install", "--id", "Cloudflare.cloudflared", "--exact", "--source", "winget",
                         "--scope", "user", "--silent", "--disable-interactivity", "--accept-package-agreements",
                         "--accept-source-agreements"]
    choco = next(executable_candidates(("choco.exe", "choco"), directories), None)
    if choco:
        # Chocolatey may need permissions unavailable to the current user. It
        # fails on that account; we do not launch an elevated process ourselves.
        yield "Chocolatey", [choco, "install", "cloudflared", "--yes", "--no-progress", "--execution-timeout=150"]


def locate_or_install(*, windows=False, use_package_managers=True, run=_run,
                      directories=None, report=print):
    """Return a validated binary, or None for the official download fallback.

    `directories`/`run` are injectable for tests, so no actual installations
    occur in CI. The user may opt out of package managers entirely.
    """
    refresh = (lambda: search_directories(windows)) if directories is None else directories
    found = find_cloudflared(windows, directories=refresh(), run=run)
    if found or not windows or not use_package_managers:
        return found
    for name, argv in manager_commands(refresh()):
        report(f"cloudflared missing; trying {name} (up to {INSTALL_TIMEOUT}s)...", flush=True)
        try:
            result = run(argv, INSTALL_TIMEOUT)
            report(f"{name} exited {result.returncode}; checking for a usable cloudflared...", flush=True)
        except (OSError, subprocess.SubprocessError):
            report(f"{name} unavailable, failed or timed out; checking before fallback...", flush=True)
        # An installer may return a reboot-needed or nonzero status after placing
        # the executable. Trust an actual version probe rather than its exit code.
        found = find_cloudflared(windows, directories=refresh(), run=run)
        if found:
            return found
    return None
