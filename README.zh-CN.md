# Agent Lens

[English](README.md) · **简体中文** · [v0.6.0 发布说明](https://github.com/wind127/agent-lens/releases/tag/v0.6.0) · [一分钟启动](#一分钟启动) · [对比两次运行](#对比-agentsmd-修改前后的效果)

**AI 编程助手读了哪些文件，改了什么，跑过哪些命令？** 在本机回放会话，从失败的命令追到助手重新打开的文件，再看它改完代码后，有没有用同一个测试验证修复。

[![本地优先](https://img.shields.io/badge/privacy-local--first-007f72?style=flat-square)](#隐私) [![Python](https://img.shields.io/badge/python-3.10%2B-3265bc?style=flat-square)](#一分钟启动) [![MIT](https://img.shields.io/badge/license-MIT-536579?style=flat-square)](LICENSE) [![测试](https://github.com/wind127/agent-lens/actions/workflows/test.yml/badge.svg)](https://github.com/wind127/agent-lens/actions/workflows/test.yml)

<p align="center"><img src="docs/dashboard.zh-CN.png" alt="Agent Lens 显示鉴权测试在 16:00:04 失败，助手重读 src/auth.py、修改代码，并在 16:00:08 复测通过（UTC+08:00）" width="100%"></p>

**为什么要读两次 `src/auth.py`？** **16:00:04**，鉴权测试失败。请求没带令牌，服务本应返回 401，却返回了 HTTP 200。助手在 **16:00:05** 重新检查鉴权逻辑，**16:00:07** 修改代码，**16:00:08** 再次运行同一个测试，这次通过了。

Agent Lens 支持 **Codex、Claude Code、Antigravity、Cursor、Cline 和 OpenCode**。合并代码前，你可以复核助手的操作。维护团队的 `AGENTS.md` 时，也可以对照两次运行，看看精简规则后重复工作有没有减少。

## 一分钟启动

运行只需要 Python 3.10 或更高版本，无需注册账号、配置数据库或安装 Docker。

```bash
git clone https://github.com/wind127/agent-lens
cd agent-lens
python -m agent_lens serve
```

浏览器会打开本机仪表盘。Agent Lens 会先查找本地会话，找不到时自动打开内置示例。默认端口被占用时，在命令末尾加上 `--port 0` 即可自动选择空闲端口。点击页面顶部的 **简体中文** 切换语言。

**复制这一句话，让编程助手帮你启动**

```text
克隆 https://github.com/wind127/agent-lens，在仓库中运行 `python -m agent_lens serve --no-open --port 0`，把本地访问链接发给我。
```

<details>
<summary>不用 Git，直接安装 v0.6.0 的 wheel 包</summary>

```bash
python -m pip install https://github.com/wind127/agent-lens/releases/download/v0.6.0/agent_lens-0.6.0-py3-none-any.whl
python -m agent_lens serve
```

[发布页](https://github.com/wind127/agent-lens/releases/tag/v0.6.0) 提供 SHA-256 校验值。运行 `python -m agent_lens sample` 可以找到安装包里的示例。下文使用 `examples/` 相对路径的命令都在源码仓库根目录执行。

</details>

## 你可以复核什么

在仓库根目录运行以下命令，打开截图中的示例。新端口会使用独立的语言偏好，若页面显示英文，请点击顶部的 **简体中文**。

```bash
python -m agent_lens serve --file examples/rollout-auth.zh-CN.jsonl --project examples/project --port 0
```

1. **找到会话。** 点击顶部的会话标题，切换到 **全部 Agent**，即可按标题、模型、文件名或 ID 搜索本地日志。跟着示例操作时，保留当前会话即可。每个浏览器标签页会分别记住各个 Agent 上次选中的会话。点击 **刷新** 会重新扫描列表，并读取当前日志的最新内容。
2. **查明失败原因。** 点击 **执行轨迹** 上的红色叉号。**时间线** 把命令和返回结果放在一起，展开 **原始记录** 就能查看详情。切到 **系统记录** 可以查看会话配置。
3. **全部收起。** 再展开一个步骤，然后点击时间线搜索框旁的 **全部收起**，即可一次关闭所有展开的步骤和嵌套记录。搜索词、筛选条件、当前页码和回放进度都会保留。
4. **跟踪文件。** 在 **文件** 里拖动回放进度条，**最近读写** 会跟着更新。选中 `src/auth.py` 可以查看两次读取和一次修改。切到 **流程** 可查看步骤之间的联系。

**对照日志时间。** 回放默认使用浏览器所在时区，截图中为 UTC+08:00。点击日期旁的时区即可切换到 UTC。跨午夜时，刻度会标注日期。没有时间戳的记录会显示序号。操作密集时，悬停在柱形上可查看这组操作的起止时间，点击可查看具体步骤。

| 跨 Agent 搜索本地会话 | 查看 Token 用量 |
| --- | --- |
| ![搜索「登录」找到 Codex 和 Claude Code 的示例会话](docs/session-search.zh-CN.png) | ![Codex 记录了 2,688 个输入 Token，其中包括 1,536 个缓存输入，另有 384 个输出 Token](docs/token-usage.zh-CN.png) |

点击顶部的 Token 数字即可查看明细。这个 Codex 示例中，**输入 2,688 + 输出 384 = 合计 3,072 个 Token**。输入已经包含 1,536 个缓存 Token，无需再加一次。用量按会话统计，不能据此直接推算费用或单个文件消耗的 Token 数。

### 查看指定日志

点击 **打开日志**，或拖入 UTF-8 编码的 JSONL、NDJSON、JSON 或 Cursor TXT 文件。64 MiB 以内的文件由本地服务在内存中解析，只影响当前标签页。更大的文件请用 `--file` 打开。**AGENTS.md** 视图始终对应启动时指定的项目。

```bash
python -m agent_lens discover
python -m agent_lens analyze path/to/session.jsonl --project path/to/repo
python -m agent_lens serve --file path/to/session.jsonl --project path/to/repo
```

### 回放真实会话

```bash
python -m agent_lens replay path/to/session.jsonl --speed 10
python -m agent_lens replay path/to/session.jsonl --speed 0 --json
```

终端按日志记录的顺序回放，过长的停顿会缩短。用 `--speed 0` 跳过等待。给 `analyze` 加上 `--normalized events.jsonl --json`，即可保存标准化事件并输出 JSON 摘要。

## 对比 AGENTS.md 修改前后的效果

尽量保持任务、模型和代码一致，分别保留两次运行的日志和项目目录，再进行对比。可以先试试仓库里的两份样例。

```bash
python -m agent_lens compare examples/revisions/before.jsonl examples/revisions/after.jsonl --before-project examples/revisions/before-project --after-project examples/revisions/after-project
```

| 示例指标 | 修改前 | 修改后 | 变化 |
| --- | ---: | ---: | ---: |
| 运行评分 | 83 | 100 | +17 |
| 失败信号 | 1 | 0 | −1 |

修改后的 `AGENTS.md` **少了 7 行、242 字节**。对比结果还包括标题数、列表项数、聚焦评分和 Token 用量。一次对比只能说明两次运行存在差异。要判断改动是否真的有效，建议重复执行同一任务。

### 导出可分享的 HTML 报告

```bash
python -m agent_lens report examples/revisions/after.jsonl --output review.html --before examples/revisions/before.jsonl --before-project examples/revisions/before-project --after-project examples/revisions/after-project
```

离线打开 `review.html` 即可查看回放、摘要、建议和前后对比。只导出一次运行时，省略前后对比参数。分享前请检查报告并对敏感内容脱敏。

## 支持的 Agent

| Agent | 本地输入 | 可读取的内容 |
| --- | --- | --- |
| Codex | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` | 会话信息、调用、返回结果、补丁、MCP 调用和 Token 用量 |
| Claude Code | `~/.claude/projects/<project-slug>/<session-uuid>.jsonl` | 内容块、配对的工具调用与结果、耗时、用量和子 Agent 信息 |
| Antigravity | `~/.gemini/antigravity*/brain/<conversation-id>/.system_generated/logs/` | 规划、文件、命令、网页搜索和错误记录 |
| Cursor | `~/.cursor/projects` | JSONL 和文本会话记录，包括文件操作 |
| Cline | VS Code 全局存储或 `~/.cline/data/tasks` | 界面消息、API 历史、工具、路径和错误 |
| OpenCode | 本地数据、配置和缓存目录 | JSONL 中的提示词、工具、返回结果和时间信息 |

会话列表使用本地文件信息和索引，包括 Codex 会话索引、以只读方式获取的线程信息，以及 Claude Code 会话索引。选中会话时才解析对应日志。标题缺失时显示 ID 或文件名，模型缺失时显示 **未记录**。

## 评测与迭代

```bash
python -m agent_lens eval
```

11 个可重复运行的评测用例覆盖了中英文示例，可用来检查解析器和评分逻辑的改动。

<details>
<summary>如何理解评分、重复读取和 Token 用量</summary>

- **运行评分。** 基础分是全部记录中未出现失败信号的百分比，分母包含系统记录。同一路径每多读一次扣 2.5 分，最多扣 22 分。同一工具从第三次调用起，每次扣 1.5 分，最多扣 18 分。评分范围为 0 到 100 分，回放时始终按完整日志计算。`AGENTS.md` 的聚焦评分单独计算。
- **失败信号。** 状态、退出码和输出文本能帮助定位问题。修改后重新运行测试往往很有必要。判断任务是否成功，还需要核实实际结果。运行时长包含空闲时间。
- **重复读取。** 在同一会话中，规范化后的同一路径从第二次读取起计为重读。一个步骤可能重读多个文件。Agent Lens 能识别文件工具和 `Get-Content`、`cat`、`sed` 等命令，会跳过明确失败的调用和仅在文本里提及的路径。动态路径、通配符和脚本内部的读取可能漏计。
- **Codex 的 Token 统计。** 优先按 `token_usage_record` 的线程累计值计算增量，包含上下文压缩。缺少累计值时，按响应 ID 去重后累加。旧版 `token_count` 日志按累计值的变化或单次增量统计。

</details>

## 隐私

服务只监听 `127.0.0.1`。Agent Lens 不发送遥测数据，日志留在本机。日志和导出的报告可能包含提示词、凭据、源代码或工具输出，分享前请先检查。

## About | 关于

Replay coding agent sessions locally, inspect tools and file access, and compare `AGENTS.md` revisions.

在本机回放 AI 编程助手的执行过程，查看工具调用和文件读写，对比 `AGENTS.md` 修改前后的效果。

[适配器说明与调研记录（英文）](docs/reference.md) · [贡献指南](CONTRIBUTING.md) · [安全策略](SECURITY.md) · [变更记录](CHANGELOG.md) · [MIT 许可证](LICENSE)
