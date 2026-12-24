# 原生 Coding Agent 工具对标

更新：v2.9 已实现跨平台 Shell 探测/选择、后台/短等待执行、增量日志、超时及进程树清理；Windows、macOS、Linux CI 全部通过，Windows 真机四种 Shell 已验证。[鉴权后的容器 shell 预览](REMOTE.md) 仍待真实 OAuth/Docker 与两个普通网页 Chat 联调。下表为 v2.4 对标基线及后续方向。

目标是让 ChatGPT 普通网页 Chat 和 Gemini 网页 Chat 直接调自己的本机工具；不把它们包在 Codex、Claude Code 或 Antigravity 里。对齐的是可完成的操作，而不是照搬工具名称。不同版本、客户端和权限会改变上游工具集；下表是按已公开文档整理的功能分类，不是对任何一家的完整工具清单。

| 能力 | v2.4 | 后续 |
|---|---|---|
| 工作区、目录、Glob、Grep、Read | 目录、通配符、字面搜索、UTF-8 文件 | 分页、ignore 语义、正则、文件类型、图片、LSP 符号和诊断 |
| Write、Edit、Apply Patch、改动审阅 | 单文件精确替换，编辑前后 diff | 安全新增/覆盖、按版本检查、跨文件 patch、回滚、Git status/diff |
| Shell、build/test、进程 | 可信本机 PowerShell / POSIX；后台 ID、游标、取消、超时；网页只可跑固定的假项目检查 | 正式远程鉴权、沙箱、授权；原生 cwd/argv、交互终端、输入与 resize、设备休眠/重启恢复 |
| 本机浏览器、localhost 预览 | 未实现 | 独立可撤销权限；优先页面状态、截图、控制台、只访问指定测试地址 |
| 计划、任务、提问、子代理、Web 搜索/读取、工作流和产物 | Job ID 与日志已实现；Web Chat 自带能力不算 MCP 已实现 | 任务与产物先结构化；工作流、终止状态、定时、媒体和提问逐项判断由哪个宿主提供；不假设客户端支持回调 |
| OS 权限、审批、日志 | 演示秘密 URL、回环本机模式、诊断记录 | 身份与工作区授权、用户端批准、按任务约束文件/网络、审计、短期凭据 |

## 真实 shell 的远程部署边界

产品目标是让真实执行可远程使用，而不是永远只有 demo。当前包还不能把真实 shell 安全地公开。计划中远程服务负责客户端认证、项目与设备绑定；本机 worker 主动连接；执行使用专门的隔离账户或 VM/容器，只挂授权工作区，默认无宿主凭据。越界、联网、依赖安装和高风险修改要由独立的本机权限机制决定，不能只依靠客户端提示或目录白名单。

- ChatGPT 可评估其 Secure MCP Tunnel，或双方共用的 HTTPS 网关。
- Gemini 的正式路径应使用支持它的 HTTPS + OAuth 网关。两个入口的认证与工具发现分别验收，共用执行核心。
- 当前 `--web-demo` 的随机/固定 URL 仅授权访问假数据。不可把 `--trusted-local-shell` 改为对外暴露当作正式部署。

## 上游参考

- [OpenAI Codex prompting guide](https://developers.openai.com/cookbook/examples/gpt-5/codex_prompting_guide)：shell、apply_patch、计划、文件与 git 操作。
- [How Claude Code works](https://code.claude.com/docs/en/how-claude-code-works)：工程工具、权限、checkpoint 与子代理。
- [Antigravity SDK built-in tools](https://antigravity.google/docs/sdk/tools/) 和 [Antigravity hooks](https://antigravity.google/docs/hooks/)：SDK 的文件、命令、任务、搜索、工作流等工具，以及桌面/CLI 的实际工具名。
- [Antigravity agent settings](https://antigravity.google/docs/agent-settings/) 和 [browser use](https://antigravity.google/docs/browser/)：终端和文件权限、终端沙箱、浏览器独立能力。
