# 需求自动工作流设计

> 状态：草稿，待确认 ｜ 日期：2026/12/25

## 1. 目标与边界

产品团队的 PRD 确认后，在 Cursor、Codex 或 WorkBuddy 的会话里用一句话启动，由总控 Agent 依次调度体验、工程、质量和产品团队，跑完设计、实现、验证、验收和准出评估，最后交出准出建议。

“自动验收”指自动执行验收测试、体验走查和产品验收，并汇总成准出建议。放行决定仍由人做，依据是质量团队取证与准出标准 C7：准出建议只能是“建议放行、建议有条件放行、建议不放行”之一，决定由负责人做出。

本设计不做以下事情：

- 不替人拍板。各团队 Owner 定义中“交给人决定的事项”在流程中一律暂停等待。
- 不自动合入主干，不发布。工程团队的提交留在需求分支 `artifact/<需求标识>` 上。
- 初期一次只跑一个需求，不做多需求并发调度。

## 2. 总体结构

![需求自动工作流](../diagrams/requirement-flow/requirement-flow.svg)

[查看交互版](../diagrams/requirement-flow/requirement-flow.html)

图中每个阶段结束时都要经过脚本门禁。门禁不通过，流程按图中的打回路径退回；遇到需要人拍板的情况，就暂停并交人。

系统由四部分组成：

| 部分 | 形态 | 职责 | 位置 |
| :--- | :--- | :--- | :--- |
| 总控 Agent | Markdown | 循环执行：问脚本下一步、派发子 Agent、提交门禁、遇到暂停时交人 | `teams/delivery-flow/volvra-flow-owner.md` |
| 状态与门禁脚本 | Python 3.10+，只用标准库 | 保存流程状态，决定下一阶段，校验回执和产物，记录重试次数 | `teams/delivery-flow/scripts/flow.py` |
| 阶段定义 | JSON | 每个阶段的执行者、技能、执行条件、必须产出和通过条件 | `teams/delivery-flow/stages.json` |
| 团队 Owner | 现有 Markdown | 作为子 Agent 执行单个阶段，按各自路由规则调用技能 | `teams/<团队>/volvra-*-owner.md` |

分工原则：脚本决定能不能进入下一步，Agent 决定这一步怎么做。总控 Agent 不判断阶段是否通过，也不改写任何团队的产物。

阶段定义单独放在 `stages.json` 中。调整流程时改配置，不改脚本。

## 3. 阶段定义

产出路径相对于 `workspace/<需求标识>/`。

| 阶段 | 执行者 | 执行的技能 | 执行条件 | 必须产出 | 通过条件 | 隔离 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `entry` 入口门禁 | 脚本 | 无 | 总是 | `prd.md`、`volvra-prd-review.md`；`has_ui` 为真时加 `prototype/index.html`、`prototype/prototype-brief.md` | 见第 6 节入口门禁 | — |
| `ux-design` 体验设计 | 体验 Owner | 交互设计、界面文案、视觉设计、无障碍；按需加动效和设计系统 | `has_ui` 为真 | `experience/interaction-prototype.html`、`experience/interaction-spec.md`、`experience/ux-copy.md`、`experience/a11y-adaptation-report.md` | 回执为通过，且没有退回产品的规则缺口 | 否 |
| `tech-design` 技术方案 | 工程 Owner | 存量代码调查、技术方案；涉及接口时加接口设计 | 总是 | `engineering/volvra-tech-design.md`；改存量代码时加 `engineering/investigation.md` | 回执写明方案定级；完整级或含单向门决定时转为暂停 | 否 |
| `design-challenge` 方案挑战 | 质量 Owner | 方案挑战 | 定级为标准级或完整级 | `quality/design-challenge.md` | 结论为“通过”或“有条件通过” | 是 |
| `test-planning` 测试规划 | 质量 Owner | 测试策略、测试用例设计 | 总是 | `quality/volvra-test-strategy.md`、`quality/test-cases.md` | 结论为“可交出”或“修改后交出” | 否 |
| `implementation` 实现与提测 | 工程 Owner | 功能开发、单元测试、代码评审、合入检查、提测自检 | 总是 | `engineering/build-readiness.md`、`engineering/volvra-code-review.md` | 回执中的提交号存在于仓库，且与提测说明一致 | 否 |
| `verification` 独立验证 | 质量 Owner | 准入核对、独立代码审查、验收测试；按测试策略加 UI 还原度、集成、回归、探索、真机测试；修复后的轮次先做缺陷复验 | 总是 | `quality/volvra-code-review.md`、`quality/acceptance-test.md`；有缺陷时加 `quality/defects.md` | 见第 6 节验证门禁 | 是 |
| `fix` 缺陷修复 | 工程 Owner | 缺陷修复、提测自检 | 验证或体验走查不通过 | 新的 `engineering/build-readiness.md` | 产生新提交号；完成后回到 `verification` | 否 |
| `ux-review` 体验走查 | 体验 Owner | 设计还原走查、可用性走查 | `has_ui` 为真 | `experience/volvra-design-fidelity-review.md`、`experience/usability-walkthrough-report.md` | 没有 P0；P1 记入准出报告 | 可用性走查需要隔离 |
| `product-acceptance` 产品验收 | 产品 Owner | 产品验收 | 总是 | `acceptance.md` | 产出绑定当前提交号 | 否 |
| `release-gate` 准出评估 | 质量 Owner | 准出评估 | 总是 | `quality/volvra-release-gate.md` | 建议为三种之一，评估版本与当前提交号一致；建议不放行时也进入下一阶段 | 否 |
| `knowledge-capture` 经验沉淀 | 知识 Owner | 经验沉淀 | 总是 | `knowledge/candidates.md` | 回执为通过 | 否 |
| `done` 等待放行决定 | 人 | 无 | 总是 | 无 | 人给出放行决定 | — |

补充说明：

- `has_ui` 在 `entry` 阶段确定。启动时由用户指定；未指定时由总控 Agent 根据 PRD 判断，并写入状态文件，后续不再变更。
- 部分技能允许把结论写进合并请求评论。在流程中，所有结论统一写成文件，方便脚本校验。
- 会话里通常没有真机。真机测试在会话中做不了时，标为“未验证”，由准出评估作为缺口列出，不能写成通过。
- 目标项目有 `.volvra/knowledge/` 时，`stages.json` 中声明了 `knowledge_domains` 的阶段会收到上下文包 `context/<阶段>.md`。投递规则见 `docs/design/data-layer.md` 第 9 节。

## 4. 状态文件

每个需求一个状态文件：`workspace/<需求标识>/flow/state.json`。只有脚本写这个文件，Agent 不直接修改。

```json
{
  "requirement_id": "REQ-20261225-trash-auto-cleanup-1024",
  "status": "running",
  "stage": "verification",
  "flags": { "has_ui": true, "tech_grade": "standard", "existing_code": true },
  "build_commit": "3f2a9c1",
  "knowledge_commit": "9b31e07",
  "warnings": [],
  "attempts": { "tech-design": 1, "design-challenge": 1, "verification": 2, "fix": 1 },
  "pause": null,
  "history": [
    { "at": "2026-12-25T10:02:11+08:00", "stage": "entry", "result": "pass" },
    { "at": "2026-12-25T11:40:05+08:00", "stage": "verification", "result": "fail", "reason": "D-003 P0" }
  ]
}
```

`status` 取值：`running`（运行中）、`paused`（暂停等人）、`awaiting-decision`（准出建议和经验候选已交出，等放行决定）、`aborted`（人工终止）。

`knowledge_commit` 是启动时 `.volvra/knowledge/` 最近一次提交的提交号，项目没有知识库时为 `null`。`warnings` 记录入口门禁的警告，例如存量项目缺少生效的项目画像。

## 5. 阶段回执

每个阶段的子 Agent 完成工作后，除了各技能规定的产物，还要写一份回执：`workspace/<需求标识>/flow/receipts/<阶段>-<第几次>.json`。脚本只根据回执和产物判断，不根据子 Agent 在对话里的说法判断。

```json
{
  "stage": "verification",
  "attempt": 2,
  "owner": "volvra-qa-owner",
  "commit": "3f2a9c1",
  "verdict": "fail",
  "artifacts": ["quality/acceptance-test.md", "quality/volvra-code-review.md", "quality/defects.md", "quality/retest.md"],
  "skipped": [{ "skill": "volvra-device-testing", "reason": "会话环境没有真机，列为未验证" }],
  "blocking_issues": [{ "id": "D-003", "severity": "P0", "source": "quality/defects.md" }],
  "human_decisions": [],
  "isolation": "isolated"
}
```

字段说明：

- `verdict`：`pass`、`fail` 或 `needs-human`。`fail` 走打回路径，`needs-human` 转为暂停。
- `human_decisions`：本阶段产生的、需要人拍板的事项，每项写摘要和简报位置。非空时，脚本把流程转为暂停，与 `verdict` 无关。
- `isolation`：要求隔离的阶段必须填写，取值为 `isolated` 或 `degraded`。`degraded` 的含义见第 9 节。

## 6. 门禁规则

### 6.1 每个阶段都检查

1. 回执存在，字段齐全，`stage` 和 `attempt` 与状态文件一致。
2. `artifacts` 中列出的文件都存在且非空，并且覆盖了该阶段的必须产出。
3. 回执的 `verdict` 与产物中的结论行一致。比如独立审查报告写“审查结论：打回”，回执就不能是 `pass`。结论行的匹配规则写在 `stages.json` 中。
4. 要求隔离的阶段，`isolation` 字段必须存在。
5. 跳过的技能都写了理由。

### 6.2 阶段专属检查

| 阶段 | 检查内容 |
| :--- | :--- |
| `entry` | PRD 头部状态为“已确认”；PRD 评审结论为“可交付”或“修改后交付”；`has_ui` 为真时产品 H5 原型（`prototype/index.html`、`prototype/prototype-brief.md`）存在；第 9 节“验收要点”至少引用一条条款编号；第 8 节每条待决事项的“当前假设”非空 |
| `tech-design` | 回执写明定级（轻量、标准或完整）；定级为完整时，`human_decisions` 不能为空 |
| `implementation`、`fix` | 回执中的提交号可以用 `git cat-file -e` 找到；`build-readiness.md` 中写的提交号与回执一致 |
| `verification` | 回执提交号与状态文件中的 `build_commit` 一致；PRD 第 9 节引用的每个条款编号，在 `acceptance-test.md` 中都有“通过、未通过、未验证”之一的结果；存在未关闭的 P0，或者存在阻塞准出的 P1 时，`verdict` 必须为 `fail` |
| `ux-review` | 走查结论不是“阻断发布”；可用性走查的 `isolation` 已填写 |
| `product-acceptance`、`release-gate` | 产物中的版本标识与 `build_commit` 一致；准出建议为三种之一 |

第 6.2 节的条款编号检查，是“自动验收”的硬性兜底：PRD 中每条要求验收的条款，都要有明确结果，“未验证”也要写出来，不能漏掉。

## 7. 脚本命令

| 命令 | 作用 |
| :--- | :--- |
| `flow.py start <需求标识> --ui \| --no-ui [--existing-code]` | 校验需求标识格式，执行入口门禁，创建状态文件和需求分支。`--ui` 或 `--no-ui` 必须指定，由总控 Agent 判断后传入 |
| `flow.py next <需求标识>` | 输出下一阶段的 JSON：执行者、技能、输入文件路径、必须产出、回执路径、是否需要隔离；需要上下文包时加 `knowledge`，其中的 `command` 由总控在派发前运行 |
| `flow.py complete <需求标识> <阶段>` | 执行门禁检查，根据结果推进、打回或暂停；检查不通过时返回非零退出码并列出原因 |
| `flow.py pause <需求标识> --reason <原因>` | 总控 Agent 主动暂停，比如子 Agent 报告无法继续 |
| `flow.py resume <需求标识> --decision <决定文件>` | 人做出决定后恢复流程，决定记录追加到 `flow/decisions.md` |
| `flow.py status <需求标识>` | 输出当前状态和历史 |
| `flow.py report <需求标识>` | 生成流程汇总：指标、各阶段结论、跳过的技能、已作出的人工决定、使用的假设、降级的隔离 |
| `flow.py metrics <需求标识>` | 输出 JSON 格式的需求指标：总耗时、人工等待、各阶段耗时、门禁不通过与打回次数、暂停次数、人工决定数、一次通过率 |

除了 `start` 会创建需求分支，所有命令只读写 `workspace/<需求标识>/flow/` 和读取各团队产物，不调用任何 Agent 平台的接口。

## 8. 总控 Agent 的行为

总控 Agent 按下面的循环执行，直到状态变为 `paused`、`awaiting-decision` 或 `aborted`：

1. 运行 `flow.py next`，取得下一阶段。
2. 为该阶段新开一个子 Agent，指定对应的团队 Owner。派发内容只包括：需求标识、要执行的技能、输入文件路径、必须产出和回执路径。
3. 子 Agent 完成后，运行 `flow.py complete`。
4. 门禁不通过时，把脚本输出的原因原样交给同一阶段的新子 Agent 补齐，同一阶段的补齐次数计入重试次数。
5. 状态变为 `paused` 时，把暂停原因和简报位置告诉用户，然后停止，等待用户答复后运行 `flow.py resume`。

总控 Agent 必须遵守：

- 不向子 Agent 转述其他阶段的推理过程或总结。下游需要的信息都在产物文件中，独立性要求高的阶段尤其如此。
- 不修改任何团队的产物和回执。
- 不跳过 `flow.py complete`，不在门禁不通过时自行推进。

## 9. 暂停交人

以下情况，流程暂停：

- 任何阶段回执的 `human_decisions` 非空。来源包括各团队 Owner 定义中“交给人决定的事项”，例如单向门决定、新增第三方依赖、修改已确认的 Spec。
- 技术方案定级为完整级。
- 体验团队或工程团队退回产品团队的规则缺口或 Spec 歧义。
- 严重度存在争议。
- 重试超过上限：方案挑战回环 2 次，验证与修复回环 3 次，单阶段门禁补齐 2 次。

暂停时，需要人拍板的事项按产品团队的 `volvra-decision-brief` 格式整理，写清场景、选项和代价。

隔离降级不单独触发暂停。要求隔离的阶段如果无法派生子 Agent，只能在同一会话中执行，此时回执填 `degraded`，产物顶部注明“未完全隔离上下文，可信度受限”，准出评估把它列为未验证缺口。这与质量团队 Owner 定义中的现有规则一致。

## 10. 平台适配

| 平台 | 读取 Owner 的位置 | 派生子 Agent | 说明 |
| :--- | :--- | :--- | :--- |
| Cursor | `.claude/agents/` | 支持 | 用子 Agent 工具指定 Owner 类型 |
| Claude Code | `.claude/agents/` | 支持 | 同上 |
| Codex | `.codex/agents/*.toml` | 待验证 | 需要确认当前版本的子 Agent 能力 |
| WorkBuddy | `.codebuddy/agents/` | 待验证 | 需要确认当前版本的子 Agent 能力 |

不支持子 Agent 的平台，总控 Agent 在同一会话中串行执行各阶段，门禁检查照常进行，要求隔离的阶段按第 9 节降级处理。

各平台都需要本机能运行 Python 3.10 及以上版本。

## 11. 已确认的决定

| 编号 | 问题 | 决定 |
| :--- | :--- | :--- |
| 1 | 总控 Agent 放在哪里 | 放在 `teams/delivery-flow/`，沿用现有 Owner 的链接规则 |
| 2 | 重试上限 | 方案挑战回环 2 次，验证与修复回环 3 次，单阶段门禁补齐 2 次 |
| 3 | 隔离降级时是否继续 | 继续执行，准出报告中列为未验证缺口 |
| 4 | 代码提交位置 | 每个需求一个分支：`artifact/<需求标识>` |
| 5 | 测试规划与技术方案是否并行 | 初期串行 |

### 11.1 需求标识格式

需求标识格式为 `REQ-<日期>-<需求英文名>-<需求ID>`，例如 `REQ-20261225-trash-auto-cleanup-1024`：

- `<日期>`：立项日期，格式 `yyyyMMdd`。是否需要精确到时分，待确认。
- `<需求英文名>`：英文小写，单词之间用短横线连接。
- `<需求ID>`：需求管理系统中的编号。

同一需求的 `workspace/<需求标识>/` 目录、`artifact/<需求标识>` 分支，都使用这个标识，第一次确定后不再更改。`flow.py start` 会校验标识格式。

该格式只适用于进入需求自动工作流的需求，即 `flow.py start` 接受的需求标识。其他文件中“需求标识用英文小写加短横线”的规则不变，不需要同步修改。

需求的产物目录仍是 `workspace/<需求标识>/`，不改为 `artifacts/`。

## 12. 实施状态

已实现：

- `teams/delivery-flow/stages.json`：阶段定义、结论行取值、回环上限。
- `teams/delivery-flow/scripts/flow.py`：状态机和门禁，命令见第 7 节，另有 `abort`。
- `teams/delivery-flow/scripts/test_flow.py`：门禁测试，运行 `python -m unittest discover -s teams/delivery-flow/scripts`。
- 接入项目知识库：入口固定 `knowledge_commit` 并给出画像警告，`next` 输出上下文包命令，`complete` 核对投递清单的版本，`release-gate` 之后新增 `knowledge-capture` 阶段。设计见 `docs/design/data-layer.md`。
- `teams/delivery-flow/volvra-flow-owner.md`：总控 Agent 定义，已通过符号链接接入 `.agents/agents/`，并新增 `.codex/agents/volvra-flow-owner.toml`。
- `AGENTS.md`：补充总控的位置说明。

与设计的差异和未完成项：

- 阻塞级待决事项是否已有决定，当前无法机器检查。PRD 模板的待决表没有“决定”列，脚本只检查“当前假设”非空。
- 结论行的匹配模式来自各技能的描述，还没有用真实产出验证。试跑时需要校对 `stages.json` 中的 `pattern` 和取值。
- 流程要求的 `REQ-` 格式与 `volvra-prd-writing` 等技能中“英文小写加短横线”的示例不一致。走流程的需求，PRD 目录需要用 `REQ-` 格式命名，否则入口门禁找不到 `workspace/<需求标识>/prd.md`。是否修改这些技能的示例，待确认。
- Codex 和 WorkBuddy 的子 Agent 能力尚未验证，见第 10 节。

## 13. 实施步骤

1. 编写 `stages.json` 和 `flow.py`，用构造的产物文件为每条门禁规则写测试。
2. 编写 `volvra-flow-owner.md`，在 `.agents/agents/` 下加链接，在 `.codex/agents/` 下加 TOML 入口，更新 `AGENTS.md`。需求标识格式只在 `flow.py` 中校验，其他文件不需要同步修改（见第 11.1 节）。
3. 选一个小需求在 Cursor 中完整跑一遍，记录门禁误判和团队产物格式不一致的地方。
4. 根据试跑结果，调整结论行匹配规则和各团队技能中的产物约定。
5. 在 Codex 和 WorkBuddy 中各试跑一次，确认子 Agent 能力并更新第 10 节。
