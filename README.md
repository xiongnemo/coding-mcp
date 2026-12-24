# Coding MCP

A cross-platform workspace connector for ordinary **ChatGPT Web Chat** and **Gemini Web Chat**. It is an independent Python MCP implementation, not a bridge to Codex or another coding agent. This is a **preview**: remote OAuth and real Docker execution need end-to-end validation on each client.

[中文部署与验收指南](README.zh-CN.md) · [Remote shell setup](REMOTE.md) · [Tool parity and roadmap](PARITY.md) · [Security](SECURITY.md)

## Quick start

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
| `--trusted-local-shell PATH` | Local bearer token; explicitly selected project | Native PowerShell on Windows, `/bin/sh` on Linux/macOS; **not sandboxed; never tunnel this mode** |
| `--remote-shell --workspace PATH` | External OAuth resource server, single owner, disposable checkout | Offline Linux container, workspace mounted read-only; file tools can edit/create workspace files |

Start with `workspace_info` to check the profile, connector version, and shell. `workspace_files`, `search_text`, `read_file`, `workspace_diff` and `edit_file` support bounded project navigation and edits. Real-workspace profiles also expose `create_file` (no overwrite). `shell_start` launches a background job, while `job_read` returns incremental stdout/stderr, status and exit code. Use a unique `request_id` per new job; reuse it for retries only. No interactive PTY or stdin yet.

The authenticated remote profile requires a stable public HTTPS resource URL, external OAuth provider and locally preloaded Docker image. See [REMOTE.md](REMOTE.md). It does not offer a native Windows or macOS remote shell. Never publish an unauthenticated real-workspace service or the trusted local shell profile.

## Tests and status

The fixture and real local shell smoke tests send actual MCP HTTP requests; the remote smoke tests exercise OAuth validation, metadata, tool contracts and job handling with a fake runner. `verify_docker.py` is an additional real-engine preflight. CI is configured for Linux, macOS and Windows. An end-to-end browser test means the ordinary chat client itself connects and calls the tools, not just a schema inspector. See [changelog](CHANGELOG.md) for the current preview changes.

## License

Apache License 2.0. This repository contains the independent v2 implementation and its own test fixtures, not the original third-party connector archive.
