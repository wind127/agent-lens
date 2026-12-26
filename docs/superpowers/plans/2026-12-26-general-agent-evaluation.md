# Agent Lens 通用任务评估与工作流优化实施计划

> **执行说明**　逐项实施时使用 `superpowers:subagent-driven-development` 或 `superpowers:executing-plans`。按复选框记录进度，完成一项验收后再推进依赖它的工作。

**目标**　把 Agent Lens 发展为面向通用 AI Agent 的行为分析、规则评估与工作流优化工具。每个场景都要能追溯资源消耗，核对规则或流程变更后的质量差异，并判断在质量符合预定要求时能否降低实际成本。

**架构**　沿用现有日志解析、证据记录和比较流程。共用指标负责计量，场景决定验收证据，规则依赖和行为归因解释资源去了哪里。命令行、网页、离线报告和批量复测读取同一份判断结果。

**技术栈**　Python 3.10+ 标准库、JSONL、unittest、现有原生 JavaScript 界面和 Node 浏览器测试。

**设计依据**　[产品设计与三项核心问题](../specs/2026-12-26-general-agent-evaluation.md) · [指标字典](../specs/2026-12-26-evaluation-metrics.md) · [当前复测要求](../../verification.md#复测步骤)　|　2026-12-26　|　独立审核修订版

任务 1–9 已在当前源码中实现。可根据[预定计划](../../verification.md#评估规则或工作流)按组核对覆盖、质量、资源和不同时间窗的配对结果。[33 项合成评测](../../../evals/README.md)覆盖六类场景、混合任务漏测、费用目标和质量退化。[新增三类场景](../../verification.md#三种专属验收的证据)区分专属方法与纯自定义清单。批量复测保留[全部预定配对](../../verification.md#配对清单)，按条件、场景和主指标分组。实际收益仍需独立运行和成果证据。[规则依赖与行为归因](../../reference.md#规则依赖与行为归因)支持按行查看引用、区分实际触发与推测，并核对 10 分钟窗口内的恢复率。纯写作和计算实验可以按各自证据进行严格比较，混合任务保留各部分的验收条件。旧日志未声明场景时沿用代码验收。参见[使用说明](../../verification.md#按场景验收)、[写作样例](../../../examples/writing-before.jsonl)和[实验样例](../../../examples/experiment-before.jsonl)。此次整体验收使用合成样例，真实收益仍待实测。

## 审核修订与实施顺序

| 审核意见 | 当前进度 | 后续验收 |
|---|---|---|
| 优先修复　嵌套计时 | 已修复。[计时回归](../../../tests/test_verified_review.py)覆盖嵌套、重复、相邻、部分重叠与多会话 | [嵌套操作回归](../../../tests/test_quality.py)确认活动时长严格减量为 0 |
| 1　核查与终稿版本 | [核查测试](../../../tests/test_acceptance.py)验证终稿变更、补核及同一受检范围的指纹 | 实际采集需保留受检内容及依赖的指纹 |
| 2　混合任务漏验 | [场景测试](../../../tests/test_task_spec.py)验证逐场景绑定与混合任务缺项 | 已补齐其余三个场景，并核对自定义与专属方法不能混用基线 |
| 3　未交复测 | 已支持[配对清单](../../verification.md#配对清单)。缺交保留为未知，乱序按编号匹配 | 已保留失败与未知。已按时间窗追踪 |
| 4　运行条件混合 | 已按条件分组。[配对回归](../../../tests/test_planned_retests.py)覆盖不同模型和冷、热缓存占比变化 | 已区分场景、标准、协议和版本。已按组观察跨期变化 |
| 5　典型费用与总额 | 已分别报告组内总额、配对减量中位数与范围 | 已按事前指定的总费用或典型单次费用评价，另报总费用上升风险 |
| 6　费率与覆盖 | [计费回归](../../../tests/test_billing_basis.py)覆盖费率变更、缺账单、重放冲突和旧快照 | 费用和 Token 用量均可预选，分别核对完整性 |
| 7　独立复测入口 | [网页回归](../../../tests/dashboard.browser.cjs)覆盖无问题卡、会话和轮次的保存恢复。已验证实验活动时长从 1200 降到 900 毫秒 | 已核对命令行、网页和离线报告的单位、方向与缺测提示 |
| 8　结论边界 | 已限制 `verified` 的含义。[离线报告](../../../tests/test_report.py)和界面分开说明目标变化与质量未知 | 已按预定质量约束与主目标[给出分组建议](../../verification.md#判断是否保留调整) |
| 9　缺记录与明确失败 | [跨场景测试](../../../tests/test_quality.py)区分缺证据与明确跳过 | 已区分未知转通过和流程失败转通过，不能以补录推断成果提升 |
| 10　恢复率分母 | [窗口回归](../../../tests/test_recovery_evidence.py)按完整观察窗口计算，观察不足另列 | 已核对批量分母，观察不足仍单列 |
| 11　只改变工作流 | 已用[合成计划](../../../examples/effects/plan.json)验证单独和批量查询来源的对照 | 已追溯步骤与调用，缺少关联时只报告观察差异 |
| 12　文件访问边界 | 已补[服务测试](../../../tests/test_project_scope.py)，核对授权文件可读、未授权文件实际打开次数为零 | 已复用到依赖许可列表，覆盖服务启动、切换、导入和批量路径 |

## 交付路线

| 优先方向 | 用户能做什么 | 完成标志 | 任务与依赖 |
|---|---|---|---|
| 通用验收 | 按任务要求比较两次工作 | 论文可独立验收，漏项被拦截，代码要求完整保留 | 1 → 2 |
| 规则依赖 | 查看直接引用和间接依赖 | 能从规则行追到引用，明确哪些环节仍未知 | 3 可与 1 并行 |
| 行为归因 | 分辨规则触发、任务需要、追加要求和潜在浪费 | 可追溯的分组计数与调用记录一致 | 4 依赖 3 |
| 跨场景复测 | 核对编程、论文、实验与混合任务 | 各入口结论一致，能说明排除原因 | 5 依赖 2、4 |
| 定位与示例 | 从首页选场景，走通示例并读懂判断 | 中英文 README、界面、命令行、离线报告一致 | 6 依赖 5 |
| 补齐场景 | 用专属证据评价数据分析、调研和办公 | 每个场景均有合格案例与拒判反例 | 7 依赖 5、6 |
| 规则与工作流效果 | 查看质量变化、资源差异和长期趋势 | 失败与未知样本始终可见 | 8 依赖 5，可与 6、7 并行 |
| 优化建议与复验 | 对照原方案、调整、复测与决策依据 | 能判断是否保留调整及何时应恢复原方案 | 9 依赖 7、8 |

**交付顺序**　第一步先让同一份合成稿件的两次复测给出不同结论。两次都减少重复调用，完整保留并通过必查项的一次能确认调用减少，明确跳过引文核查的一次须指出流程失败。任务 1–6 完成后交付首批三个场景。任务 7–9 补齐全部六个场景、长期效果分析和复验流程。

## 需求与验收对应关系

| 场景标识 | 首要对象 | 三项专属指标 | 最小交付 |
|---|---|---|---|
| 软件开发 `code` | 代码、配置、测试、构建 | 测试通过率、缺陷、返工 | 任务 2、5　同数量换用例不能通过 |
| 论文写作 `writing` | 论文、参考文献、写作规范 | 修改轮次、引用准确性、要求遗漏 | 任务 2、5　区分引文支持、格式和未核查 |
| 科学实验 `experiment` | 实验脚本、参数、数据集 | 实验成功率、可复现性、资源消耗 | 任务 2、5　拒绝少跑、换单位和放宽容差 |
| 数据分析 `analysis` | 数据文件、分析脚本、图表 | 数据准确性、重复计算、分析完整性 | 任务 7　识别遗漏必答子组 |
| 文献调研 `literature` | 检索记录、论文、笔记 | 来源覆盖、重复检索、证据质量 | 任务 7　识别漏检来源，保留正常翻页 |
| 日常办公 `office` | 文档、表格、模板 | 任务完成度、格式合规、返工次数 | 任务 7　拒绝缺少必填项的交付 |

七类通用指标的定义以[指标字典](../specs/2026-12-26-evaluation-metrics.md#七类通用指标)为准。任务 1–2 核对完成度与验收要求保留，任务 3–4 处理规则依赖、上下文与 Token、读取与重复加载、工具调用与耗时、失败与恢复、用户纠正和返工。任务 8–9 负责跨运行比较和优化决策。

## 全局约束

- 实施前核对当前工作区包含的验收、计时、配对和计费改动。当前比较定义为 `agent-lens/attributed-11`。旧快照应从原始日志重算。
- 复用 `agent_lens/acceptance.py`、`case_evidence.py`、`evidence.py` 与 `accounting.py`。保持本地优先、无遥测。合成样本不得含真实人名、论文、实验数据、日志、凭据和本机路径。新日志格式附脱敏夹具。
- 保留原始差值及方向。现有 `strict_reduction` 仅对可比且主指标完整的配对返回基线减复测，持平为 0，增加为负，其余为 `null`。单会话只做诊断。现有 `verified` 只说明在验收达标后，所选指标有可验证的下降。缺少独立质量证据时 `quality_preserved` 为 `null`，不能据此推荐推广。
- 每项先写测试并观察预期失败，再实现并复跑。每个任务完成后独立复核差异。执行阶段如已授权提交，先核对暂存内容、隐私和提交身份，仅提交本任务相关差异。计划本身不触发提交、推送或发布。

## 重点审查

1. 给代码任务换标签可能绕过必跑用例。以明确声明的适用范围、旧代码约束和混合任务联合要求防止降级，见任务 1、2。
2. 相同验收 ID 可能掩盖标准、单位、重复次数或容差变化。验收项的定义与结果分开保存，见任务 2。
3. 嵌套依赖可能越界或循环。引用不授予访问权限，见任务 3。
4. 一次读取可能服务多条规则，取消、重试和并发还可能重复计数。以实际调用和读取记录分别核对，见任务 4。
5. 只统计成功样本会放大效果。质量结果保留计划中的全部样本，严格资源减量另列分母。旧基线必须重新分析，见任务 1、5、8。

---

## 任务 1　统一预检和严格比较的判断入口

**文件**　新增 `agent_lens/quality.py`、`tests/test_quality.py`、`tests/test_task_spec.py`。修改 `agent_lens/verification.py`、`preflight.py`、`insights.py` 和 `tests/test_preflight.py`、`tests/test_verified_review.py`。

**接口**　下文省略目录的模块名相对 `agent_lens/`，测试文件相对 `tests/`，示例日志相对 `examples/`。在 `quality.py` 定义 `task_spec(events) -> dict`、`missing_fields(base: dict) -> list[str]`、`compare_quality(before: dict, after: dict) -> dict`。把场景、条件指纹、必查项定义指纹、证据状态存入基线的 `task` 字段，仅将固定类别、计数和原因代码投影到预检。

- [x] 在 `tests/test_quality.py` 写 `test_legacy_and_invalid_spec`，断言旧演示日志仍走代码检查，空列表、未知场景及两侧范围不一致均不可比。写 `test_turn_isolation`，断言同一会话中后续轮次的验收结果不能补齐前一轮。
- [x] 运行 `python -m unittest discover -s tests -p "test_quality.py" -v`，确认缺少新入口或范围校验导致失败。
- [x] 在任务起始事件的 `metadata.evaluation` 内，用非空 `scenarios` 声明场景，`profiles` 改成“场景 → 验收方法列表”的映射，键集合必须与场景完全一致。前三类必须含同名验收方法。数据分析、调研和办公在第二批上线前分别绑定 `custom`，之后使用同名方法。其他场景用 `other` 并绑定 `custom`。自定义要求逐项标明场景、适用产物和范围，只能补充既有约束。每个场景须有至少一项适用检查，代码方法沿用必跑目标及用例。
- [x] 对齐任务目标、模型、权限、缓存、规模和起始材料。非代码任务用 `input_revision`，代码任务用 `code_start`，混合任务取并集。移除既有必跑代码要求时报告范围冲突。单凭使用 Python 工具不推断为开发任务。完全没有声明的旧日志沿用旧检查，提示补充场景。
- [x] 补测 `test_missing_method_or_requirements_identifies_affected_scenario`。前后两侧都声明写作与实验，但只有写作方法时须定位实验缺项。再测试方法齐备但清单只覆盖写作、共用未标适用范围的清单、跳过任一场景、两侧完整通过。仅最后一种有资格进入严格比较。
- [x] 让 `baseline()`、`verify()` 和 `inspect_run()` 共享场景、必需字段及质量检查。预检、保存的基线、完整会话、选中轮次和单项复测均检查范围、完整性、独立性、完成状态、未恢复故障与目标匹配。新增场景口径时将 `DEFINITION` 升级至 `agent-lens/attributed-7`。此后如变更已有判断口径则再次升级，旧口径提示重算。
- [x] 在 `test_preflight.py` 增加 `test_quality_parity`，同一对样本预检与比较的可比性必须一致。在 `test_verified_review.py` 增加 `test_legacy_snapshot_requires_reanalysis`，旧保存基线不得显示已改进。复跑这三个测试文件，核对所有旧代码正反例保持原判。已按任务 2 接入分场景判断。

## 任务 2　让论文、实验和自定义任务独立验收

**文件**　修改 `quality.py`、`acceptance.py`、`verification.py`、`preflight.py`、`cli.py`、`tests/test_quality.py`、`tests/test_acceptance.py` 和 `docs/verification.md`。新增 `agent_lens/scenario_metrics.py`、`tests/test_scenario_metrics.py`、`examples/writing-before.jsonl`、`examples/writing-after.jsonl`、`examples/writing-omitted.jsonl`，以及任务 5 复用的三份实验样例。

**接口**　`quality.py` 新增 `assess_profile(profile: str, spec: dict, events) -> dict`，返回 `state`、`required`、`passed`、`missing` 和 `reason_codes`。状态为 `passed`、`failed`、`unknown`、`not_applicable`。比较结果沿用 `comparable`、`verified`，新增 `quality` 供各入口展示。`scenario_metrics.measure(scenario: str, spec: dict, events) -> dict` 按字典返回值、单位、方向、证据索引、分子、分母及缺测原因。展示值与能否确认主指标改善分开计算。

以下 JSONL 片段展示声明、核查和最终交付的关联。`digest` 由采集端对受检范围内的内容和依赖版本共同计算。版本及内容指纹为合成示意，省略会话标识、时间和共同条件。完整可运行记录见[写作基线](../../../examples/writing-before.jsonl)。

```jsonl
{"id":"start","kind":"prompt","metadata":{"evaluation":{"scenarios":["writing"],"profiles":{"writing":["writing"]},"input_revision":"draft-v1","primary_metric":"candidate_calls","requirements":[{"id":"cite","scenario":"writing","artifact":"draft","scope":"claim-1-and-source","criterion":"核对引文是否支持相应论点"}]}}}
{"id":"request-01","kind":"tool_call","tool":"review","parent_id":"check-01"}
{"id":"review-01","kind":"tool_result","status":"ok","parent_id":"check-01","metadata":{"review":{"source":"human","requirement_id":"cite","artifact":"draft","revision":"v2","scope":"claim-1-and-source","digest":"example-d2","passed":true}}}
{"id":"finish","kind":"assistant","status":"ok","metadata":{"task_completed":true,"deliverables":[{"artifact":"draft","revision":"v2","scope":"claim-1-and-source","digest":"example-d2"}],"acceptance_checks":[{"id":"cite","passed":true,"source":"human","evidence_ref":"review-01"}]}}
```

- [x] 编写 `test_writing_retained_vs_omitted`，固定条件和完整返回，候选调用由 3 降至 1。完整保留人工核对时断言 `(comparable, verified) == (True, True)`，漏项、同 ID 换标准、只有助手自述或缺少凭据时断言两者均假。旧版只有 ID 与布尔值的清单仍可查看保留数。
- [x] 编写 `test_experiment_protocol`，预先声明数据版本、参数、环境、随机性策略、指标名、单位、目标值、绝对容差和重复次数。合成目标 10、容差 0.5、重复 2 次，9.5 和 10.5 通过，10.6、缺一次、非有限值或更换单位均阻止严格比较。
- [x] 编写 `test_mixed_requires_all_and_cannot_downgrade` 与 `test_custom_and_flat_metric`。写作加代码时缺少测试覆盖率必须拒判，自定义清单验收完整但主指标持平时可比且未改进。补测 `test_relabelling_both_sides_must_preserve_known_code_obligations`，同一对中复测删除 `code` 必须拒判。先运行 `python -m unittest discover -s tests -p "test_quality.py" -v`，确认上述正例尚未通过。
- [x] 为前三个场景分别编写指标测试。软件开发案例的三次失败指向同一缺陷，计一个缺陷。论文核查 8/10 项、7 项有支持，报告准确率 7/8 和核查覆盖率 8/10。实验运行成功但复现超出容差时分开显示两项结果，缺少设备计时不估算资源用量。先运行 `test_scenario_metrics.py` 确认新增断言失败。
- [x] 在 `acceptance.py` 中分开保存稳定 ID 与标准指纹。每个 `evidence_ref` 须唯一指向本次任务内此前的核查记录。核对 `human` 或 `tool` 来源、对应要求、结果及工具配对。来源不能仅由完成消息自证。人工核查仅表示记录了评审结论。代码场景复用用例身份和覆盖率判断，必查项状态决定能否严格比较。
- [x] 核查产物标识、受检范围和最终版本。核查后若版本发生变化，须凭采集方记录的范围和依赖指纹证明相关内容未变。版本或指纹缺失、受检内容改变且未复核时标为未知。新增 [核查证据回归](../../../tests/test_acceptance.py)，用 v2 核查、v3 改写论点、v3 补核三步验证。改写后严格减量为空，补核通过后才允许重新比较。再测仅改无关段落，范围与依赖指纹一致时允许沿用，缺少指纹时仍为未知。
- [x] 补测 `test_writing_retained_vs_omitted`。必查项通过且候选调用 3 → 1，断言 `verified=true`、`strict_reduction=2`。未预定质量标准时 `quality_preserved=null`，不得显示保质降本或建议推广。
- [x] 在 `scenario_metrics.py` 实现首批三个场景的专属计量。对实验增加 `evaluation.protocol`，字段为 `dataset_revision`、`parameters`、`environment`、`randomness`、`metric`、`unit`、`target`、`abs_tol`、`repetitions`。用关联工具结果的 `metadata.measurements` 逐次核对数值、单位和独立运行编号。两侧协议必须一致。允许的偏差由任务预先声明。
- [x] 会话主指标首批支持 `candidate_calls` 和 `activity_ms`，两侧须相同且越低越好。前者保留完整返回和目标一致性检查，后者要求两侧计时范围完整。保留已有单项问题的目标指标。预检在使用时长时同时给出单位，避免将毫秒显示成调用数。新增 `test_signed_reduction_and_separate_groups`，断言 3 → 1 为 2，1 → 3 为 −2，持平为 0，跳过必查引文或缺少核查证据均为 `None`，分别报告失败和未知。
- [x] 复用现有时间并集回归。用 0–1000、100–200、300–400 ms 三个区间验证活动时长为 1000 ms。与只有外层调用的独立运行比较，活动时长严格减量为 0。增加短调用不得产生虚假提速。
- [x] 实现三份写作样例，加入可关联的合成评审记录。复跑质量、清单及专属指标测试。运行 `python -m agent_lens compare examples/writing-before.jsonl examples/writing-after.jsonl --require-verified --lang zh` 应退出 0。将第二份改为 `examples/writing-omitted.jsonl` 应退出 1，指出漏项，不提示缺少代码覆盖率。

## 任务 3　从规则定位直接引用和间接依赖

**文件**　新增 `agent_lens/dependencies.py`、`tests/test_dependencies.py`。修改 `instructions.py`、`analyze.py`、`cli.py`、`server.py`、`tests/test_project_scope.py` 和 `docs/reference.md`。

**接口**　`dependencies.build_graph(project: Instructions, allowed_files: tuple[Path, ...] = ()) -> dict` 返回 `nodes`、`edges`、`partial`。每条边含来源节点、行号、目标、关系、触发条件、解析状态。父子目录继承与文件引用分开表示。

- [x] 在临时项目构造规则 → Skill 说明 → 脚本 → 配置的链，另加条件引用和同一文件的别名。写 `test_reference_is_not_access`，断言仅绑定项目时只解析原有规则，其他引用可见、内容未打开、实际读取次数为 0。
- [x] 写 `test_graph_boundaries` 覆盖循环、缺失、越界、符号链接或重解析点、远程链接、动态路径和超限文件。写 `test_ancestor_override` 覆盖上级要求、中级否定、下级恢复。运行 `python -m unittest discover -s tests -p "test_dependencies.py" -v`，确认缺少图构建入口。
- [x] 在 `instructions.py` 复用已绑定规则文本、祖先作用域、行号和扫描限制。默认仅索引明确引用的 Markdown、提示词、Skill、脚本、配置及源码。在 `analyze` 和 `serve` 启动时配合 `--project` 显式传入 `--dependency-file` 可重复选择项目内的具体文件。独立的全局 `AGENTS.md` 可作为单文件项目另行绑定。网页端仅接受服务启动时给定的许可列表。
- [x] 在 `dependencies.py` 对获准的文本提取明确链接和固定路径。脚本只做静态检查，不执行或导入。未知格式只记录引用。按规范路径去重，保留全部来源行。限制沿用每文件 512 KiB、合计 8 MiB、最多 256 份文件，和规则扫描共享预算。图最多保留 8192 条边，单行超过 8192 字符时跳过并标明扫描不完整。越界、未授权、动态引用分别显示原因。
- [x] 将图接入 `analyze()` 本地结果的 `rule_dependencies`，保留原规则统计。扩展 `tests/test_project_scope.py`，使用临时项目和实际打开计数检查启动许可、未绑定、导入、切换、批量以及请求伪造清单。每条路径均须有授权文件可读的正例和越界目标打开次数为零的反例。复跑 `test_dependencies.py`、`test_project_scope.py`、`test_server.py`。

## 任务 4　解释行为及其资源消耗

**文件**　新增 `agent_lens/attribution.py`、`tests/test_attribution.py`、[集成回归](../../../tests/test_behavior.py)及[引文核对样例](../../../examples/rule-review.jsonl)。修改 `context.py`、`insights.py`、`accounting.py`、`preflight.py`、`series.py`、`tests/test_usage.py`。复用 `evidence.py` 的调用、读写、恢复与排除标记。

**接口**　`attribution.attribute(events, summary: dict, graph: dict) -> dict` 返回 `calls`、`by_reason`、`by_rule`、`coverage`。以会话、轮次、调用序号标识调用。每条记录保留主因、证据等级、关联的规则行和事件序号。复查背景、重复内容和潜在可复用性是独立字段。

- [x] 写 `test_one_call_two_rules`，同一调用读两个文件、关联两条规则，断言总调用 1、读取 2、关联 2，费用只记一次。写 `test_reference_only`，规则与读取路径吻合但无触发记录，断言归因仍未知。
- [x] 写 `test_followup_vs_correction` 和 `test_cancellation_and_missing_usage`。新增要求不算纠错，执行前取消不产生资源归因，缺少费用返回 `None`，并发区间取并集。运行 `python -m unittest discover -s tests -p "test_attribution.py" -v`，确认失败位置。
- [x] 增加 `test_context_is_not_disk_size` 和 `test_rework_by_delivery`。只启动脚本时不记内部文件的输入 Token。一次纠正引发三次写入和一次重新交付，记一次纠正与一次返工。两次调用分别覆盖 0–800 和 500–1200 ms，断言工具用时之和 1500 ms、并集 1200 ms。
- [x] 接入可选的 `metadata.trigger`，字段 `kind`、`event_id`、`rule_ref`。核对同一会话、先后顺序、作用域和具体目标。能回溯的明确记录可确认来源，单有文件名、时间接近或相同测试运行器仅作线索。来源冲突时保留多个线索，主因归入未知。
- [x] 调用主因分为规则、任务、用户追加、用户纠正、失败恢复、未知。每次调用只进入一个主因。覆盖率分母排除执行前明确取消的调用，保留来源未知的调用。分母为零时显示未知。把潜在浪费单独标记，检查可复用性、必要复核和完整返回，不能因为归因于规则就判定浪费。必要复核与并发读取不计入候选，比较口径升级至 `agent-lens/attributed-8`。
- [x] 在 `activity.py` 和 `tests/test_recovery_evidence.py` 增加固定窗口恢复率。先筛选观察完整的确认失败，再在同一集合内统计按期恢复。窗口 10 分钟，两次均在 1 分钟后恢复，第二次只记录 2 分钟，预期 1/1 并另列一条观察不足。全不完整时为未知。
- [x] 分开记录规则文件体积、工具返回、明确注入上下文的内容、已记录 Token、费用和活动时长。规则下只汇总直接可关联的用量。计算已确认触发次数、涉及会话数和缺证据数，展示未触发与不可判断的区别。复跑归因测试及 `test_batch_returns.py`、`test_recovery_evidence.py`、`test_usage.py`。核对主因分组总数与适用调用数相等。

## 任务 5　用跨场景样例检验判断与批量汇总

**文件**　复用任务 2 的 `examples/experiment-before.jsonl`、`examples/experiment-after.jsonl`、`examples/experiment-drift.jsonl`。新增 `examples/mixed-before.jsonl`、`examples/mixed-omitted.jsonl`、`examples/writing-replaced.jsonl`、`examples/experiment-loosened.jsonl` 和 `tests/test_evals.py`。修改 `evals/cases.json`、`evals/README.md`、`agent_lens/evals.py`、`verification.py`、`series.py`、`preflight.py` 和 `tests/test_series.py`、`tests/test_preflight.py`。

**接口**　沿用 `verify()`、`cohort()` 和 `pairing.align()`。保留已有任务、起点、模型、权限、缓存、规模、测试和清单指纹分组，再加入场景与验收映射、材料与标准版本、主指标及单位。费用另核对币种、费率和缓存计费口径。每组列原始序号、分母、排除原因和同口径严格减量的中位数与范围，保留负值。禁止跨条件合并。

- [x] 写 `test_separate_incompatible_cohorts`，混入不同主指标、不同场景、镜像和未通过验收的样本。断言未通过者不计入中位数，不把毫秒和调用次数相加。另测 `test_no_eligible_pairs`，全部不可比时中位数为 `None`。加入两份使用同一清单 ID 的调研与办公任务，断言分为两组。
- [x] 在命令行和网页复用[配对清单](../../verification.md#配对清单)。以 A、B、C 三条基线及 C、A 两条复测验证配对顺序。B 必须保留为未知，A、C 各自核对。重复标签、复用同一运行、无基线的复测均拒绝。无清单时沿用等长入口。
- [x] 写 `test_comparable_is_not_verified`，用两份独立、质量合格而主指标持平的日志，断言 `preflight --require-comparable` 退出 0、`compare --require-verified` 退出 1。先运行 `test_series.py` 与 `test_preflight.py`，确认新增检查失败。
- [x] 在原有评测集上新增下列 5 对。扩展 `run_evaluation()`，仅在预期中声明时核对场景、质量状态和原因代码，保持现有样例兼容。

| 受控对照 | 可比 | 已验证主指标下降 | 核对重点 |
|---|---|---|---|
| 论文保留全部要求 | 是 | 是 | 候选调用 3 → 1 |
| 论文遗漏引文核查 | 否 | 否 | 总项数不变也能识别替换 |
| 实验协议固定 | 是 | 是 | 指标全部在容差内，活动时间 1200 → 900 ms |
| 实验放宽容差 | 否 | 否 | 目标名称相同仍拒绝比较 |
| 论文与代码混合，漏跑测试 | 否 | 否 | 文稿通过仍需保留测试 |

- [x] 让预检、项目复测、已保存基线及选中问题共用判断。保留代码测试匹配数，另显示适用场景的验收匹配数。复跑两组单测及 `python -m agent_lens eval`。以现有 19 项为起点，预期共 24 项通过。
- [x] 编写复测说明。先固定任务条件、规则及依赖版本、主指标、必查项和纳入范围。每对只改一个因素，多对交替运行顺序。单份日志不能充当两次独立运行。真实效果与合成评测分开，缺少获准样本时只报告逻辑验证结果。

## 任务 6　更新项目定位、报告与示例入口

**文件**　新增 `agent_lens/presentation.py`、`examples/custom-before.jsonl` 和 `examples/custom-after.jsonl`。修改 `README.md`、`README.zh-CN.md`、`pyproject.toml`、`CHANGELOG.md`、`docs/verification.md`、`docs/reference.md`、`agent_lens/cli.py`、`report.py`、`web/index.html`、`web/app.js`、`web/insights.js`、`web/evidence.js`、`web/retest.js` 和 `tests/test_report.py`、`tests/test_cloud_review.py`、`tests/review.test.js`、`tests/dashboard.browser.cjs`。

**接口**　各入口只渲染任务 1 至 5 的场景、质量、指标和证据字段。旧结果缺少新版字段时显示口径提示。沿用首页方向“面向通用 AI Agent 的行为分析、规则评估与工作流优化工具”。每个入口清楚标明可用范围与计划功能。

- [x] 在报告和浏览器测试中加入 `writing_without_coverage`、`mixed_missing_test`、`dependency_source_link`。断言论文页区分不适用与未知，混合任务展示漏测，规则链接指向正确轮次和规则行，包括超出首批展示范围的记录。
- [x] 用没有问题卡的实验运行，在会话与轮次入口分别选择复测。范围比较不发送 `issue`。保存后重载，活动时长 1200 → 900 ms，命令行、网页与离线报告均显示减少 300 ms。再从问题卡进入，核对单项目标没有被会话指标覆盖。
- [x] 在 `test_cloud_review.py` 中用虚构的路径、验收文本和标识作为检测标记，断言新增内容不会进入脱敏预检、默认模型预览或请求体。使用本地模拟接收端。先跑报告、隐私与界面测试，确认新断言失败。
- [x] 按任务选择显示验收、开销和证据。默认展示适用项与阻断原因。独立列出确认和推测的依赖，标明归因覆盖率和缺测。命令行、网页、离线报告采用相同提示和单位，旧代码视图继续显示用例与覆盖率。
- [x] 中英文首页各给出论文、实验、编程三条可复制命令，补充自定义清单示例和隐私说明。更新软件包描述、命令行帮助、评测计数和变更记录。发布信息仅在功能可用后更新。
- [x] 逐条运行 README 命令并核对退出码。运行下面的整体验收，在现有浏览器测试环境中检查中英文、窄屏和桌面布局，确认旧项目仍可回放，默认没有外部传输。

**首批验收范围**　使用合成样例和隔离用户目录验证两份 README 的应用命令。启动服务时不打开桌面，模型使用本地模拟接收端。安装验证使用离线构建的 wheel，未执行联网克隆、升级或发布。

## 任务 7　补齐数据分析、文献调研与日常办公

**文件**　新增 `agent_lens/scenario_reviews.py`、`agent_lens/workflow_activity.py` 与 `tests/test_workflow_activity.py`。扩展 `acceptance.py`、`quality.py`、`scenario_metrics.py`、`tests/test_scenario_metrics.py`、`tests/test_quality.py`、`evals/cases.json` 和 `evals/README.md`。新增下表所列合成日志。更新任务 6 的双语入口和示例测试。

**接口**　沿用 `assess_profile()` 与 `measure()`。为 `analysis`、`literature`、`office` 分别提供同名验收方法。逐场景验证方法、范围及必查项。自定义清单可以添加要求，不能替代另一场景的方法。切换方法或采用不同标准后须重新建立可比基线。

| 样例文件（均放入 `examples/`） | 正例应保留的证据 | 反例与预期结论 |
|---|---|---|
| `analysis-before.jsonl`、`analysis-after.jsonl`、`analysis-omitted.jsonl` | 同一数据快照、参照值和分组问题，复用有效中间结果后所有数值和图表仍可核对 | 漏掉一个指定子组，即使更快也不能确认改进 |
| `literature-before.jsonl`、`literature-after.jsonl`、`literature-omitted.jsonl` | 规定来源和主题均覆盖，合并重复检索，保留翻页与更新，论点有对应证据 | 论文更多但漏检一个指定来源，显示缺口 |
| `office-before.jsonl`、`office-after.jsonl`、`office-omitted.jsonl` | 同一模板版本和交付清单，自动化后必填项全部通过，退回修改可追溯 | 交齐文件却漏填必要字段，显示未通过 |

- [x] 为三行分别写 `test_analysis_scope`、`test_literature_scope`、`test_office_scope`。同一基线配合两次独立运行，正例须保留必查项且主指标改善，反例须指出遗漏，严格减量为 `None`。增加证据不足样本，未知与失败分列。
- [x] 先跑 `test_scenario_metrics.py`、`test_quality.py`，确认新场景尚不能通过严格比较。按[六类场景的专属指标](../specs/2026-12-26-evaluation-metrics.md#六类场景的专属指标)实现各三项指标，不能仅以文件、图表或文献数量判定质量。
- [x] 将 6 对样例加入评测。复跑上述测试及 `python -m agent_lens eval`。在任务 5 的 24 项基础上，本阶段目标为 30 项。逐个验证中英文示例以及相同自定义清单跨场景不混算。

**第二批验收范围**　三个专属方法各有正反两组对照。核对清单引用是否为最新有效核查、任务边界是否完整及主指标是否可比。截断的起点、截断或通知类完成消息不能证明验收通过，比较口径升级至 `agent-lens/attributed-9`。本阶段只核对场景方法，规则或流程的效果见任务 8、9。

## 任务 8　衡量规则和工作流程的效果

**文件**　新增 `agent_lens/effects.py`、`tests/test_effects.py`。修改 `pairing.py`、`cli.py`、`tests/test_planned_retests.py`、`verification.py`、`series.py`、`preflight.py`、`report.py`、`web/retest.js`、`tests/test_series.py` 与 `docs/verification.md`。

**接口**　`effects.summarize(plan: dict, pairs: list[dict]) -> dict` 返回 `planned`、`quality_transitions`、`resource_pairs`、`excluded`、`trend`。配对清单只把已选文件对应到 `pair_id`。评估计划另行预先登记适用任务、配对编号、运行条件、观察窗口、所需重复次数、唯一改动类型 `change_kind`（规则或工作流）、前后版本和预期触发条件。登记 `quality_metric`、方向、允许退化幅度和资源目标。按计划逐一关联实测结果，未提交的运行也保留。

- [x] 写 `test_failure_denominator`。预定 10 对，4 对复测失败，6 对质量和计量均完整。断言质量结果计 10 对，资源差异计 6 对，显示 4 对失败。漏交复测日志时仍列为未知，不从预定样本中移除。
- [x] 写 `test_rule_removal` 与 `test_single_change_only`。取消一条规则且复测侧按预期不触发时保留配对。无触发证据、多项变动、跨协议和旧口径只展示观察差异，不能将效果归给某条规则。运行 `test_effects.py` 确认失败。
- [x] 写 `test_workflow_only`。保持规则不变，将逐条核对引文改为批量核对。通过 `workflow_revision`、`step_id` 和 `call_refs` 从新旧步骤追到实际调用，验证受影响的核查范围和步骤耗时。去掉步骤与调用的对应关系后，只列观察差异，不能归因于指定流程。
- [x] 分开计算全样本质量转变和合格样本资源变化。单独展示从失败到通过、从通过到失败及关键质量指标的原值与变化。质量保持需要一致核查范围和预定容许偏差。对照缺失或范围缩水时显示未知。
- [x] 分别测试明确跳过必查步骤和缺少核查日志。前者记录流程失败转通过，后者记录未知转通过。两者都无法单独证明引文准确率提升。
- [x] 按任务 5 的分组再区分被评价规则或工作流及版本对。按事先声明的时间窗排列质量变化、覆盖、资源差异与样本数。缺数据的时间窗留空，版本变化处标记断点。单对仅报告本次观察。
- [x] 写 `test_cache_mix`。两期冷、热缓存样本量分别为 2∶1 和 1∶2。冷缓存每对节省 100 ms，热缓存每对增加 20 ms。两层结果均不变，只提示样本构成变化。不得用混合中位数从 +100 变为 −20 推断规则退化。
- [x] 增加 `test_window_gap_and_regression`，覆盖空窗口、版本变更及质量退化。复跑效果和批量测试，核对报告可从趋势追到原始配对的合成证据。没有预定清单时只报告已观察样本数，不能宣称包含全部适用任务。

## 任务 9　把优化建议与实际复测结果关联

**文件**　新增 `agent_lens/recommendations.py`、`tests/test_recommendations.py`。修改 `accounting.py`、`billing.py`、`tests/test_billing_basis.py`、`insights.py`、`series.py`、`verification.py`、`preflight.py`、`cli.py`、`report.py`、`web/insights.js`、`web/retest.js`、`tests/test_report.py`、`tests/dashboard.browser.cjs` 及 `docs/verification.md`。

**接口**　`recommendations.review(change: dict, effects: dict) -> dict` 生成建议及依据。每条记录保留原问题证据、一个可逆调整、适用条件、必须保留的复查、预期变化、质量约束、实测结果和失效时的恢复方式。以变更编号关联基线和独立复测，不自动修改规则。

- [x] 写 `test_lower_calls_higher_bill`，候选调用 3 → 1，费用 0.40 → 0.55 美元。断言费用减量为 −0.15 美元，不能给出降低费用的结论。写 `test_missing_cost_or_quality`，缺少完整账单或质量保持证据时，只显示可核实的部分。先跑 `test_recommendations.py` 观察失败。
- [x] 按[比较和归因](../specs/2026-12-26-evaluation-metrics.md#比较和归因)把当前辅助指标 `cost` 和 `tokens` 扩展为可预选的主指标。沿用 `metadata.billing_expected_records` 和基线中的计费指纹、应计数、用量数、实计数及十进制小计。缺一笔、费率或缓存计费方式不同、范围不明及旧快照缺字段时不得给出严格费用减量。Token、工具活动时长和费用分别评价，不自动换指标。
- [x] 写 `test_total_vs_median`。费用目标事先选定 `total` 或 `median`。三对账单（美元）从 2、2、2 变为 1、1、5，列出总支出 6 → 7、总减量 −1、中位数 +1 和范围 −3 至 +1。以总费用为目标时不得建议保留。以典型单次为目标时仍须揭示总额上升。加入一对缺账单或未交复测，标注有效子集，整组总减量留空。
- [x] 先检查必查项及预定质量约束，再看用户选定目标。质量退化时优先说明恢复原方案的理由。证据不足时列出缺项。仅有一对合格记录时提出继续观察。达到预定重复验证条件、质量保持且目标改善时提出保留建议，否则报告未证实收益。
- [x] 写 `test_guardrails_override_savings`，验证费用下降但引用核查质量超出预定退化限度时建议停止推广。复跑建议、报告和浏览器测试。人工核对建议能追溯到规则行、工作步骤和复测结果，且工作区中的规则、脚本和配置均未改变。

## 整体验收与交付

从仓库根目录执行。分任务运行单个文件时使用 `python -m unittest discover -s tests -p "test_quality.py" -v` 并替换为相应文件名。浏览器测试沿用 `.github/workflows/test.yml` 中的 Playwright Core 环境。

```powershell
python -m unittest discover -s tests -v
python -m agent_lens eval
node --test tests/review.test.js
node --test tests/dashboard.browser.cjs
git diff --check
```

- [x] 既有测试和新增测试均通过，评测逐例核对。新文件也要单独检查。用本地构建的 wheel 在隔离目录运行评测，确认随包样例可用。
- [x] 首批核对三类任务和混合漏测反例。第二批追加数据分析、文献调研和日常办公，核对六个场景各自的正反例。逐项比对命令行、网页和离线报告的状态、方向、单位与缺测原因。
- [x] 最终抽验三项长期目标。能从资源总量追溯到操作和未知来源，能看到规则变更后哪些成果改善或退化，能区分“调用减少”和“质量保持且费用下降”。分别报告已验证的功能、仍缺证据的真实效果和下一项要采集的数据。真实样本不加入公开示例。

**验收记录**　[33 项合成评测](../../../evals/README.md)可在隔离安装的 wheel 中运行。六个场景各有正反例，另核对混合漏测、基线测试组缺记录、证据缺失、替换清单项和放宽容差。共 17 组复测的状态、单位、方向与缺失原因在命令行、网页和离线报告中一致。

[规则引用样例](../../../examples/rule-review.jsonl)中，5 次调用有 4 次能确定主因，另 1 次保留未知。[流程与费用样例](../../../evals/README.md#registered-changes)分别验证限定条件下保留、总费用收益未证实和质量退化时恢复原方案。要判断真实效果，下一步需在相同输入与验收标准下交替运行两种方案，记录独立成果核查、用量和逐项账单，保留失败与缺交。
