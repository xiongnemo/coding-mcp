# Coding MCP

A cross-platform workspace connector for ordinary **ChatGPT Web Chat** and **Gemini Web Chat**. It is an independent Python MCP implementation, not a bridge to Codex or another coding agent. This is a **preview**: remote OAuth and real Docker execution need end-to-end validation on each client.

[中文部署与验收指南](README.zh-CN.md) · [Remote shell setup](REMOTE.md) · [Trusted-local SSH profiles](SSH.md) · [Tool parity and roadmap](PARITY.md) · [Security](SECURITY.md)

## One-command install + temporary HTTPS tunnel (demo)

Linux / macOS (download the script before executing):

```sh
f=$(mktemp) && curl -fsSL https://raw.githubusercontent.com/xiongnemo/coding-mcp/master/install.sh -o "$f" && sh "$f"
```

Windows PowerShell:

```powershell
$f=Join-Path $env:TEMP ('coding-mcp-install-'+[guid]::NewGuid()+'.ps1'); Invoke-WebRequest -UseBasicParsing https://raw.githubusercontent.com/xiongnemo/coding-mcp/master/install.ps1 -OutFile $f; & $f
```

Review the scripts first. The installer downloads the project to a new user-owned directory, uses installed uv or the pinned upstream uv installer, installs the locked Python dependencies, and runs the disposable demo on a free loopback port. The launcher checks for a working installed cloudflared first. On Windows, if missing, it tries installed package managers in the order Scoop → WinGet (user scope) → Chocolatey, then downloads a pinned, SHA-256-verified official release if none succeeds. Each attempt is bounded and followed by a version probe; no package manager is bootstrapped or explicit elevation requested. Running this installer opts into non-interactive package installation; WinGet uses its package/source-agreement flags. Use `uv run --locked quickstart.py --no-package-manager` to skip manager installs. The launcher creates a new random capability key, checks MCP initialization, starts a free Cloudflare Quick Tunnel, and prints the complete private HTTPS URL. Keep the terminal open. Ctrl+C stops the processes. No admin privileges or account token are required for the default demo. It never opens a real-workspace shell to the internet.

Set `CODING_MCP_REF` to a reviewed tag/commit and use the matching raw script URL to pin the source. Set `CODING_MCP_INSTALL_ROOT` to choose a user-owned installation directory. Existing repositories are not overwritten. To bring your own tunnel provider (for example a configured ngrok agent), use `uv run --locked quickstart.py --tunnel none`, preserving the origin Host; add your actual HTTPS base URL to the local `/mcp/...` path. `--key-file` optionally persists a private key across runs; default keys are new each run. `--url-file` writes the full URL to a new private file. An unattended tunnel is not a production service.

## Manual quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and use Python 3.12 (selected automatically by uv).

```sh
uv sync --locked
uv run --locked smoke.py
uv run --locked remote_smoke.py
uv run --locked server.py --web-demo
```

The last command creates a disposable fake project and prints a private capability URL. Nothing in your real workspace is exposed. It listens on loopback, not the network. For web-client compatibility, use an HTTPS development tunnel to this demo only, preserving the origin Host header:

```sh
cloudflared tunnel --url http://127.0.0.1:8765 --http-host-header 127.0.0.1:8765
```

Use its HTTPS address with the printed full MCP path. Treat the URL as a secret; a path is not account authentication. The demo lets you edit two predefined values and run fixed checks, never arbitrary commands. Stop the server and tunnel when finished.

## Execution profiles

| Profile | Authentication and workspace | Shell |
| --- | --- | --- |
| `--web-demo` | Random or configured capability path; generated fixture only | Fixed test job only |
| `--demo` | Local bearer token; generated fixture only | Fixed test job only |
| `--trusted-local-shell PATH` | Local bearer token; explicitly selected project | Detected native shells; defaults to PowerShell on Windows and `/bin/sh` on Linux/macOS; **not sandboxed; never tunnel this mode** |
| `--remote-shell --workspace PATH` | External OAuth resource server, single owner, disposable checkout | Offline Linux container, workspace mounted read-only; file tools can edit/create workspace files |

Start with `workspace_info` to check the profile, connector version, and shell. `workspace_files`, `search_text`, `read_file`, `workspace_diff` and `edit_file` support bounded project navigation and edits. Real-workspace profiles also expose `create_file` (no overwrite). `shell_exec(command, request_id, timeout_s, cwd, wait_ms)` starts a job and waits up to 5 seconds (default 1s), returning the job ID, first log page, status and exit code if finished. `shell_start` always returns the job ID immediately. `job_read(job_id, cursor, wait_ms)` returns incremental stdout/stderr, status and exit code; it optionally waits up to 5 seconds for completion. Continue from `next_cursor`, even after completion if `has_more` is true. `job_cancel` requests cancellation. A disconnected HTTP request does not stop an already started job. Commands have a configurable default timeout (120s) and maximum (900s native, 600s remote); set `--shell-default-timeout` and `--shell-max-timeout` at startup, or choose a lower per-command `timeout_s`. The remote watchdog permits up to 10 additional seconds for Docker startup/termination and cleanup may add a few seconds. Use a unique `request_id` per new job; reuse it for retries only. No interactive PTY or stdin yet.

### Select an installed shell

At startup the trusted-local profile discovers executable candidates and reports them in `workspace_info.shells` (IDs and descriptions); `workspace_info.default_shell` reports the default. No candidate is executed during discovery. The shell selector in both tools is limited to the discovered IDs, not an arbitrary executable path.

- Windows: `pwsh`, `powershell`, `cmd`, `git-bash`, `nemosh`, and `ash` when installed. Git Bash is found via Git for Windows installation layouts rather than the Windows WSL `bash.exe` alias. Scoop Nemosh stable/nightly and BusyBox ash are resolved to their actual binaries (including custom Scoop roots), prioritizing the active known shim target without launching the shim. BusyBox is invoked with the explicit `ash -c` applet. Default preference is pwsh → Windows PowerShell → cmd → Git Bash → Nemosh → ash.
- Linux/macOS: `sh`, `bash`, `zsh`, `fish`, `dash`, `ksh`, `tcsh`, `pwsh`, `ash`, and `nemosh` when present. Default is `/bin/sh` where installed.
- Remote OAuth/container mode only advertises its actual `sh`; demo exposes no shell tools.

Example: `shell_exec(command="printf hello", request_id="hello-01", shell="bash", timeout_s=30)` or `shell_exec(command="Get-Location", request_id="cwd-01", shell="pwsh")`. For Scoop shells use `shell="nemosh"` or `shell="ash"`, e.g. `shell_exec(command="printf hello", request_id="ash-01", shell="ash")`. Omit shell to preserve the default. Use the selected shell's command syntax. Switching the effective shell requires a new request ID; retrying with explicit default and identical arguments does not run twice.

Shells are invoked non-interactively without login/user profile loading where supported; the native environment remains restricted to inherited essential variables, including normal Windows user/system directory paths (not credentials or PSModulePath) (system-wide shell startup configuration may still apply). PowerShell uses encoded command arguments to preserve quoting; cmd disables AutoRun. This is not an OS sandbox and does not expose native shells through the public quickstart.

### Optional trusted-local SSH host profiles

Define named POSIX SSH host/workspace profiles using an owner-controlled JSON file outside the project, then append `--ssh-profiles PATH` to `--trusted-local-shell WORKSPACE`. The server uses the workstation’s already configured system OpenSSH client and keys, with strict pre-existing host-key verification, batch public-key authentication, no agent/port forwarding, and separately named SSH tools. Discover profiles with `ssh_profiles`, execute with `ssh_exec` or `ssh_start`, and read/cancel through the same jobs API. Remote commands run with the SSH account’s authority; the starting workspace is **not** a sandbox. Do not tunnel this mode. Demo and OAuth/Docker modes never expose the SSH tools. See [SSH.md](SSH.md) for setup, deadlines, cancellation limitations, and tests.

The authenticated remote profile requires a stable public HTTPS resource URL, external OAuth provider and locally preloaded Docker image. See [REMOTE.md](REMOTE.md). It does not offer a native Windows or macOS remote shell. Never publish an unauthenticated real-workspace service or the trusted local shell profile.

## Tests and status

The fixture and real local shell smoke tests send actual MCP HTTP requests; package-manager tests simulate Windows discovery and fallback without installing anything; SSH smoke tests use the actual loopback MCP and a synthetic OpenSSH process, not a real external host; the remote smoke tests exercise OAuth validation, metadata, tool contracts and job handling with a fake runner. `verify_docker.py` is an additional real-engine preflight. The v2.9 automated CI matrix is green on Linux, macOS and Windows. Windows native Shell execution was additionally verified on a user-owned workstation for pwsh, Windows PowerShell, CMD and Git Bash. Real OAuth/Docker and both ordinary web-chat clients still require end-to-end remote validation. An end-to-end browser test means the ordinary chat client itself connects and calls the tools, not just a schema inspector. See [changelog](CHANGELOG.md) for the current preview changes.

## License

Apache License 2.0. This repository contains the independent v2 implementation and its own test fixtures, not the original third-party connector archive.
