# Agent Lens

[English](README.md) · **简体中文** · [PyPI](https://pypi.org/project/agent-lens-replay/) · [v0.11.0 发布说明](https://github.com/wind127/agent-lens/releases/tag/v0.11.0) · [一分钟启动](#一分钟启动) · [验证优化效果](#验证优化效果) · [模型设置](#模型设置) · [云端授权](#云端分析授权) · [多会话分析](#项目级多会话分析)

**编程助手把测试修好了，还是干脆没再跑？** 在本机回放每次工具调用，再对比两次会话，查清改过 `AGENTS.md` 后省了哪些步骤、漏了哪些检查。

<p align="center"><img src="docs/dashboard.zh-CN.png" alt="Agent Lens 显示鉴权测试在 16:00:04 失败，助手重读 src/auth.py、修改代码，并在 16:00:08 复测通过（UTC+08:00）" width="100%"></p>

**从失败到通过，只隔了四秒。** 16:00:04，测试预期返回 401，实际收到 200。助手重读 `src/auth.py`，修正鉴权逻辑，16:00:08 再跑同一项测试，这次通过了。

<a id="一分钟启动"></a>

## 快速开始

复制给编程助手，或用 Git 和 Python 3.10+ 运行下方命令。先看仓库自带的会话，无需 API 密钥。

```text
请在本机运行 https://github.com/wind127/agent-lens 的内置示例，不选择我的会话、不调用模型，在仪表盘核对鉴权测试先失败再复测通过，返回本机访问地址。
```

```bash
git clone https://github.com/wind127/agent-lens
cd agent-lens
python -m agent_lens serve --file examples/demo.jsonl --port 0 --no-open
```

打开终端打印的本机地址。在时间线上找到 `pytest tests/test_auth.py -q`，第一次显示 `expected 401, got 200`，四秒后同一条命令显示 `1 passed`。按 Ctrl+C 停止服务。

支持 **Codex、Claude Code、Antigravity、Cursor、Cline 和 OpenCode**。查看证据、对比复测都无需 API Key。需要模型帮忙判断时，可以[切换已保存的配置](#模型设置)，发送前先[核对云端请求内容](#云端分析授权)。

<details>
<summary>无需 Git，用 PyPI 或 uv 安装</summary>

两种方式都用同一份内置记录。下面的 Bash 命令先用 `sample` 取得示例路径，只在文件存在时启动服务。

```bash
python -m pip install agent-lens-replay
trace="$(agent-lens sample)" && test -f "$trace" &&
  agent-lens serve --file "$trace" --port 0 --no-open
```

也可用 [uv](https://docs.astral.sh/uv/) 免安装启动。

```bash
trace="$(uvx --from agent-lens-replay agent-lens sample)" && test -f "$trace" &&
  uvx --from agent-lens-replay agent-lens serve --file "$trace" --port 0 --no-open
```

打开终端打印的地址，核对同一组失败与复测记录。下文的 `examples/` 相对路径需要在源码根目录使用。

</details>

**需要时再查看自己的最近一次会话。** 停止演示后，在源码目录运行 `python -m agent_lens serve`，或在通过 PyPI 安装后运行 `agent-lens serve`。省略 `--file` 时会自动查找本机会话。

<details>
<summary>不用 Git，直接安装 v0.11.0 的 wheel 包</summary>

0.11.0 已包含验收表单、按登记编号配对和规则效果评估。可用以下命令从 PyPI 安装指定版本。

```bash
python -m pip install "agent-lens-replay==0.11.0"
trace="$(python -m agent_lens sample)" && test -f "$trace" &&
  python -m agent_lens serve --file "$trace" --port 0 --no-open
```

[PyPI 文件页](https://pypi.org/project/agent-lens-replay/0.11.0/#files)提供 SHA-256 校验值。运行 `python -m agent_lens sample` 可以找到安装包里的示例。下文使用 `examples/` 相对路径的命令都在源码仓库根目录执行。

</details>

[![本地优先](https://img.shields.io/badge/privacy-local--first-007f72?style=flat-square)](#隐私) [![PyPI](https://img.shields.io/pypi/v/agent-lens-replay?style=flat-square&color=2b7a4b)](https://pypi.org/project/agent-lens-replay/) [![Python](https://img.shields.io/badge/python-3.10%2B-3265bc?style=flat-square)](#一分钟启动) [![MIT](https://img.shields.io/badge/license-MIT-536579?style=flat-square)](LICENSE) [![测试](https://github.com/wind127/agent-lens/actions/workflows/test.yml/badge.svg)](https://github.com/wind127/agent-lens/actions/workflows/test.yml)

### 用六组样例试跑

从当前源码根目录执行。六组数据均为合成样例，无需 API Key。已发布版本的功能以对应版本说明为准。

```bash
python -m agent_lens compare examples/writing-before.jsonl examples/writing-after.jsonl --require-verified --lang zh
python -m agent_lens compare examples/experiment-before.jsonl examples/experiment-after.jsonl --require-verified --lang zh
python -m agent_lens compare examples/retest-before.jsonl examples/retest-after.jsonl --require-verified --lang zh
python -m agent_lens compare examples/analysis-before.jsonl examples/analysis-after.jsonl --require-verified --lang zh
python -m agent_lens compare examples/literature-before.jsonl examples/literature-after.jsonl --require-verified --lang zh
python -m agent_lens compare examples/office-before.jsonl examples/office-after.jsonl --require-verified --lang zh
```

| 场景 | 验收依据 | 本次结果 |
|---|---|---|
| 论文写作 | 终稿与引文核查记录一致 | 候选调用 3 → 1 次 |
| 科学实验 | 协议不变，两次测量均在容差内 | 工具活动时长 1200 → 900 ms |
| 软件开发 | 保留测试目标和用例，覆盖率维持 92% | 候选调用 2 → 0 次 |
| 数据分析 | 两个参照值和两个必答问题全部通过 | 活动时长 1200 → 800 ms，重复计算 1 → 0 次 |
| 文献调研 | 两个来源均有检索记录，论点通过核查 | 活动时长 1100 → 900 ms，重复检索 1 → 0 次 |
| 日常办公 | 交付通过，三条模板规则均合规 | 活动时长 1100 → 700 ms，退回返工 1 → 0 批 |

试着将后三组复测文件的 `-after.jsonl` 换为 `-omitted.jsonl`。三次运行都更快，但分别[漏掉子组](examples/analysis-omitted.jsonl)、[漏检来源](examples/literature-omitted.jsonl)、[漏填必填项](examples/office-omitted.jsonl)。命令会指出原因并返回 1。观察结果只适用于这些合成配对。

[自定义清单与漏测示例](#按场景复测) · [追踪规则来源](#追踪规则与调用) · [复测步骤](docs/verification.md#复测步骤)

### 这项调整值得保留吗？

在本版源码目录中运行以下命令。两种流程都核查相同的两条引文。`--logs` 按起始消息中的登记编号和方案配对，文件顺序不限。

```sh
python -m agent_lens preflight --logs examples/effects/after-2.jsonl examples/effects/before-1.jsonl examples/effects/before-2.jsonl examples/effects/after-1.jsonl --effect-plan examples/effects/plan.json --require-comparable --lang zh
```

| 合成复测 | 观察结果 | 建议 |
| --- | --- | --- |
| 合并来源查询 | 两对各少用 400 毫秒，核查均通过 | 在相同条件下保留 |
| 移除一条规则，以总费用为目标 | 单对费用减量中位数为 1 美元，总支出从 6 增至 7 美元 | 总费用收益未证实 |
| 费用下降但质量退化 | 总支出从 6 降至 3 美元，一对引文准确率从 98% 降至 95%，超出 2 个百分点的容差 | 恢复原规则 |

[试跑费用和质量反例](docs/verification.md#判断是否保留调整)。建议可追溯到规则行、流程步骤和验收记录。Agent Lens 不会改写规则或配置。

## 验证优化效果

**运行前**，在 **AI 分析 → 登记任务验收标准** 中选择场景与主指标。论文任务可填写起始稿版本、引文编号、产物、核查范围与判断标准，另加自定义要求。下载 `evaluation.json` 后，让采集端将其中的 `metadata.evaluation` 写入第一次用户请求。表单仅在本页处理，不会补写历史日志或生成通过记录。

**运行后**，若事先登记了效果计划，用 `--project` 启动网页，在 **项目分析 · 对比多次会话** 勾选 **一次选取日志，按登记编号配对**。选取同一计划的基线、复测和计划文件，缺交项会保留为未知。普通日志仍可分两侧选择。[按步骤试用](docs/verification.md#配对清单)。

**同一段代码读了三次，后两次能省吗？** 这个合成会话中，助手三次读取 `src/config.py` 的第 1–40 行。后两次各返回了相同的 1,200 字节，合计重复 2,400 字节。日志中没有发现必须复查的理由。

```bash
python -m agent_lens serve --no-open --port 0 --file examples/retest-before.jsonl
```

1. 打开命令输出的网址，进入 **AI 分析**，选择完整会话或单个任务。点击 **查看证据**，核对原始调用和返回结果，查看后可回到原来的位置。
2. 点击 **复制改进建议** 预览草案。本轮先复用刚读过的完整片段。文件有修改、输出被截断、上下文丢失或明确要求复核时，仍需重新读取。
3. 点击 **选择复测会话**，打开 [retest-after.jsonl](examples/retest-after.jsonl)。想稍后继续，可点 **设为基线**。在本浏览器的同一主机和端口下只保存一份，随时可以 **清除基线**。

没有问题卡时，也能直接选择 **复测完整会话** 或 **复测任务**。默认核对候选调用次数，也可在日志中预先指定工具活动时长、Token 用量或实付费用（美元）。验证通过只说明目标指标下降，成果质量是否保持还需独立证据。费用差额还要求有完整、同口径的[计费记录](docs/verification.md#如何解读结果)。

| [查看重复读取](docs/context-review.zh-CN.png) | [核对复测结果](docs/retest.zh-CN.png) |
| --- | --- |
| [![本机分析定位到重复片段、两次候选调用和 2,400 个字节，并提供可复制的建议](docs/context-review.zh-CN.png)](docs/context-review.zh-CN.png) | [![复测少了两次调用，原有两组测试都通过，覆盖率保持 92%](docs/retest.zh-CN.png)](docs/retest.zh-CN.png) |

| 本次观察 | 优化前 | 优化后 |
| --- | ---: | ---: |
| 同一片段读取次数 | 3 | 1 |
| 工具用时之和 | 1,660 毫秒 | 1,420 毫秒 |
| 通过的测试目标 | 2/2 | 2/2 |
| 两组通过的用例总数 | 6 | 6 |
| 测试覆盖率 | 92% | 92% |

**先用一份日志检查证据。** 运行 `python -m agent_lens preflight --before examples/retest-before.jsonl --lang zh`，查看缺失字段和无法核对的重读数量。加 `--json` 可查看逐轮统计。预检只读指定文件，不输出任务原文、命令、文件路径或会话标识。详见[预检说明](docs/verification.md#本地预检)。

运行 `python -m agent_lens preflight --before examples/checklist-before.jsonl --after examples/checklist-after.jsonl --lang zh`，体验[多文件读取核对](docs/verification.md#多文件读取和复查背景)和[验收清单比较](docs/verification.md#验收清单)。示例展示了调用次数下降时如何发现漏做的检查。

**六个用例都通过了，怎么还会漏测？** 换成当前源码里的 [retest-swapped.jsonl](examples/retest-swapped.jsonl)。两条命令仍各自显示 `3 passed`，覆盖率也保持在 92%。但第一组把 `test_fallback` 换成了 `test_extra_option`。页面会提示**保留 2 个用例，缺少 1 个，新增 1 个**，尚不能确认优化有效。

```bash
python -m agent_lens compare examples/retest-before.jsonl examples/retest-swapped.jsonl --lang zh
```

加上 `--require-verified` 后，只有确认目标指标下降才返回 0。上面的反例加此参数会返回 1，把复测文件换成 [retest-after.jsonl](examples/retest-after.jsonl) 则返回 0。请保留 pytest 或 unittest 的逐条测试结果，或在每次标准化结果事件中提供 `metadata.test_ids`。仅凭通过数量无法核对用例。

换成 [retest-missing.jsonl](examples/retest-missing.jsonl) 可看到一组基线测试没有对应记录，复测验收为未知。用「打开日志」加载 [retest-unknown.jsonl](examples/retest-unknown.jsonl)，可查看输出缺失时的判断依据。

少用 240 毫秒只是这一组运行的实测差值。两份日志都没有记录这几次读取对应的 Token 和费用。基线在浏览器中保存指纹、范围、步骤引用和指标，不保存日志原文或密钥。相同日志重算只能核对识别变化。详见[指标、证据与复测条件](docs/verification.md#简体中文)。

## 你可以复核什么

在仓库根目录运行以下命令，打开首页第一张截图中的鉴权示例。新端口会使用独立的语言偏好，若页面显示英文，请点击顶部的 **简体中文**。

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

点击 **打开日志**，或拖入 UTF-8 编码的 JSONL、NDJSON、JSON 或 Cursor TXT 文件。64 MiB 以内的文件由本地服务在内存中解析，只影响当前标签页。更大的文件请用 `--file` 打开。通过 `--project` 为初始会话指定可信规则目录。切换或导入会话后，可在 **AGENTS.md** 页手动绑定。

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

终端按日志中的操作时间回放，时间缺失时保留原记录顺序，过长的停顿会缩短。用 `--speed 0` 跳过等待。给 `analyze` 加上 `--normalized events.jsonl --json`，即可保存标准化事件并输出 JSON 摘要。

## AI 分析

### 模型设置

点击右上角的 **模型设置**。会话标题下显示执行任务时使用的模型，分析这份日志时可以另选模型。

**切换模型时不用重填密钥。** 为每个账号选择「＋ 新建配置」，同一地址下的多个账号也分别新建。可以填写便于识别的名称，保存即启用。在单会话「AI 分析」或项目分析中直接切换已保存的配置。切换后原授权失效，发送前请重新核对目标。

![在预览云端分析按钮旁直接切换已保存的配置](docs/model-switch.zh-CN.png)

1. **选择服务商。** 可使用 Ollama、LM Studio 等本地服务，选择 DeepSeek、OpenAI、Qwen 预设，或填写自定义 OpenAI 兼容接口。输入密钥前先核对地址。使用 Qwen 时，地域或工作空间需与密钥匹配。
2. **选择对话模型。** 按服务要求填写 API Key，点击 **获取模型列表** 自动查询。如果服务没有提供列表，可以手填模型 ID。列表中也可能包含不支持对话的模型。
3. **测试并保存。** 点击 **测试连接** 会发送一条固定短消息，不含会话数据，服务商可能收费。点击 **保存配置** 后，单会话和项目分析立即生效，重启后自动恢复。保存本身不会调用模型。

| 模型设置 | 云端分析授权 |
| --- | --- |
| ![命名的 DeepSeek 配置、已隐藏的密钥、模型选择和测试连接按钮](docs/model-settings.zh-CN.png) | ![云端分析前核对目标地址和脱敏消息，授权框默认未勾选](docs/cloud-approval.zh-CN.png) |

截图使用四套示例配置和一份合成会话。`example-chat` 是占位名称，实际使用时请填写服务商提供的模型 ID。

### 云端分析授权

1. 打开 **AI 分析**，可选定一条发现，再点击 **预览云端分析**。评测项目时，先[对比多次会话](#项目级多会话分析)，再点击重复问题下方的预览按钮。
2. 核对目标地址和模型，阅读 **消息正文**，也可切换到 **完整 JSON** 检查全部请求参数。统计、匿名编号和操作样本仍可能反映工作习惯。请求正文不含原始提示词、命令、文件路径、工具输出或 `AGENTS.md` 原文。API Key 单独用于身份验证。
3. 勾选同意后，点击 **授权并发送**，只允许发送这一次请求，服务商可能收费。点击 **取消** 不会发送分析数据。授权有效期为 5 分钟，重试或修改配置后需重新预览。

<details>
<summary>接口地址、密钥保存与服务商切换</summary>

- **本地模型** 使用带端口的 HTTP 回环地址。Ollama 可用 `http://127.0.0.1:11434/v1`，LM Studio 可用 `http://127.0.0.1:1234/v1`。
- **自定义接口** 支持本机 HTTP 回环地址或远程 HTTPS。填写基础地址即可，例如 `https://gateway.example/v1`。Agent Lens 会自动拼接 `/models` 或 `/chat/completions`。
- 最多保存 **48 套配置**，位置为 `~/.config/agent-lens/model.json`。旧版单配置可直接读取，显式保存时才写入新格式。同一配置的服务商和地址都不变时，密钥留空可复用。更换服务商或地址会新增独立配置，不会带入旧密钥。勾选 **删除已保存的密钥** 并保存即可清除。删除整套配置前需要确认。
- Windows 使用 DPAPI 保护密钥。POSIX 系统将密钥明文保存在仅文件所有者可读写的配置文件中。详见[安全说明](SECURITY.md)。命令行分析仍只连接本地模型。

</details>

### 分析单次会话

**第二次读取有必要吗？** 在鉴权示例中打开 **AI 分析**，可以看到一次有价值的回读。测试失败后，助手重新检查代码、修改文件，随后复测通过。换成下面的结账示例，同一读取请求两次返回相同内容，同一测试连续失败，日志停在修改之后。点击 **#5** 可以核对失败命令，点击 **AGENTS.md:3** 可以查看要求大范围读取的规则。

```bash
python -m agent_lens serve --file examples/context-review.jsonl --project examples/context-project --port 0
```

本机检查默认覆盖完整会话，不受回放进度影响。可以选择单个任务缩小分析范围。用 `--project` 显式绑定可信目录后，才会检查项目规则。除了重复内容、原样重试和缺少复测记录，还会检查要求通读项目的规则、重复指令、相反的测试要求和父子目录叠加后的规则体量。日志里缺少记录不能证明助手跳过了验证。分析结果不改变回放评分。

- **不使用模型**时，可以直接查看证据，或点击 **复制脱敏提示词**，自行选择粘贴到哪个助手。
- **已有本地模型**时，选择已保存的配置，或先点 **连接本地模型**，再点 **开始 AI 分析**。单次综合请求最多返回三项优先建议，也可以没有建议。聚焦单项时最多一项。程序校验引用并从当前快照填入数值。校验失败时仍可查看本机结果。
- **用本地模型检查规则措辞**时，点击 **预览 AGENTS.md 片段**。核对后主动勾选，模型才能收到这些原文。每次最多附带 16 行、共 1,800 个字符。

<details>
<summary>配置本地模型和使用命令行</summary>

使用可信的本机 OpenAI 兼容对话服务，例如 [Ollama](https://docs.ollama.com/api/openai-compatibility)、[LM Studio](https://lmstudio.ai/docs/developer/openai-compat) 或 [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)。默认地址为 `http://127.0.0.1:11434/v1`。如需更换端口，启动时加上 `--ai-base-url http://127.0.0.1:1234/v1`。命令行只接受本机 HTTP 回环地址。显式传入 `serve --ai-base-url` 或 `serve --ai-model` 可临时覆盖已保存的仪表盘配置。Agent Lens 不内置模型，也不会自动下载模型。

```bash
python -m agent_lens diagnose --project . --lang zh
python -m agent_lens diagnose examples/context-review.jsonl --project examples/context-project --json
python -m agent_lens diagnose examples/context-review.jsonl --project examples/context-project --focus E3 --prompt --lang zh
python -m agent_lens diagnose examples/context-review.jsonl --project examples/context-project --ai-model YOUR_MODEL_ID --lang zh
```

把 `YOUR_MODEL_ID` 换成本机服务里的模型 ID。命令行只有显式使用 `--ai-model` 才会调用模型，另加 `--ai-include-rules` 才会附带规则原文。加上 `--focus E3` 可以只分析相应证据。仪表盘也支持通过 `AGENT_LENS_AI_MODEL` 指定模型。两个命令都支持 `AGENT_LENS_AI_BASE_URL` 和可选的服务端密钥 `AGENT_LENS_AI_KEY`。

本机先合并同类发现，再将统计数据、最多 12 组信号和 48 个匿名操作样本交给模型。页面会显示选入范围与遗漏情况。日志中的原始路径、提示词、命令、输出和规则原文都不包含在内。复制提示词始终采用这种模式。本地服务本身可能向外转发数据，请先核对配置。模型调用失败时仍可查看本地结果。

</details>

## 统计证据

**失败之后，助手修好了吗？** 在 **统计证据** 中点击时间，依次查看失败命令、修正操作和验证结果。下面的 Antigravity 合成会话里，助手读不到 `out/run.log`，改用 `out/check/run.log` 后成功取得检查结果。另一次 API 异常仍然保留，便于单独排查。

```bash
python -m agent_lens serve --file tests/fixtures/antigravity-cli.jsonl --port 0
```

<p align="center"><img src="docs/evidence.zh-CN.png" alt="Antigravity 会话的 6 次调用、6 条结果、2 条后台通知，以及从文件缺失到复验成功的时间链接" width="100%"></p>

- **核对数量。** 一条原始记录可能包含多个事件。时间线把已配对的返回结果和后台完成通知归入对应调用。展开「未配对」可以查看缺少关联证据的记录。
- **定位操作。** 按阶段或读取类型筛选时间线，分别核对文件工具的读写和根据命令推断的路径。示例总跨度为 45 秒，其中有明确起止时间的工具活动占 10 秒，其余 35 秒归为未知间隔。
- **确认统计范围。** 统计证据覆盖完整会话。拖动回放进度条时，概览只统计到当前位置。回到末尾可查看完整评分和 Token 明细。

## 项目级多会话分析

**哪些问题在不同会话里反复出现？** 选择同一项目的至少两条独立会话。Agent Lens 会归纳反复出现的失败重试和重复读取，标出会话与步骤编号，并为具体工具和文件给出 `AGENTS.md` 修改建议。还可以让已配置的模型根据匿名信号选出优先改动。云端分析同样需要先预览再授权。

```bash
python -m agent_lens serve --file examples/series-before-1.jsonl --project examples/context-project --port 0
```

打开 **AI 分析 → 项目分析 · 对比多次会话**。在「优化前」选择两份 `series-before-*.jsonl`，在「优化后」选择两份 `series-after-*.jsonl`。核对列表顺序后，点击 **分析所选会话**。

<p align="center"><img src="docs/project-review.zh-CN.png" alt="两对会话的工具调用从 12 次降至 6 次，前后各通过两项检查，并给出针对 exec_command 和 src/router.py 的规则建议" width="100%"></p>

这四份合成样例中，工具调用从 **12 次降至 6 次**。页面会同时显示 **测试信号匹配 2/2** 和 **可比较的配对 0/2**。两对会话通过的测试目标相同，但旧样例缺少用例标识、代码起点和缓存状态。展开各组可查看原因。存在可比样本时，还会显示配对差值的中位数和范围。

<details>
<summary>用命令行对比多次会话</summary>

```bash
python -m agent_lens project-review --project examples/context-project --before examples/series-before-1.jsonl examples/series-before-2.jsonl --after examples/series-after-1.jsonl examples/series-after-2.jsonl --lang zh
```

省略 `--after` 可以先查找反复出现的问题。默认按列表顺序配对。复测缺交或顺序不同时，给 `preflight` 或 `project-review` 加上 [`--pair-plan pairs.json`](docs/verification.md#配对清单)。未交的运行保留为未知。不同条件下的结果分组展示。

在 `evaluation.verification` 核对原配对序号、有效数和排除原因。`matched_checks` 统计测试目标匹配的配对，`matched_acceptance` 统计场景验收匹配的配对。两者都不能单独证明可比。详见[配对清单](docs/verification.md#配对清单)和[指标定义](docs/audit.md#简体中文)。

</details>

## 对比 AGENTS.md 修改前后的效果

尽量保持任务、模型和代码一致，分别保留两次运行的日志和项目目录，再进行对比。可以先试试仓库里的两份样例。

```bash
python -m agent_lens compare examples/revisions/before.jsonl examples/revisions/after.jsonl --before-project examples/revisions/before-project --after-project examples/revisions/after-project
```

| 示例指标 | 修改前 | 修改后 | 变化 |
| --- | ---: | ---: | ---: |
| 运行评分 | 80 | 100 | +20 |
| 失败信号 | 1 | 0 | −1 |

两份快照显示**修改了 1 个规则文件**，少了 7 行、242 字节。Agent Lens 会按相对路径核对内容指纹，文件大小没变也能识别改动。扫描不完整时，变更情况标为未知。这组日志缺少用例证据，尚不能确认优化有效。单次对比也无法证明评分变化由规则改动引起。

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

会话列表使用本地文件信息和索引，包括 Codex 会话索引、以只读方式获取的线程信息，以及 Claude Code 会话索引。选中会话时才解析对应日志。未命名的会话显示短 ID，模型缺失时显示 **未记录**。在 **统计证据** 中可以复制完整 ID 或设置本机别名。别名仅保存在当前浏览器的同一主机和端口下。

## 评测与迭代

```bash
python -m agent_lens eval
```

[34 个可重复运行的评测用例](evals/README.md)覆盖会话回放、必要复核、失败重试、规则变更和跨场景验收。包括替换引文核查、放宽容差、漏跑测试和 Node 测试摘要不完整等反例。无需模型即可运行。

<details>
<summary>如何理解评分、重复读取和 Token 用量</summary>

- **运行评分。** 从 100 分中扣除 60 × 失败操作组占比和 40 × 连续同参重试失败占比，再取整。后续重复失败仅在第二项计入。正常工作量、复核和 API 异常不扣分。缺少明确成败记录时，界面显示横线。对比历史分数前，请用同一版本重新分析旧日志。
- **失败信号。** 状态、退出码和输出文本能帮助定位问题。修改后重新运行测试往往很有必要。判断任务是否成功，还需要核实实际结果。运行时长包含空闲时间。
- **重复读取。** 在同一会话中，规范化后的同一路径从第二次读取起计为重读。一个步骤可能重读多个文件。Agent Lens 能识别文件工具和 `Get-Content`、`cat`、`sed` 等命令，会跳过明确失败的调用和仅在文本里提及的路径。分段续读、区间重叠和修改后复核会分别标注。仅凭两次返回的文本相同，无法断定存在浪费。动态路径、通配符和脚本内部的读取可能漏计。
- **Codex 的 Token 统计。** 优先按 `token_usage_record` 的线程累计值计算增量，包含上下文压缩。缺少累计值时，按响应 ID 去重后累加。旧版 `token_count` 日志按累计值的变化或单次增量统计。
- **Antigravity 的 Token 统计。** 每条规划响应只计一次，并计入单独记录的上下文压缩用量。日志缺失的缓存数据保留为未知。部分日志没有说明输入量是否包含缓存。

</details>

## 隐私

服务只监听 `127.0.0.1`。Agent Lens 不发送遥测数据，原始日志留在本机。可选的云端分析只发送[你已授权的脱敏证据](#云端分析授权)。日志和导出的报告可能包含提示词、凭据、源代码或工具输出，分享前请先检查。 仅核对字段时用 [preflight](docs/verification.md#配对清单)。它省略正文和标识，行为统计仍可能具有辨识度。报告和完整 JSON 可能保留规则路径、验收文本和原始记录。

## 产品方向

### 追踪规则与调用

用源码中的[引文核查样例](examples/rule-review.jsonl)查看一条规则怎样关联 Skill、脚本和配置。打开“项目规则”，展开“规则依赖”和“逐次调用证据”。以下授权只用于本次服务。

```bash
python -m agent_lens serve --file examples/rule-review.jsonl --project examples/rule-project --dependency-file review/SKILL.md --dependency-file review/check.py --dependency-file review/settings.json
```

5 次调用中，3 次有规则触发证据，1 次来自任务要求，另 1 次主因未知。脚本引用了配置文件，日志中没有读取配置的记录。交付前复核返回的 29 字节与上次相同，这次必要复核仍予保留。详见[统计与授权边界](docs/reference.md#规则依赖与行为归因)。

### 按场景复测

**自定义验收。** [交接单基线](examples/custom-before.jsonl)与[复测](examples/custom-after.jsonl)使用 `other` 场景和 `custom` 方法。交付日期必须与批准的日程一致。终稿的核查范围、版本和内容指纹需要与人工核查记录相符。

```bash
python -m agent_lens compare examples/custom-before.jsonl examples/custom-after.jsonl --require-verified --lang zh
```

**混合任务。** 下面的命令预期返回 1。论文核查通过，代码覆盖率仍为 92%，但两项测试只跑了一项。缺失的测试阻止严格比较。

```bash
python -m agent_lens compare examples/mixed-before.jsonl examples/mixed-omitted.jsonl --require-verified --lang zh
```

另可试用[替换引文核查](examples/writing-replaced.jsonl)、[跳过核查](examples/writing-omitted.jsonl)、[放宽容差](examples/experiment-loosened.jsonl)和[测量超差](examples/experiment-drift.jsonl)。未声明场景的旧日志沿用代码验收。六个场景都提供专属验收。数据分析、文献调研和日常办公仍可使用仅含自定义项的旧清单。切换方法或更改标准时请重建基线，详见[场景证据](docs/verification.md#三种专属验收的证据)。可通过[预先登记的效果计划](docs/verification.md#评估规则或工作流)比较不同时间窗。

[产品设计](docs/superpowers/specs/2026-12-26-general-agent-evaluation.md) · [指标字典](docs/superpowers/specs/2026-12-26-evaluation-metrics.md) · [实施计划](docs/superpowers/plans/2026-12-26-general-agent-evaluation.md)

[适配器说明与调研记录（英文）](docs/reference.md) · [贡献指南](CONTRIBUTING.md) · [安全策略](SECURITY.md) · [变更记录](CHANGELOG.md) · [MIT 许可证](LICENSE)
