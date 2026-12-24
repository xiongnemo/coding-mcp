"""Single-owner OAuth resource server and an opt-in local Docker Linux runner."""
from asyncio import to_thread
import base64
import json
import hashlib
import math
import os
import re
import secrets
import shutil
import subprocess
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from starlette.responses import JSONResponse

SCOPE = "workspace:execute"


def https(value):
    p = urlsplit(value)
    if not (p.scheme == "https" and p.hostname and not p.username and not p.password
            and not p.query and not p.fragment and re.fullmatch(r"https://[^\s\"\\]+", value)):
        raise ValueError("OAuth endpoints must be absolute HTTPS URLs without credentials or a query")
    return p


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class OAuth:
    def __init__(self, resource, issuer, introspection, client_id, client_secret, subject):
        origin = https(resource)
        if origin.path != "/mcp":
            raise ValueError("CODING_MCP_PUBLIC_URL must end in /mcp")
        https(issuer)
        https(introspection)
        if not all((client_id, client_secret, subject)) or not all(
                re.fullmatch(r"[!-~]{1,512}", value) for value in (client_id, client_secret)):
            raise ValueError("set introspection client credentials and the allowed owner subject")
        self.resource, self.issuer, self.url, self.owner = resource, issuer, introspection, subject
        self.metadata_path = "/.well-known/oauth-protected-resource/mcp"
        self.metadata_url = f"https://{origin.netloc}{self.metadata_path}"
        self.client_auth = base64.b64encode(
            (urlencode({"": client_id})[1:] + ":" + urlencode({"": client_secret})[1:]).encode()
        ).decode()

    @classmethod
    def from_env(cls):
        return cls(*(os.environ.get("CODING_MCP_" + key, "") for key in (
            "PUBLIC_URL", "OAUTH_ISSUER", "INTROSPECTION_URL",
            "INTROSPECTION_ID", "INTROSPECTION_SECRET", "OWNER_SUB",
        )))

    def matches(self, info):
        if not isinstance(info, dict) or info.get("active") is not True:
            return False
        aud = info.get("aud")
        if isinstance(aud, str):
            aud = [aud]
        exp, nbf = info.get("exp"), info.get("nbf", 0)
        return (
            info.get("iss") == self.issuer and info.get("sub") == self.owner
            and isinstance(aud, list) and self.resource in aud
            and isinstance(info.get("scope"), str) and SCOPE in info["scope"].split()
            and type(exp) in (int, float) and math.isfinite(exp) and exp > time.time()
            and type(nbf) in (int, float) and math.isfinite(nbf) and nbf <= time.time()
        )

    def verify(self, token):
        if not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,8192}=*", token) or len(token) > 8192:
            return False
        data = urlencode({"token": token, "token_type_hint": "access_token"}).encode()
        req = Request(self.url, data, {
            "Authorization": "Basic " + self.client_auth,
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        })
        try:
            with build_opener(NoRedirect()).open(req, timeout=4) as response:
                raw = response.read(65537)
            return len(raw) <= 65536 and self.matches(json.loads(raw))
        except (OSError, ValueError, OverflowError):
            return False  # No unauthenticated fallback if the issuer fails.

    def metadata(self):
        return {"resource": self.resource, "authorization_servers": [self.issuer],
                "scopes_supported": [SCOPE], "bearer_methods_supported": ["header"]}


class RemoteAuth:
    def __init__(self, app, oauth):
        self.app, self.oauth = app, oauth

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("raw_path") or scope["path"].encode("utf-8")
        if path in (self.oauth.metadata_path.encode(), b"/.well-known/oauth-protected-resource"):
            if scope["method"] == "GET":
                return await JSONResponse(self.oauth.metadata())(scope, receive, send)
            return await JSONResponse({"error": "method not allowed"}, 405)(scope, receive, send)
        if path != b"/mcp":
            return await JSONResponse({"error": "not found"}, 404)(scope, receive, send)
        headers = [v for k, v in scope["headers"] if k == b"authorization"]
        token = headers[0][7:].decode("ascii", "ignore") if len(headers) == 1 and headers[0].startswith(b"Bearer ") else ""
        if token and headers[0] == ("Bearer " + token).encode("ascii") and await to_thread(self.oauth.verify, token):
            return await self.app(scope, receive, send)
        challenge = f'Bearer resource_metadata="{self.oauth.metadata_url}", scope="{SCOPE}"'
        return await JSONResponse({"error": "unauthorized"}, 401, headers={
            "WWW-Authenticate": challenge, "Cache-Control": "no-store",
        })(scope, receive, send)


class DockerRunner:
    def __init__(self, root, image):
        self.root = root
        self.binary = shutil.which("docker")
        if not self.binary or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,250}", image):
            raise ValueError("install Docker with a local engine and specify --remote-image")
        if any(c in str(root) for c in ',\"\r\n'):
            raise ValueError("the mounted workspace path cannot contain a comma, quote, or newline")
        host = os.environ.get("CODING_MCP_DOCKER_HOST")
        if host is None:
            host = "npipe:////./pipe/docker_engine" if os.name == "nt" else "unix:///var/run/docker.sock"
        if not re.fullmatch(r"(?:unix:///[^\r\n]+|npipe:////\./pipe/[A-Za-z0-9_.-]+)", host):
            raise ValueError("Docker must use a local Unix socket or Windows named pipe")
        self.env = {k: v for k, v in os.environ.items()
                    if k.upper() in {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP"}}
        self.salt = secrets.token_hex(6)
        self.base = [self.binary, "--host", host]
        try:
            engine = subprocess.run([*self.base, "info", "--format", "{{.OSType}}"],
                                    env=self.env, capture_output=True, check=True, timeout=8, text=True)
            pinned = subprocess.run([*self.base, "image", "inspect", "--format", "{{.Id}} {{.Os}}", image],
                                    env=self.env, capture_output=True, check=True, timeout=8, text=True)
        except (OSError, subprocess.SubprocessError):
            raise ValueError("cannot access the local Docker engine or inspect the preloaded image") from None
        match = re.fullmatch(r"(sha256:[0-9a-f]{64}) linux", pinned.stdout.strip())
        if engine.stdout.strip() != "linux" or not match:
            raise ValueError("the engine and preloaded image must run Linux containers")
        self.image = match.group(1)
        uid = os.getuid() if os.name == "posix" else 1000
        gid = os.getgid() if os.name == "posix" else 1000
        self.user = f"{uid}:{gid}"

    def prepare(self, command, request_id, timeout, relative_cwd):
        name = "coding-mcp-" + self.salt + "-" + hashlib.sha256(request_id.encode()).hexdigest()[:20]
        container_cwd = "/workspace" + ("/" + relative_cwd if relative_cwd else "")
        argv = [*self.base, "run", "--rm", "--name", name, "--pull=never",
                "--network=none", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--pids-limit=128", "--memory=768m",
                "--cpus=1", "--user", self.user, "--init",
                "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=67108864",
                "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1",
                "--mount", f"type=bind,src={self.root},dst=/workspace,readonly,bind-recursive=disabled",
                "--workdir", container_cwd, "--entrypoint", "/usr/bin/timeout", self.image,
                "--kill-after=2s", f"{timeout}s", "/bin/sh", "-c", command]

        def cleanup():
            try:
                subprocess.run([*self.base, "rm", "-f", name], env=self.env, timeout=5,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                pass
        return argv, cleanup
