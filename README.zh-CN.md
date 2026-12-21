# ✦ Agent Lens

[English](README.md) · **简体中文**

> **Coding agent 的任务指挥台。** 把 Codex、Claude Code、Antigravity、Cursor、Cline 和 OpenCode 的运行过程整理成可检查、可回放、可比较的证据链。

[![本地优先](https://img.shields.io/badge/privacy-local--first-c9f56d?style=flat-square&labelColor=11151a&color=c9f56d)](#隐私) [![Python](https://img.shields.io/badge/python-3.10%2B-76e6d0?style=flat-square&labelColor=11151a)](LICENSE) [![MIT](https://img.shields.io/badge/license-MIT-8d9794?style=flat-square&labelColor=11151a)](LICENSE) [![测试](https://github.com/wind127/agent-lens/actions/workflows/test.yml/badge.svg)](https://github.com/wind127/agent-lens/actions/workflows/test.yml)

<p align="center"><img src="docs/demo.svg" alt="Agent Lens dashboard preview" width="100%"></p>

<p align="center">
  <a href="#一分钟启动">一分钟启动</a> ·
  <a href="#你可以复核什么">你可以复核什么</a> ·
  <a href="#支持的-harness">支持的 harness</a> ·
  <a href="#隐私">隐私</a>
</p>

Agent Lens 是面向 coding agent 的本地优先可视化调试与评测工具。它帮助你回答一个实际问题：**Agent 的结论有哪些证据支持？**

它读取本地 trace，统一不同 harness 的事件格式，并把文件、工具、命令、失败、重试和规则负担放进可回放的视图。Prompt、源代码和工具输出都留在本机。

## 一分钟启动

需要 Python 3.10 或更高版本，不需要数据库、账号或 Docker。

```bash
git clone https://github.com/wind127/agent-lens
cd agent-lens
python -m agent_lens serve
```

打开终端打印的本地 URL。Agent Lens 会先检查常见的本地会话目录。找不到 trace 时，它会自动打开内置示例，让第一屏马上可用。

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

| 视图 | 复核问题 | 输出内容 |
| --- | --- | --- |
| **Timeline** | 运行按什么顺序发生？ | 统一后的事件、工具、路径、状态和时间 |
| **Flow** | 意图怎样变成了结果？ | 覆盖上下文、执行、影响和反馈的证据图 |
| **AGENTS.md audit** | 项目规则是否越来越嘈杂？ | 文件大小、行数、结构和聚焦分数 |
| **Run health** | 哪些地方浪费了时间？ | 失败、重复读取、重试和工具排行 |
| **Recommendations** | 下一步该改什么？ | 绑定实际证据的改进建议 |
| **Eval harness** | 解析器或分析器是否回归？ | 可重复的 JSON 冒烟用例 |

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

内置分析器根据成功比例、错误记录、重复读取、疑似重试循环、`AGENTS.md` 和验证步骤等可观察信号给出 0 到 100 的复核分数。它是评审辅助，不代表模型智能程度。

## 隐私

默认服务只绑定 `127.0.0.1`，不上传日志，也不包含分析 SDK。Trace 可能含有 Prompt、密钥或源代码，分享 HTML 前请先脱敏。

## 相关链接

- [英文文档](README.md)
- [贡献指南](CONTRIBUTING.md)
- [安全策略](SECURITY.md)
- [变更记录](CHANGELOG.md)

## 许可证

MIT，见 [LICENSE](LICENSE)。
