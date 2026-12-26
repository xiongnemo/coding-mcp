# Trusted-local SSH profiles (preview)

This optional feature lets a locally connected MCP client schedule commands on explicitly selected, already authorized POSIX SSH hosts via the workstation. It uses the operating system's OpenSSH client (Windows, macOS or Linux), rather than implementing SSH or transmitting a password through MCP.

**The trusted-local server is only for a trusted local client using an unforwarded loopback listener and a bearer token. Never tunnel it to the internet, even behind a bearer token.** Neither the disposable web demo, its public quickstart, nor the OAuth isolated container mode advertises or executes these tools. A normal web Chat cannot access loopback by itself; this feature does not convert the preview into a publicly accessible native shell.

## Setup by the workstation owner

1. Provision a dedicated remote account with only the permissions you intend the local client to exercise. In the OS user's existing `~/.ssh/config` (on Windows: user profile `.ssh\config`), define a host alias, remote user, and identity as you normally would. Establish the **known, verified host key** beforehand. The connector will not accept an unknown or changed host key, prompt for passwords, or forward your agent. Use a directly reachable target from the workstation; proxy commands and jump hosts are intentionally disabled in this preview.
2. Check directly using your own shell that this exact alias supports unattended public-key authentication with strict host-key checking and that the remote target has a POSIX-compatible login shell, `/bin/sh` and compatible `timeout -k` (e.g. GNU coreutils or suitable BusyBox). For example, with your own authorized test host and known host key, you can run `ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ForwardAgent=no -o ProxyCommand=none -o ProxyJump=none my-ssh-alias 'command -v timeout && test -x /bin/sh'`. Do not pass your passwords or private keys to MCP.
3. Save an owner-controlled UTF-8 JSON file **outside the exposed local workspace** with one to sixteen named profiles:

    ```json
    {
      "lab-nas": {
        "host": "my-ssh-alias",
        "workspace": "/volume1/projects"
      },
      "lab-build": {
        "host": "my-build-alias",
        "workspace": "/home/build/checkout"
      }
    }
    ```

    The keys are profile names (1–32 ASCII letters/digits/underscores/hyphens, start with a letter/digit). Each profile contains only `host` (ASCII alias, no user@host, options, or credentials) and a canonical absolute POSIX `workspace` (not `/`, no parent or dot components, no trailing slash). The real file contains useful connection metadata, so store it under your user profile, not in Git. On POSIX it must be owned by the current user and not writable by other users/groups; `chmod 600` is recommended. On Windows use a private owner-controlled directory/ACL as with existing SSH configuration. Configure the actual username/port/keys with OpenSSH, not here.

4. In a private local terminal, set the already-required random `CODING_MCP_TOKEN` and start:

    Linux/macOS:

    ```sh
    uv run --locked server.py --trusted-local-shell /path/to/local-project --ssh-profiles "$HOME/.config/coding-mcp/ssh-profiles.json"
    ```

    Windows PowerShell:

    ```powershell
    uv run --locked server.py --trusted-local-shell 'D:\Projects\project' --ssh-profiles "$HOME\.ssh\coding-mcp-profiles.json"
    ```

    Use the existing bearer-protected `http://127.0.0.1:8765/mcp` endpoint from the local client. The server loads the profile file at startup, so restart only when you deliberately change the configured profiles. The connector never probes targets or reads SSH keys at startup. Updating an existing connector/tunnel is not part of setup. The listener rejects common proxy/tunnel headers when SSH profiles are enabled, as defense in depth only; this is not a guarantee against a deliberately configured proxy that strips headers.

## Tools

- `workspace_info`: `ssh_enabled`, profile count and SSH cancellation scope.
- `ssh_profiles()`: names, host aliases, starting workspaces and capability/timeout notes. Does not connect to hosts.
- `ssh_exec(profile="lab-nas", command="pwd", request_id="ssh-pwd-01", timeout_s=30, wait_ms=1000)`: start a noninteractive SSH command, wait briefly (up to 5 seconds) for first output, and return job ID.
- `ssh_start(profile="lab-build", command="ls -la", request_id="ssh-list-01", cwd="src", timeout_s=30)`: asynchronous alternative. Optional `cwd` is relative to the configured remote starting directory; no local path is sent.
- Use existing `job_read` with the job ID and successive cursors to obtain stdout, stderr and terminal status. Use `job_cancel` to close the local SSH process/session. Distinct jobs require new request IDs; identical request/profile/command/cwd/timeout are deduplicated across the SSH tools. Changing profile or reusing this ID for a native shell is rejected.

These tools are independent of `shell_exec`/`shell_start` (which still run locally); `read_file`, `edit_file` and other file tools still operate on the selected **local** workspace. To operate on a remote file, use a remote command explicitly through the SSH tools; there is no SSH upload/download/sync tool in this preview.

## What the boundary does and does not mean

The selected SSH profile is a convenience, not a remote privilege or filesystem sandbox. The owner opts into the entire authority of the selected remote account. A remote command can change directories, use networking, write files or start programs that its account permits, so the account itself is the security boundary. Never configure a root or privileged administrator host. The existing native shell already has the local account's authority, and this feature does not restrict its separate network access.

The connector resolves the local OpenSSH executable once. It invokes it without a local shell, using validated aliases and a fully quoted remote POSIX command. It uses batch public-key authentication, requires a previously trusted host key, suppresses interactive stdin/TTY/password prompts, disables forwarded agents/X11/ports, and avoids shared control sockets. Existing owner-controlled OpenSSH configuration for the destination hostname, port, user and identity still applies. ProxyCommand and ProxyJump are disabled for a direct target and to avoid inheriting an indirect hop’s authentication or host-key policy. Owner-controlled OpenSSH configuration itself must be trusted. Local SSH agent authentication is supported; the agent itself is not forwarded. The account's own SSH key files remain local. The server's MCP token and unrelated environment credentials are not supplied to the SSH child process.

The configured timeout (default 120s, max 900s for trusted local) wraps the foreground remote command in `timeout -k 2` and also applies a local SSH process deadline with at most 10s connection/cleanup allowance. The wrapper fails if the remote timeout binary is missing/incompatible or the workspace cannot be entered. Exit 124 is reported as timed_out; a forced kill may yield exit 137 instead. A command may itself return these exit codes. Connection failures usually exit 255. Cancellation and the local watchdog terminate the local SSH process tree/session. Remote foreground execution is deadline-wrapped, but remote daemonized/detached children, host failures or deliberate evasion may survive; a cancelled job is not proof all remote processes stopped. There is no authenticated remote process supervisor.

## Tests

```sh
uv run --locked ssh_smoke.py
```

The offline synthetic client verifies emitted SSH argv/options, authentication and mode gates, stdout/stderr, timeout statuses, cancellation, request-ID reuse/conflicts and cross-platform local process handling over the actual MCP HTTP entry point. A POSIX fixture additionally executes the generated quoted command locally in a disposable directory, not over SSH. No real target, key, SSH session or live remote account is involved. Real SSH client/remote operating systems and ordinary web-chat integration require independent explicitly authorized validation.
