# ✦ Agent Lens

[English](README.md) · **简体中文**

> 面向 Codex、Claude Code、Antigravity、Cursor、Cline 和 OpenCode 的本地优先 Agent 运行可视化与评测工具。

Agent Lens 把 Agent 读取的文件、调用的工具、命令输出、失败和重试整理成可回放的证据时间线，帮助开发者判断执行过程是否合理，并用前后运行结果评估 `AGENTS.md` 是否臃肿。

## 适用人群

- 使用 AI 编程 Agent、需要复核实际执行过程的开发者
- 维护 `AGENTS.md`、希望减少上下文噪声的团队
- 构建 Agent 框架、需要稳定事件模型和回归评测的开发者

## 快速开始

需要 Python 3.10 或更高版本，不需要数据库、账号或 Docker。

```bash
git clone https://github.com/wind127/agent-lens
cd agent-lens
python -m agent_lens serve
```

也可以把下面的一键部署 Prompt 交给 Codex、Claude Code、Cursor 或其他 coding agent。

```text
Clone https://github.com/wind127/agent-lens, cd into it, run `python -m agent_lens serve --no-open`, then tell me the local URL.
```

## 能做什么

- 支持 Codex、Claude Code、Antigravity、Cursor、Cline、OpenCode 的可读日志适配器
- 按真实时间戳回放运行过程
- 查看工具、文件、失败、重复读取和建议
- 对比前后两次运行，以及 `AGENTS.md` 的行数、字节数、结构和聚焦分数
- 导出无需服务器和外部资源的单文件 HTML 分享报告

```bash
python -m agent_lens report after.jsonl --output review.html \
  --before before.jsonl --before-project before-project --after-project after-project
```

主页默认使用英文，可通过顶部语言链接切换到本页。About 内容在英文主页和本页均已提供。

## 隐私

默认服务只绑定 `127.0.0.1`，不上传日志，也不包含分析 SDK。日志可能含有 Prompt、密钥或源代码，分享 HTML 前请先脱敏。

## 许可证

MIT，见 [LICENSE](LICENSE)。
