# Coding MCP

**Connect web AI assistants to your computer.**

An independent, cross-platform [Model Context Protocol](https://modelcontextprotocol.io/) server for ordinary ChatGPT and Gemini web chat, without going through Codex or another coding agent.

[![Preview](https://img.shields.io/badge/version-0.2.11%20preview-blue)](CHANGELOG.md)
[![CI](https://github.com/xiongnemo/coding-mcp/actions/workflows/smoke.yml/badge.svg?branch=master)](https://github.com/xiongnemo/coding-mcp/actions/workflows/smoke.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[中文文档](README.zh-CN.md) · [Setup guide](GUIDE.md) · [Changelog](CHANGELOG.md)

## Quick start

Try the **disposable demo**: one command installs the connector, generates a private URL and starts a temporary Cloudflare HTTPS tunnel.

**Linux / macOS**

```sh
f=$(mktemp) && curl -fsSL https://raw.githubusercontent.com/xiongnemo/coding-mcp/master/install.sh -o "$f" && sh "$f"
```

**Windows (PowerShell)**

```powershell
$f=Join-Path $env:TEMP ('coding-mcp-install-'+[guid]::NewGuid()+'.ps1'); Invoke-WebRequest -UseBasicParsing https://raw.githubusercontent.com/xiongnemo/coding-mcp/master/install.ps1 -OutFile $f; & $f
```

Review the installer first. Add the printed HTTPS URL to a compatible MCP client. Keep the terminal open; Ctrl+C stops the demo and tunnel. The URL is a secret.

## Features

- **Workspace tools**: browse, search, read, create, edit and diff files.
- **Shell and jobs**: discover installed shells, run commands, stream incremental logs, set timeouts and cancel jobs.
- **SSH profiles**: execute on explicitly configured hosts through existing OpenSSH keys (trusted local only).
- **Cross-platform**: Windows, macOS and Linux; includes Scoop Nemosh and BusyBox ash support on Windows.

## Choose a mode

| Mode | What it exposes | Guide |
| --- | --- | --- |
| Web demo | Disposable fixture and fixed test jobs | [Quick start](GUIDE.md#one-command-install--temporary-https-tunnel-demo) |
| Trusted local | Real workspace, native shells and optional SSH | [Local usage](GUIDE.md#execution-profiles) · [SSH](SSH.md) |
| Remote OAuth | Real workspace file tools and isolated offline Linux container shell | [Remote setup](REMOTE.md) |

> [!IMPORTANT]
> Never tunnel trusted-local mode. Native shells and SSH run with the account's permissions, not in a sandbox. See [Security](SECURITY.md).

## Status

**Preview 0.2.11.** Three-platform automated CI is passing. Native Windows shells and trusted-local SSH have also been verified. End-to-end remote OAuth/Docker and ordinary web-chat client validation remain in progress.

[Full setup guide](GUIDE.md) · [Tool parity & roadmap](PARITY.md) · [Apache-2.0](LICENSE)
