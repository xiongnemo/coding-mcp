# Authenticated remote shell preview

This profile runs a real Linux shell in a short-lived container on the computer you connect. On Windows and macOS this is the Linux container backend, not native PowerShell or macOS zsh. The existing `--trusted-local-shell PATH` is a separate, loopback testing mode and must not be published.

## Preconditions

- Docker Engine/Desktop with Linux containers, accessible to the non-admin account running this connector. Preload your trusted image (default `python:3.12-slim`); the connector will not pull it on behalf of the model. The image must have `/bin/sh` and GNU `/usr/bin/timeout`.
- A **separate disposable checkout** with no credentials, sensitive files, or mounts. OAuth-authorized clients can read files and explicitly edit existing UTF-8 files via MCP, and shell commands can read everything in the checkout mounted inside the container. Shell writes are restricted to ephemeral storage such as `/tmp`. On Linux prefer rootless Docker or an isolated VM; Docker is not a substitute for a trusted workspace and user consent.
- A stable public HTTPS hostname forwarding to `127.0.0.1:8765` with the origin Host set to `127.0.0.1:8765`. Route both `/mcp` and `/.well-known/oauth-protected-resource` (and its `/mcp` subpath). Do not reuse a transient domain for a registered resource.
- An external OAuth authorization server. This is an OAuth **resource server**, not an authorization server. Your issuer should support authorization code with PKCE, the registrations needed by your two clients, and RFC 7662 introspection. Configure its token mapping so introspection includes `active`, `iss`, `sub`, `aud`, `scope` and `exp`. Audience must include the exact MCP URL below; scope must include `workspace:execute`. The connector accepts only one configured owner subject. ChatGPT and Gemini should use separate OAuth client registrations; the connector's introspection credentials are a third identity, **never entered in Web Chat**.

## Start (PowerShell)

```powershell
$env:CODING_MCP_PUBLIC_URL = "https://connector.example.com/mcp"
$env:CODING_MCP_OAUTH_ISSUER = "https://login.example.com/realms/nemo"
$env:CODING_MCP_INTROSPECTION_URL = "https://login.example.com/realms/nemo/<introspection-endpoint>"
$env:CODING_MCP_INTROSPECTION_ID = "<server introspection client id>"
# Set CODING_MCP_INTROSPECTION_SECRET securely in the server environment.
$env:CODING_MCP_OWNER_SUB = "<exact subject issued to your account>"
uv run --locked server.py --remote-shell --workspace "D:\repos\disposable-checkout"
```

These are example URLs; use the actual introspection endpoint from your provider and check that client metadata discovery works. The local Docker socket defaults to the usual engine Unix socket or Windows named pipe. If your Linux/macOS Docker socket is elsewhere, set `CODING_MCP_DOCKER_HOST` explicitly to its local `unix:///...` path. TCP Docker daemons are not accepted.

Before adding a chat, verify a POST on the public `/mcp` without a token returns 401 plus a resource metadata URL. Its metadata must point at your issuer. On the ChatGPT or Gemini connection screen use the exact public HTTPS MCP endpoint and configure OAuth client credentials as required (do **not** choose No authentication). Add or refresh the connector, then in ordinary Chat begin with `workspace_info` and check that it reports `remote-container`.

For a project containing Python unittest tests, try:

> Call shell_start once with command="python -m unittest discover -s tests", cwd omitted, and request_id="remote-unittest-01". Return the job ID.

The remote shell list contains only `sh` (Linux container); the optional shell selector may be omitted or set to `"sh"`. It never lists native host shells. For short commands, use `shell_exec` instead, with the same command arguments and `wait_ms=1000` (maximum 5000). It returns a job ID and first log page immediately after that bounded wait. Then `job_read(job_id=..., cursor=next_cursor)` (or cursor=0 after shell_start) until it returns a terminal status and `has_more=false`. Per-command timeout defaults to 120s, configurable with startup flags `--shell-default-timeout` and `--shell-max-timeout` (hard cap 600s remote); a Docker watchdog and cleanup add bounded overhead. If repeating the same start due to a timeout, preserve request_id. Use a new ID after a confirmed command completes. No stdin in this preview.

The container starts non-root with no external network, no Docker socket or home mount, a read-only image, dropped capabilities, resource limits, a single non-recursive project mount, GNU timeout and attempted cleanup on completion. A trusted image must be configured by the local operator. This is not yet a native Windows remote terminal or a full desktop connector. For an isolated project that need build outputs, use /tmp or prepare an image that directs build output there. Server logs do not include remote file contents, commands, tokens or result bodies.

## Checks

`uv run --locked remote_smoke.py` exercises auth and the MCP job protocol with a mocked issuer/runner (no live Docker or IdP needed). Test the real local Docker configuration before enabling the HTTPS route with `uv run --locked verify_docker.py`; it uses a newly generated temporary directory and does not expose a service. Live OAuth in both web accounts and native Windows remote execution are not claimed by this preview.

References: [MCP authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization), [Google OAuth implementation guide](https://developers.google.com/connected-apps/mcp/oauth), [Docker run options](https://docs.docker.com/reference/cli/docker/container/run).
