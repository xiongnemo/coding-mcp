"""Explicit trusted-local SSH profiles. Never a remote sandbox or a tunnel backend."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat


MAX_PROFILE_FILE = 16384
MAX_PROFILES = 16
PROFILE_ID = r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}"
HOST_ALIAS = r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"
# All options precede the validated host alias. Do not permit MCP callers to
# supply arbitrary destinations, option switches, credentials, or tty/stdin.
SSH_OPTIONS = (
    "-T", "-n",
    "-o", "BatchMode=yes",
    "-o", "StrictHostKeyChecking=yes",
    "-o", "UpdateHostKeys=no",
    "-o", "PreferredAuthentications=publickey",
    "-o", "PasswordAuthentication=no",
    "-o", "KbdInteractiveAuthentication=no",
    "-o", "NumberOfPasswordPrompts=0",
    "-o", "ForwardAgent=no",
    "-o", "ForwardX11=no",
    "-o", "ClearAllForwardings=yes",
    "-o", "PermitLocalCommand=no",
    "-o", "ProxyCommand=none",
    "-o", "ProxyJump=none",
    "-o", "ControlMaster=no",
    "-o", "ControlPath=none",
    "-o", "ControlPersist=no",
    "-o", "RemoteCommand=none",
    "-o", "ConnectTimeout=8",
    "-o", "ConnectionAttempts=1",
)


def _path_parts(path, absolute):
    if not isinstance(path, str) or not path or len(path) > 512:
        raise ValueError("SSH paths must be nonempty strings of at most 512 characters")
    if path.startswith("/") != absolute or any(ord(c) < 32 or ord(c) == 127 for c in path):
        raise ValueError("SSH workspace must be an absolute POSIX path; cwd must be relative")
    parts = path[1:].split("/") if absolute else path.split("/")
    if any(part in ("", ".", "..") or "\\" in part for part in parts):
        raise ValueError("SSH paths may not contain empty, dot, parent or backslash components")
    return parts


@dataclass(frozen=True)
class SshProfile:
    name: str
    host: str
    workspace: str

    def __post_init__(self):
        if not isinstance(self.name, str) or not re.fullmatch(PROFILE_ID, self.name):
            raise ValueError("invalid SSH profile name")
        if not isinstance(self.host, str) or not re.fullmatch(HOST_ALIAS, self.host):
            raise ValueError("SSH host must be an OpenSSH Host alias (not user@host or options)")
        _path_parts(self.workspace, absolute=True)

    def public(self):
        return {"name": self.name, "host": self.host, "workspace": self.workspace,
                "shell": "POSIX /bin/sh", "sandboxed": False}


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate keys in SSH profiles")
        result[key] = value
    return result


def read_profiles(path, root):
    path = Path(path)
    try:
        meta = path.lstat()
        if (not stat.S_ISREG(meta.st_mode)
                or getattr(meta, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
            raise ValueError("SSH profiles must be a regular owner-controlled file, not a link")
        if os.name != "nt" and (meta.st_uid != os.getuid() or meta.st_mode & 0o022):
            raise ValueError("SSH profiles must be owner-owned and not group/other writable")
        location = path.resolve()
        if location == root or root in location.parents:
            raise ValueError("store SSH profiles outside the exposed local workspace")
        with path.open("rb") as f:
            raw = f.read(MAX_PROFILE_FILE + 1)
        if len(raw) > MAX_PROFILE_FILE:
            raise ValueError("SSH profiles file exceeds 16 KiB")
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
    except (OSError, UnicodeError, RecursionError, json.JSONDecodeError):
        raise ValueError("could not read SSH profiles as a UTF-8 JSON object") from None
    if not isinstance(data, dict) or not 1 <= len(data) <= MAX_PROFILES:
        raise ValueError("SSH profiles must be a JSON object containing 1-16 named profiles")
    profiles = {}
    for name, fields in data.items():
        if not isinstance(fields, dict) or set(fields) != {"host", "workspace"}:
            raise ValueError("every SSH profile must contain exactly host and workspace")
        profiles[name] = SshProfile(name=name, **fields)
    return profiles


def find_ssh():
    """Resolve once at startup; do not execute a probe or read any SSH key."""
    candidates = []
    if os.name == "nt":
        systemroot = os.environ.get("SystemRoot")
        if systemroot:
            candidates.extend(str(Path(systemroot) / folder / "OpenSSH" / "ssh.exe")
                              for folder in ("Sysnative", "System32"))
    candidates.append(shutil.which("ssh.exe" if os.name == "nt" else "ssh"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return [str(Path(candidate).resolve())]
    raise ValueError("install the system OpenSSH client before enabling SSH profiles")


class SshProfiles:
    def __init__(self, profiles, env):
        self.profiles = dict(profiles)
        self.base = find_ssh()
        self.env = dict(env)
        # Allow use of the local user's existing SSH agent socket (not agent
        # forwarding). Do not copy any other host environment credentials.
        if os.environ.get("SSH_AUTH_SOCK"):
            self.env["SSH_AUTH_SOCK"] = os.environ["SSH_AUTH_SOCK"]

    @classmethod
    def from_file(cls, path, root, env):
        return cls(read_profiles(path, root), env)

    def public(self):
        return [p.public() for p in self.profiles.values()]

    def prepare(self, name, command, cwd, timeout):
        if name not in self.profiles:
            raise ValueError("unknown SSH profile; consult ssh_profiles")
        if "\x00" in command:
            raise ValueError("command must not contain a NUL character")
        if type(timeout) is not int or not 1 <= timeout <= 900:
            raise ValueError("invalid SSH timeout")
        profile = self.profiles[name]
        directory = profile.workspace
        if cwd is not None:
            directory += "/" + "/".join(_path_parts(cwd, absolute=False))
        # OpenSSH constructs a remote shell command, not a remote argv. Keep
        # the owner-configured path and entire requested script shell-quoted.
        # The remote host must offer a compatible timeout command, otherwise
        # this fails rather than launching an unbounded command.
        script = "cd " + shlex.quote(directory) + " || exit 1\n" + command
        remote_command = f"exec timeout -k 2 {timeout} /bin/sh -c " + shlex.quote(script)
        return [*self.base, *SSH_OPTIONS, profile.host, remote_command]
