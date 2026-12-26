# Coding MCP 0.2.11 Preview

这是根据原包 v1.2.0 的工具接口做的独立 Python 原型，不覆盖原 ZIP，也不复用原版自建 OAuth。目标客户端**只有 ChatGPT 网页普通 Chat 和 Gemini 网页 Chat**。Work、Codex、Gemini CLI、开发者检查器都不算网页 Chat 验收。

v2.5 新增 `--remote-shell --workspace <目录>`，供两个网页 Chat 使用经 OAuth 鉴权的真实容器 shell，另有工具说明、权限标注、输出 schema 与 MCP 指南资源。**上手先看 [REMOTE.md](REMOTE.md)**。现有 demo 连接流程仍可用，不共用 demo 密钥或认证方式。

## 0. 一句话安装（仅隔离 demo）

Linux/macOS：

```sh
f=$(mktemp) && curl -fsSL https://raw.githubusercontent.com/xiongnemo/coding-mcp/master/install.sh -o "$f" && sh "$f"
```

Windows PowerShell：

```powershell
$f=Join-Path $env:TEMP ('coding-mcp-install-'+[guid]::NewGuid()+'.ps1'); Invoke-WebRequest -UseBasicParsing https://raw.githubusercontent.com/xiongnemo/coding-mcp/master/install.ps1 -OutFile $f; & $f
```

先检查脚本内容。自动拉取源码、使用/安装 uv、按锁文件安装、随机 key、空闲端口、Cloudflare Quick Tunnel，并在终端打印完整 URL。优先检测 PATH、Windows 注册表 PATH 及 Scoop/WinGet/Chocolatey 常见目录中可用的 cloudflared，并执行版本探测。Windows 未安装时依次尝试已存在的 Scoop → WinGet（用户级）→ Chocolatey；每个安装限时 180 秒，随后重新探测，全部失败才下载经 SHA-256 校验的固定官方版本。不安装新的包管理器，不主动请求提权。运行安装脚本即选择非交互式安装，WinGet 使用同意软件包及源协议的参数。可用 `uv run --locked quickstart.py --no-package-manager` 跳过包管理器。按 Ctrl+C 停止两进程。默认不暴露真实工作区或任意 Shell。可设置 `CODING_MCP_REF` 指向审核过的 commit/tag；`CODING_MCP_INSTALL_ROOT` 指定安装目录。已克隆 repo 可以直接运行 `uv run --locked quickstart.py`；其他 tunnel（如已配置的 ngrok）使用 `--tunnel none` 自行提供 HTTPS 地址，同时正确改写 Host。

## 1. 安装与本地预检

先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)。Windows 可以运行 `winget install --id=astral-sh.uv -e`，然后重开 PowerShell。进入包含 `pyproject.toml` 的目录。三平台使用同一条命令跑预检：

```sh
uv run --locked smoke.py
```

uv 根据 `.python-version` 使用 Python 3.12，必要时下载 Python，并自动按 `uv.lock` 创建项目环境、安装依赖。不用手动创建或激活 venv，也不用运行 pip。维护依赖时用 `uv lock` 更新锁文件。

服务默认监听 `127.0.0.1:8765`，协议是 Streamable HTTP。网页演示使用启动时打印的随机路径；仅本机令牌模式用固定的 `/mcp`。HTTP 测试发送真实 MCP 请求，包括握手、工具发现、文件读写、启动任务、独立客户端续读、取消和超时。Linux、Windows、macOS 三平台 GitHub Actions 已全部通过，且 Windows 真机验证 pwsh、Windows PowerShell、cmd、Git Bash 四种 Shell。此处只验证本机 MCP HTTP 及自动测试，不代表两款普通网页 Chat 已接通真实 Shell。若 Windows 主机策略阻止 Job Object 嵌套，shell worker 会拒绝启动命令，而不会回退到无法管理进程树的执行方式。

## 2. 两个网页 Chat 用的演示端点

```sh
uv run --locked server.py --web-demo
```

这会创建临时目录，只提供生成的假项目，并只允许切换预先设定的两处内容：`test-state.txt` 的 PASS/FAIL，以及 `src/answer.py` 的 return 41/42。可以查看结构、搜索、看 diff，并运行固定的检查；不会执行编辑后的代码。**服务没有 15 分钟的自动关停，按 Ctrl+C 停止。** 这不改变单个任务的超时。默认每次启动会打印一个新地址：`http://127.0.0.1:8765/mcp/<随机字符串>`。固定的 `/mcp`、错误的路径和上一次启动的路径都会返回 404。

网页服务不能访问你的 localhost。在另一终端用 [Cloudflare 临时隧道](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)，保留本地 Host 校验：

```sh
cloudflared tunnel --url http://127.0.0.1:8765 --http-host-header 127.0.0.1:8765
```

把隧道打印的 HTTPS 域名与服务启动时打印的**完整路径**拼起来：`https://<隧道域名>/mcp/<随机字符串>`。填到客户端的 MCP 连接设置，不必贴进聊天。使用默认随机设置时，只重启服务也会换路径，要更新保存的 URL；重启临时隧道通常也会换域名。

这个路径就是共享秘密，不是用户账号鉴权。知道完整 URL 的人可以用演示工具；不要分享完整 URL、截图或含路径的日志。测试结束关服务和隧道。**别把原版或 `--trusted-local-shell` 挂到隧道上。**

- **ChatGPT 普通 Chat**：如果账号允许，[Plugins](https://chatgpt.com/plugins) → Add custom MCP server → 填含随机路径的完整 HTTPS MCP URL，演示选 No authentication。安装后在网页顶部留在 **Chat**，在新会话用 `@` 选这个插件。若无法添加或 Chat 里选不到，记录具体是创建、发现还是调用失败，不切到 Work。[OpenAI 帮助](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
- **Gemini 网页 Chat**：添加自定义 app 后，在 **gemini.google.com 的普通聊天** 用 `@` 选它。Developer Mode 可用来查看 schema 与错误，但其调用不算 Chat 验收。如果预览入口要求 OAuth，不复用原版服务开公网，记录要求，下一步接入专用 OAuth 网关。[Gemini 添加自定义 app](https://support.google.com/gemini/answer/17209137) · [Developer Mode](https://developers.google.com/connected-apps/mcp/dev-mode/usage)

两个 Chat 使用同一套指令：

> 用 Coding MCP v2 Preview 读 test-state.txt，把 FAIL 改成 PASS，启动固定测试。请报出 job_id，并通过 job_read 用 next_cursor 接着读，看到最终退出码后告诉我结果。

期望看到工具调用而不只是模型文字：`read_file → edit_file → demo_test_start → job_read`，日志出现 `start` 和 `PASS`，退出码 0。再开一个新 Chat，会话里显式提供 job ID 和已读游标，检验能否续读。Web Demo 仅验证原生工具调用，不验证网页可调用任意真实 shell。

新工具版本接入后，要让两个 Chat 重新发现工具；必要时刷新连接的 schema，或用当前 URL 重新添加。并用以下小项目替代单纯改标记的验收：

1. 调用 `workspace_files` 列出项目；用 `search_text` 搜 `return 41`，并读取 `tests/expected.txt`。
2. 用 `edit_file` 在 `src/answer.py` 中把 `return 41` 改成 `return 42`。
3. 用 `workspace_diff` 查看实际改动，调用 `demo_test_start(profile="project", request_id="project-demo-01")`。
4. 用 `job_read` 取日志，期望 `PASS` 和退出码 0。若重试启动，同一次任务保持同一个 ID。旧的 marker 测试仍是默认 profile。

`workspace_files` 支持目录及通配符，`search_text` 返回字面搜索匹配项和行号，`workspace_diff` 比较演示原件或本地服务器记录的首次编辑前版本。它不是 Git diff，也不会记住重启之前的改动。三者都设了大小上限；真实 shell 的权限边界没有变化。v2.6 在本机和经 OAuth 的容器模式增加 `create_file`（只创建、禁止覆盖，父目录必须存在），`edit_file` 支持空替换文本，文件工具拒绝符号链接与 Windows reparse point；`workspace_info` 返回版本号。

## 3. 固定密钥与请求日志

默认仍是每次启动随机生成。可用 **环境变量** 或 **密钥文件** 固定路径，两者互斥。密钥用 `secrets.token_urlsafe(32)` 随机生成，别手写可猜的字符串。Windows PowerShell：

```powershell
# 只生成一次。以后重启只运行第二条，保留这份文件。
uv run --locked python -c "import secrets; print(secrets.token_urlsafe(32))" |
  Set-Content -Encoding ascii .web-key
uv run --locked server.py --web-demo --web-key-file .web-key
```

如果想用环境变量，不要传 `--web-key-file`：

```powershell
$env:CODING_MCP_WEB_KEY = (Get-Content -Raw .web-key).Trim()
uv run --locked server.py --web-demo
```

固定模式启动提示显示 `/mcp/<configured-key>`；在连接设置里手动把占位符换成你保存的密钥。不要贴进聊天，也不要把 `.web-key` 提交到 Git。固定路径下，只要隧道域名不变，重启服务不用再改 URL；如果用临时隧道，**重启隧道仍可能换域名**。想撤销旧 URL，换密钥并重启。

本地控制台会输出 `MCP_TRACE` JSON 行，同一个 `trace` 串起请求头摘要、请求体与回复。演示模式记录合法路径上读取到的 JSON 参数与回复（单方向最多 256 KiB，超出或非 JSON 时只记录摘要）。回复包含 HTTP 状态码、耗时及是否发送完整。错误路径也有状态码，但不记录原始路径或请求正文。诊断日志不记录 Authorization、Cookie 或随机 URL 密钥；真实 shell 模式只记元数据，不打印命令、源码或输出正文。默认不写日志文件。

网页报错而控制台没有对应的 `request`：请求没到应用层。有 `request` 但没看到完整回复：顺着同一个 `trace` 查。有完整 `response`：只证明本机 ASGI 层已把回复交给服务器，不证明网页收到了。

## 4. 本机 shell 开发预览

`--trusted-local-shell <绝对项目路径>` 会启用 `shell_start(command, request_id, timeout_s, cwd)` 及 `shell_exec(command, request_id, timeout_s, cwd, wait_ms)`，启动时检测本机已安装的受支持 Shell。默认仍优先 Windows PowerShell（优先 pwsh），macOS/Linux 默认 `/bin/sh`。只允许本机回环，要求用随机令牌作为 `Authorization: Bearer …`，没有默认凭据。

```powershell
$env:CODING_MCP_TOKEN = uv run --locked python -c "import secrets; print(secrets.token_urlsafe(32))"
uv run --locked server.py --trusted-local-shell C:\path\to\test-repo
```

```sh
export CODING_MCP_TOKEN="$(uv run --locked python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run --locked server.py --trusted-local-shell /path/to/test-repo
```

**本机 shell 不是沙箱**：它继承执行用户的 OS 权限。工作区限制只适用于文件工具，对 shell 无效；文件工具也不抵御已有本地权限的并发篡改。只用临时 repo 与隔离的测试账号或 VM。不要把该模式连接到公网、隧道、共享账号或不可信客户端。别把令牌贴进聊天。

Job ID 与 HTTP 连接无关，服务进程重启后不恢复；日志保留最近 256 块，超出时标记 `output_gap`；任务元数据在有新请求时回收，最长保留约 30 分钟。重复使用同一个 `request_id` 不重复启动任务。普通命令目前无 PTY、无 stdin。Windows 使用 Job Object，POSIX 使用进程组，两者都不是权限隔离。

上线前仍需：两款普通 Chat 的真实工作区端到端验收、OAuth 与每设备/工作区授权、OS 级隔离。Windows 真机及三平台 CI 的本机 Shell 测试已经通过，远程 OAuth/Docker 接入仍需真实验收。不要把本原型当成可上线的远程 shell。

能力对标、发布边界和后续开发顺序见 [PARITY.md](PARITY.md)。

### 多 Shell 自动检测与选择

- 本机模式启动时检查 PATH 和常见安装目录；不会为了检测而执行候选程序。Windows 支持 `pwsh`、`powershell`、`cmd`、`git-bash`、`nemosh`、`ash`；Git Bash 从 Git for Windows 的真实安装布局识别，不会把 WSL 的 `bash.exe` 当作 Git Bash。支持 Scoop 的 Nemosh 正式版/夜间版和 BusyBox ash，包括自定义 Scoop 安装根目录，直接调用真实二进制（BusyBox 使用 `ash -c`），保持原有 Shell 默认优先级。Linux/macOS 支持 `sh`、`bash`、`zsh`、`fish`、`dash`、`ksh`、`tcsh`、`pwsh`、`ash`、`nemosh`（检测到才展示）。
- `workspace_info.shells` 返回可选 ID 与说明，`default_shell` 返回默认值。工具 schema 也只显示实际检测到的 ID，不允许任意可执行文件路径。
- 两个 Shell 工具均可传 `shell="bash"`、`shell="pwsh"`、`shell="nemosh"` 或 `shell="ash"` 等参数，不传用默认值。示例：`shell_exec(command="Get-Location", request_id="pwd-01", shell="pwsh", timeout_s=30)`。同一个 request_id 的实际 Shell 不可改变。
- 非交互执行，尽量禁用用户 profile/config；系统级启动配置可能仍会生效。PowerShell 使用编码参数保留引号，cmd 禁用 AutoRun。本机 Windows 子进程保留系统及用户目录、TEMP 等正常路径变量，避免 PowerShell 5.1 初始化失败；仍不透传令牌或 PSModulePath。原生 Shell 仍有当前系统用户权限，不是 sandbox。OAuth 远程容器只展示自己的 Linux `sh`，不会展示宿主机 Shell；Demo 不提供任意 Shell。

### 本机 SSH 主机配置（可选）

0.2.11 预览新增 `--ssh-profiles JSON`，**仅可用于带本机 bearer token 的 `--trusted-local-shell`**。配置文件必须由用户自行创建、放在本机项目目录之外（不要提交密钥或实际配置），例如：

```json
{
  "lab-nas": {"host": "my-ssh-alias", "workspace": "/volume1/projects"}
}
```

`host` 对应既有 OpenSSH Host alias；服务不接收密钥、密码、任意主机地址或 SSH 参数。先确保用户已在本机配置好对应的公钥登录和可信主机指纹。目标必须可从本机直连，预览版禁用 ProxyCommand 与 ProxyJump，以免继承不受当前进程约束的跳板机鉴权策略。服务不会自动首次接入，也不关闭 host-key 校验。以本机工作区启动的命令追加 `--ssh-profiles <文件绝对路径>` 即可。调用 `workspace_info`、`ssh_profiles` 发现配置，再以 `ssh_exec(profile="lab-nas", command="pwd", request_id="ssh-01")` 开始，或用 `ssh_start` 后台运行。旧的文件工具与本机 Shell 仍只作用于本机项目；SSH 命令则在配置的远端 POSIX 主机运行，可选相对 cwd，并复用 `job_read/job_cancel`、超时和 request ID 去重。

远端需要 POSIX `/bin/sh` 和兼容 GNU/BusyBox 的 `timeout -k`；默认超时 120 秒，连接和清理允许额外最多 10 秒。取消仅终止本机 SSH 会话，普通前台命令受远端超时包裹，独立守护进程或逃逸子进程未必终止。**远端工作目录不是权限沙箱，SSH 账户能做什么命令就能做什么。必须用专用最小权限账户；本机模式禁止公网隧道或转发（即使有 bearer token）。** Demo、网页 quickstart 和 OAuth Docker 均不会启用 SSH。三平台测试采用模拟 OpenSSH 客户端，不访问任何真实 NAS；真实主机未验收。详见 [SSH.md](SSH.md)。

### Shell 与 Job 的生命周期

- `shell_start` 一律后台执行，立即返回 job ID，HTTP 断开不代表命令停止。
- `shell_exec` 共用同一个 Job Manager，但会短暂等待（默认 1 秒、最多 5 秒，0 立即返回）。如果完成则直接取得退出码及日志；仍在运行则返回 job ID 和当前日志页。
- `job_read(job_id, cursor, wait_ms)` 可选等待 0–5000ms，使用上次返回的 `next_cursor` 继续读取 stdout/stderr。如果 `has_more=true`，即使任务已结束也需继续读；`output_gap` / `output_incomplete` 表示日志不完整。
- `job_cancel` 发出取消请求，随后读取最终状态。重试同一条命令时保留相同的 request_id、cwd 和 timeout_s，避免重复执行。
- 启动时可设置 `--shell-default-timeout 120 --shell-max-timeout 300`；单条命令的 `timeout_s` 不得超过配置最大值。本地硬上限 900 秒、远程 600 秒。远程容器额外给 Docker 启停预留至多 10 秒，清理可能再耗时数秒。普通命令超时由服务端负责，不依赖网页聊天的请求超时。
- 当前模式不提供交互式 stdin/PTY。原生 Shell 仍仅用于可信本机回环、Bearer 鉴权，不得通过公网 tunnel 暴露；远程 Shell 使用 OAuth 与隔离容器。
