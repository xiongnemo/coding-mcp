# Changelog

## 0.2.11 (preview)

- Opt-in, named SSH host/workspace profiles for bearer-token loopback trusted native mode only. Reuse the system OpenSSH configuration and unattended public-key authentication with strict host-key checks and disabled forwarding.
- Expose `ssh_profiles`, `ssh_exec` and `ssh_start` with constrained profile selectors and shared job logs, request-ID deduplication, timeout and cancellation. POSIX targets must support `timeout -k`; cancellation closes the local SSH session and is not a remote process-tree guarantee. Do not tunnel trusted-local mode or treat remote workdir as a sandbox.
- Cross-platform synthetic SSH HTTP fixtures, mode isolation and proxy header checks; no real target or keys accessed. Live SSH/remote web-client integration still requires validation.

## 0.2.10 (preview)

- Detect Scoop-installed Nemosh (stable or nightly) and BusyBox ash on Windows, including custom Scoop roots; resolve known shim targets to direct binaries and preserve shell selection/timeout/cancellation semantics.
- Discover named ash and Nemosh executables on POSIX when installed; no new remote-shell capability.

## 0.2.9 (preview)

- Detect known installed native shells at server startup on Windows/Linux/macOS. Report shell descriptions/default in workspace_info; both shell tools have a constrained selector.
- Windows PowerShell, pwsh, cmd and Git for Windows Bash (not WSL aliases); POSIX sh/bash/zsh/fish/dash/ksh/tcsh and pwsh when available. Preserve default and per-job timeout behavior, and include effective shell in request idempotency.
- PowerShell command encoding and cmd raw argument handling; keep Windows Job Object lifecycle. Remote OAuth/container mode only advertises sh; demo has none. Add mocked detection and real per-shell MCP smoke coverage.

## 0.2.8 (preview)

- Windows Quickstart: existing executable discovery and version checks; installed Scoop → user-scoped WinGet → Chocolatey; bounded attempts and validated pinned-release fallback. Optional package-manager opt-out.
- Bounded hybrid `shell_exec` with shared idempotent jobs, configurable default/max timeout, optional bounded `job_read` wait, and explicit output/cancellation status. Native shell remains loopback + bearer; remote shell stays OAuth + isolated container.
- Regression and mocked package-manager tests in the existing Linux/macOS/Windows CI matrix.

## 0.2.7 (preview)

- Added one-command demo installer for Windows, Linux and macOS; random key, free loopback port, verified cloudflared download, temporary HTTPS tunnel and automatic cleanup.
- Added local MCP quickstart preflight to CI.
- Demo checks now use a fixed Python worker rather than invoking PowerShell on Windows, avoiding CI shell startup latency. No user-supplied code is evaluated.

## 0.2.6 (preview)

- First public preview of the independent v2 implementation, Apache-2.0.
- `workspace_info` exposes the connector version.
- `create_file` creates new UTF-8 files in an existing workspace directory; no overwrites; available only in real-workspace profiles. `edit_file` accepts empty replacement text.
- File tools refuse symlink and Windows reparse-point components, including aliases to hidden or denied paths. This is not a sandbox against concurrent changes by a local process with OS access.
- Background job manager waits for bounded cleanup during graceful service shutdown.
- Windows job worker avoids the venv executable redirector; smoke tests verify CRLF preservation and bound test-server cleanup.
- CI setup-uv uses its checksum-pinned latest-known version.
- Expanded integration tests for file creation, empty text, overwrite rejection, and denied paths. Existing read/write/demo/job and OAuth smoke tests retained.

Limitations: shell is non-interactive; remote mode runs an offline Linux container, not a native Windows/macOS remote shell. Live OAuth and Docker in the ordinary Web Chat clients remain to be validated.
