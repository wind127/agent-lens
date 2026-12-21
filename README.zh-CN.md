# ✦ Agent Lens

[English](README.md) · **简体中文**

> **Agent 读了哪些文件，改了什么，跑了哪些命令？** 在本机回放一次会话，直接定位失败的命令和反复读取的文件。

[![本地优先](https://img.shields.io/badge/privacy-local--first-c9f56d?style=flat-square&labelColor=11151a&color=c9f56d)](#隐私) [![Python](https://img.shields.io/badge/python-3.10%2B-76e6d0?style=flat-square&labelColor=11151a)](LICENSE) [![MIT](https://img.shields.io/badge/license-MIT-8d9794?style=flat-square&labelColor=11151a)](LICENSE) [![测试](https://github.com/wind127/agent-lens/actions/workflows/test.yml/badge.svg)](https://github.com/wind127/agent-lens/actions/workflows/test.yml)

<p align="center"><img src="docs/dashboard.zh-CN.png" alt="Agent Lens 显示鉴权测试失败、再次读取 src/auth.py、修改文件和复测通过的过程" width="100%"></p>

<p align="center">
  <a href="#一分钟启动">一分钟启动</a> ·
  <a href="#你可以复核什么">你可以复核什么</a> ·
  <a href="#支持的-harness">支持的 harness</a> ·
  <a href="#隐私">隐私</a>
</p>

Agent Lens 帮助开发者复核 **Codex、Claude Code、Antigravity、Cursor、Cline 和 OpenCode** 的执行过程。维护 `AGENTS.md` 时，可以对比精简规则前后的两次运行，看看重复操作有没有减少。提示词、代码和工具输出都留在本机。

## 一分钟启动

需要 Python 3.10 或更高版本，不需要数据库、账号或 Docker。

```bash
git clone https://github.com/wind127/agent-lens
cd agent-lens
python -m agent_lens serve
```

打开终端打印的本地 URL。Agent Lens 会先检查常见的本地会话目录。找不到 trace 时，它会自动打开内置示例，让第一屏马上可用。

在概览顶部选择 **Agent**，再点 **会话**，可按名称、模型、文件名或 ID 搜索。列表只列出本机发现的日志和当前标签页打开的文件。切换 Agent 时会回到该标签页上次选中的会话，首次选择时打开最近更新的日志。点击 **刷新** 可重新扫描列表并读取当前会话的最新记录。

会话列表使用文件信息和本地索引，包括 Codex 的 `session_index.jsonl`、只读线程元数据和 Claude Code 的会话索引。选中后才解析对应的日志。没有标题时显示会话 ID 或文件名，模型缺失时显示「未记录」。切换不会改变其他标签页的内容。

点击右上角的 **简体中文** 切换语言。用 **打开日志** 或直接拖入 UTF-8 编码的 JSONL、NDJSON、JSON 或 Cursor TXT 文件。64 MiB 以内的文件由本地服务在内存中解析，只影响当前标签页。更大的文件请用 `--file` 打开。`AGENTS.md` 视图始终对应启动时指定的项目。

### 交给 coding agent 执行

```text
Clone https://github.com/wind127/agent-lens, cd into it, run `python -m agent_lens serve --no-open`, then tell me the local URL.
```

### 查看指定运行

```bash
python -m agent_lens discover
python -m agent_lens analyze path/to/session.jsonl --project path/to/repo
python -m agent_lens serve --file path/to/session.jsonl --project path/to/repo
```

## 你可以复核什么

运行 `python -m agent_lens serve --file examples/demo.jsonl --project examples/project` 即可重现上图。点击 **第 4 秒** 的红色标记查看测试失败原因，再点 `src/auth.py` 查看两次读取和一次修改，最后检查 **第 8 秒** 的复测结果。

| 视图 | 复核问题 | 输出内容 |
| --- | --- | --- |
| **执行轨迹** | 从哪一步开始出错？ | 点击彩色标记查看单个步骤或相邻的一组操作，拖动进度条回放。 |
| **时间线** | 命令返回了什么？ | 搜索步骤，展开成对的输入和输出，切到「系统记录」查看会话配置。 |
| **文件** | 哪些文件被反复读取？ | 点击路径，按顺序查看已识别的读取和写入步骤。 |
| **流程** | 从用户请求到修改代码经历了什么？ | 沿箭头查看操作顺序，点击节点打开详情。 |
| **AGENTS.md** | 哪些规则文件需要精简？ | 对照行数、大小、结构和聚焦评分。 |
| **规则评分** | 哪些步骤值得优先复查？ | 直接定位失败信号和重复读取，或按工具和路径筛选。 |
| **评测** | 解析器或分析器有没有引入回归？ | 可重复运行的 JSON 测试用例。 |

## 支持的 harness

| Harness | 本地输入 | 覆盖内容 |
| --- | --- | --- |
| Codex CLI | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` | 会话元数据、工具调用、输出、补丁、MCP 调用和 token 数 |
| Claude Code | `~/.claude/projects/<project-slug>/<session-uuid>.jsonl` | 内容块、工具配对、耗时、用量和子 Agent 元数据 |
| Antigravity | `~/.gemini/antigravity*/brain/<conversation-id>/.system_generated/logs/` | 规划、文件、命令、网页搜索和错误记录 |
| Cursor | `~/.cursor/projects` | JSONL 与文本 transcript，以及文件影响 |
| Cline | VS Code 全局存储或 `~/.cline/data/tasks` | UI 消息、API 历史、工具、路径和错误 |
| OpenCode | 本地 data、config 和 cache 目录 | JSONL 会话、Prompt、工具、结果和耗时 |

新 harness 可以通过 adapter 接入，不需要改动仪表盘。

## 对比、回放和导出

回放真实事件顺序和时间间隔：

```bash
python -m agent_lens replay path/to/session.jsonl --speed 10
python -m agent_lens replay path/to/session.jsonl --speed 0 --json
```

比较两次运行与两份 `AGENTS.md`：

```bash
python -m agent_lens compare before.jsonl after.jsonl \
  --before-project path/to/before-project \
  --after-project path/to/after-project \
  --json
```

导出无需服务器、CDN 或遥测的单文件 HTML 报告：

```bash
python -m agent_lens report after.jsonl --output review.html \
  --before before.jsonl \
  --before-project before-project \
  --after-project after-project
```

## 评测

```bash
python -m agent_lens eval
```

点顶部的 **Token 用量** 可以查看输入、输出和已记录的缓存输入。Codex 优先按 `token_usage_record` 的线程累计值计算增量，包含上下文压缩。缺少累计值时按响应 ID 去重后累加单次用量。旧日志仅有 `token_count` 时按累计值的增量或单次用量计算。缓存输入已包含在 Codex 输入量内。

**重复读取** 按同一会话内同一路径的第二次及后续读取计数。一个命令可以重复读取多个文件，所以时间线的重读步骤数可能更少。统计涵盖显式文件工具和可静态识别的命令，例如 `Get-Content`、`cat` 和 `sed`。排除明确失败的调用，跳过仅提到的路径。动态变量、通配符和脚本内部的读写可能无法识别。

运行评分范围为 0 到 100 分，基础分是全部记录中未出现失败信号的百分比，分母包含系统记录。同一文件每多读一次扣 2.5 分，最多扣 22 分。同一工具从第三次调用起，每次扣 1.5 分，最多扣 18 分。回放时，评分始终按整份日志计算，时间线随进度更新。时长包含首末记录之间的空闲时间。失败信号来自状态、退出码或输出文本，不能直接用来推算任务成功率。

分数帮助你决定先查哪里。例如，修改代码后重新运行测试通常很有必要。`AGENTS.md` 聚焦评分和验证建议单独展示，不计入运行评分。

## 隐私

默认服务只绑定 `127.0.0.1`，不上传日志，也不包含分析 SDK。Trace 可能含有 Prompt、密钥或源代码，分享 HTML 前请先脱敏。

## 相关链接

- [英文文档](README.md)
- [贡献指南](CONTRIBUTING.md)
- [安全策略](SECURITY.md)
- [变更记录](CHANGELOG.md)

## 许可证

MIT，见 [LICENSE](LICENSE)。
