# 需求自动工作流设计

> 已确认 ｜ 2026/12/26

## 1. 运行模式与输入

在主会话选择 `volvra-flow-owner`。两个模式共享独立评审、质量门禁、打回修复、技术决策档案和交付标准。

| 调用示例 | 运行方式 |
| --- | --- |
| `volvra-flow-owner 给订单列表增加导出功能` | 默认半自动。先澄清需求，确认规格和产品原型后再设计。确认最终 UX/UI 后自动执行工程、质量和验收 |
| `volvra-flow-owner --auto 按原始 PRD 和附件设计稿实现订单导出` | 全自动。AI 记录关键假设、取舍和依据。独立评审和设计自检通过后继续，不设常规人工确认 |

一句话、原始 PRD、完整规格书、原型、正式稿和风格参考可以组合提供。总控保留 `sources/` 原件，产品团队按缺口完善工作副本。产品原型验证功能、流程和规则。体验设计确定完整交互和最终视觉。无界面需求跳过原型、体验设计、UI 还原测试和体验走查，半自动只确认需求。

无论模式如何，代码留在 `artifact/<需求标识>` 分支。自动交付到准出建议和经验候选，正式合入、发布、放行和知识入库由人决定。总控一次只调度一个需求。

### 设计来源

先判断用户提供的是本次正式设计稿还是风格参考。正式稿存 `sources/design/`，参考材料存 `sources/reference/`。不能复制的外部稿保留链接、版本和采用范围，执行者须核实可读性。

| 条件 | 派发的 `design.strategy` | 工作方式 |
| --- | --- | --- |
| 有正式稿 | `provided` | 保留设计意图，核对规格并补齐缺失页面和状态。仅有视觉稿要补齐交互。仅有交互或局部稿还要补齐视觉 |
| 无稿，存量产品 | `existing` | 从知识库、组件、Token、已有页面及代码提取规范 |
| 无稿，新产品，已有偏好 | `preference` | 按截图、指定产品、文字偏好或自由发挥授权设计，不重复询问 |
| 无稿，新产品，无偏好 | 全自动 `autonomous`，半自动 `preference` | 全自动根据产品、用户及场景建立视觉和组件体系。半自动在需求确认后先收集偏好，只在最终设计完成时确认 |
| 纯文案等无需视觉设计 | `skip` | 保留交互稿和规格，明确跳过视觉稿的理由 |

`--project new|existing` 表示产品类型。省略时以是否传入 `--existing-code` 推断，改动代码与沿用设计规范不一致时单独指定。`--design-input both|visual|interaction|partial` 表示正式稿覆盖范围。前两种默认 `visual_source=external`，记录视觉规格和采用说明。其余默认 `h5`，同时产出高保真视觉稿和规格。已有风格传 `--style`，纯文案可传 `--visual-source skip`。

移动端采用 H5 视觉稿时，在同一份 `experience/visual-design.html` 里提供多屏切换、并排对比、主题、字号和无障碍预览。体验团队按[移动端预览与验收](../../teams/experience-polish/standards/visual-fidelity-standard.md#四移动端预览与验收)自检，在 `experience/a11y-adaptation-report.md` 中区分网页模拟与设备实测。复用完整外部视觉稿时，在规格中引用画板并补充适配规则。评审沿用原有 UX 确认步骤。

## 2. 总体结构

![需求自动工作流](../diagrams/requirement-flow/requirement-flow.svg)

[查看交互版](../diagrams/requirement-flow/requirement-flow.html)

图中展示有界面需求的主要路径。完整阶段及适用条件见下表。无界面需求从入口进入技术方案，质量验证后直接做产品验收。新需求采用标准级或完整级方案时，先进行独立工程评审，再由质量团队独立挑战。轻量方案跳过这两个阶段。

系统由四部分组成：

| 部分 | 形态 | 职责 | 位置 |
| :--- | :--- | :--- | :--- |
| 流程总控 | 技能 | 在主会话查询下一步，安排执行，提交门禁，向用户转达待决事项 | `delivery-flow/skills/volvra-flow-owner/SKILL.md` |
| 状态与门禁脚本 | Python 3.10+，只用标准库 | 保存流程状态，决定下一阶段，校验回执和产物，记录重试次数 | `delivery-flow/scripts/flow.py` |
| 阶段定义 | JSON | 每个阶段的执行者、技能、执行条件、必须产出和通过条件 | `delivery-flow/stages.json` |
| 团队 Owner | 技能 | 定义职责、专业技能路由和交付标准，可由主会话或通用子代理加载 | `teams/<团队>/skills/volvra-<名称>-owner/SKILL.md` |

脚本决定能否进入下一步。执行者按团队技能完成阶段并写回执。主会话回到调度后，不代改产物或回执。

`stages.json` 中的 `owner` 指定团队技能。`subagent_owners` 列出默认委派的团队，当前为工程和质量。阶段的 `isolation` 独立控制隔离要求。

## 3. 阶段定义

产出路径相对于 `workspace/<需求标识>/`。表中“隔离”表示是否校验隔离回执。具体执行方式见第 8 节。

| 阶段 | 执行者 | 执行的技能 | 执行条件 | 必须产出 | 通过条件 | 隔离 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `entry` 入口门禁 | 脚本 | 无 | 总是 | `prd.md`、`prd-review.md`，按需检查分析、澄清和封存的原意。界面需求另交 `prototype/index.html`、`prototype/prototype-brief.md` | 见第 6 节入口门禁 | — |
| `ux-design` 体验设计 | 体验 Owner | 交互设计、界面文案、视觉设计、无障碍；按需加动效和设计系统 | `has_ui` 为真 | `experience/interaction-prototype.html`、`experience/interaction-spec.md`、`experience/ux-copy.md`、`experience/a11y-adaptation-report.md` | 另按视觉来源交视觉规格及适用的 H5 视觉稿。半自动等待 UX/UI 确认 | 否 |
| `tech-design` 技术方案 | 工程 Owner | 调查、技术方案、代码设计和适用的接口设计 | 总是 | `engineering/volvra-tech-design.md`、`engineering/code-design.md`，改已有代码时加 `engineering/investigation.md` | 定级并校验关键决策和检查计划。脚本生成决策档案 | 否 |
| `tech-review` 工程评审 | 工程 Owner | 独立工程架构评审 | 启用了 `design_guards` 的标准级或完整级方案 | `engineering/tech-review.md` | 明确通过，按编号核对决定及依据 | 是 |
| `design-challenge` 方案挑战 | 质量 Owner | 方案挑战 | 定级为标准级或完整级 | `quality/design-challenge.md` | 结论为“通过”或“有条件通过”，无被推翻的当前决定 | 是 |
| `test-planning` 测试规划 | 质量 Owner | 测试策略、测试用例设计 | 总是 | `quality/volvra-test-strategy.md`、`quality/test-cases.md` | 策略可交出或修改后交出。新需求须覆盖验收条款并登记取证类型 | 否 |
| `test-case-review` 用例评审 | 独立质量评审者 | 测试用例设计中的评审步骤 | 启用 `quality` 的需求 | `quality/test-cases-review.md` | 先独立列风险再核对本版用例，需修改时退回测试规划 | 是 |
| `implementation` 实现 | 工程 Owner | 功能开发、单测、简化、自审 | 总是 | `engineering/simplification.md`、`engineering/volvra-code-review.md` | 度量符合工程基线，自审可合入 | 否 |
| `engineering-review` 工程代码评审 | 独立工程评审者 | 复核设计、可读性、维护成本和并发风险 | 新流程每次实现或修复后 | `engineering/engineering-review.md` | 独立复核本轮提交，阻塞项逐一解决 | 是 |
| `build-check` 提测检查 | 工程 Owner | 合入检查、命令取证、工程自测 | 新流程工程代码评审通过后 | `engineering/build-readiness.md` 和执行原件 | 同一提交的必需检查均通过 | 否 |
| `verification` 独立验证 | 质量 Owner | 准入核对、独立代码审查、验收测试，按风险安排专项测试，收到修复后先复验 | 总是 | `quality/volvra-code-review.md`、`quality/acceptance-test.md`，有缺陷时加 `quality/defects.md`，待复验时加 `quality/retest.md` | 见第 6 节验证门禁 | 是 |
| `fix` 缺陷修复 | 工程 Owner | 修复、回归保护、简化、自审 | 验证或体验走查不通过 | 同实现阶段，另交逐单修复依据 | 产生新提交，重走工程代码评审和提测检查 | 否 |
| `ux-review` 体验走查 | 体验 Owner | 先盲测可用性，再核对设计还原度 | `has_ui` 为真 | `experience/volvra-design-fidelity-review.md`、`experience/usability-walkthrough-report.md` | 没有 P0，P1 记入准出报告 | 可用性走查需要隔离 |
| `product-acceptance` 产品验收 | 产品 Owner | 对照原始需求、澄清和决定记录验收 | 总是 | `acceptance.md` | 绑定当前提交号，阻塞项交质量团队复核 | 否 |
| `quality-review` 质量交付验收 | 独立质量评审者 | 质量交付验收 | `quality.version=2` | `quality/delivery-review.md` | 逐项复核八个维度，任一阻塞退回验证 | 是 |
| `release-gate` 准出评估 | 质量 Owner | 准出评估 | 总是 | `quality/volvra-release-gate.md` | 建议为三种之一，评估版本与当前提交号一致；建议不放行时也进入下一阶段 | 否 |
| `knowledge-capture` 经验沉淀 | 知识 Owner | 经验沉淀 | 总是 | `knowledge/candidates.md` | 回执为通过 | 否 |
| `done` 等待放行决定 | 人 | 无 | 总是 | 无 | 人给出放行决定 | — |

补充说明：

- `has_ui` 在 `entry` 阶段确定。启动时由用户指定；未指定时由主会话根据 PRD 判断，并写入状态文件，需求修订后重新判断。
- 部分技能允许把结论写进合并请求评论。在流程中，所有结论统一写成文件，方便脚本校验。
- 会话里通常没有真机。真机测试在会话中做不了时，标为“未验证”，由准出评估作为缺口列出，不能写成通过。
- 目标项目有 `.volvra/knowledge/` 时，`stages.json` 中声明了 `knowledge_domains` 的阶段会收到上下文包 `context/<阶段>.md`。投递规则见 `docs/design/data-layer.md` 第 9 节。

## 4. 状态文件

每个需求一个状态文件：`workspace/<需求标识>/flow/state.json`。只有脚本写这个文件，Agent 不直接修改。

```json
{
  "requirement_id": "REQ-20261225-trash-auto-cleanup-1024",
  "mode": "auto",
  "revision": 0,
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

`mode` 在准备需求时固定为 `semi` 或 `auto`，暂停、恢复、修订和跨会话继续都沿用原值。旧版在途状态没有 `mode`，`next` 返回 `legacy` 并沿用旧门禁，不补造确认及历史证据。上例只展示关键字段。

`status` 取值包括 `preparing`（产品准备或需求修订）、`running`（运行中）、`paused`（暂停等人）、`awaiting-decision`（准出建议和经验候选已交出，等放行决定）、`aborted`（人工终止）。

`knowledge_commit` 固定首次启动时知识库最近一次提交。普通修订不刷新。只有经负责人决定，执行 `revise <需求标识> requirements --refresh-knowledge --reason <依据>` 才能换版重走需求确认，详见[项目知识分层与维护](knowledge-lifecycle.md)。现有入口要求项目画像已生效、基线可查、测试环境通过或明确不适用。缺少必要前置条件时应先补齐，全自动也不代替人批准项目画像。工程基线未验证的提示记入 `warnings`。

## 5. 阶段回执

阶段执行者提交产物并写入 `workspace/<需求标识>/flow/receipts/<阶段>-<第几次>.json`。两种执行方式使用同一份回执格式。`owner` 始终填团队技能名，`attempt` 沿用本次 `next` 返回的值。

```json
{
  "stage": "verification",
  "attempt": 2,
  "revision": 0,
  "decision_updates": [{"id":"TD-001","result":"unverified","cause":"unknown","summary":"修复前无法验证选择","evidence":"quality/defects.md D-003","defects":["D-003"]}],
  "owner": "volvra-qa-owner",
  "commit": "3f2a9c1",
  "verdict": "fail",
  "artifacts": ["quality/acceptance-test.md", "quality/volvra-code-review.md", "quality/defects.md"],
  "skipped": [{ "skill": "volvra-device-testing", "reason": "会话环境没有真机，列为未验证" }],
  "blocking_issues": [{ "id": "D-003", "severity": "P0", "source": "quality/defects.md", "open": true }],
  "human_decisions": [],
  "isolation": "isolated"
}
```

技术方案回执交 `technical_decisions`。后续收到 `decision_field=decision_updates` 的阶段按编号追加结果、归因和证据。脚本生成两份可重建的档案，保留原始选择、修订理由、构建和验证历史。未验证的选择不计入成功。字段和完整示例见[技术决策档案](technical-decisions.md)。

`next` 返回 `quality` 时，按[用例评审与缺陷追踪](quality-gates.md)补齐交接材料。独立评审先看 `inputs`，写完风险再看 `review_inputs`。验证时 `blocking_issues` 只登记新单。工程按 `quality.fix_ids` 逐单提交 `fixes`，质量按 `quality.retest_ids` 逐单给出结论。旧需求沿用原有交接方式。

`quality.version=2` 时，按[质量团队交接与验收](quality-delivery.md)登记专业任务及会话标识。`next` 列出本轮可执行任务，报告和上游摘要均匹配后才能完成交接。产品验收后独立复核，通过后才进入准出评估。

收到 `design_guards.review_guide` 时，按[红线独立审查](red-line-review.md)提交范围报告、各项专项报告和独立复核结论。任一红线阻塞，准出只能建议不放行。

字段说明

- `verdict`：`pass`、`fail` 或 `needs-human`。`fail` 走打回路径，`needs-human` 转为暂停。
- `human_decisions`：本阶段产生的、需要人拍板的事项，每项写摘要和简报位置。非空时，脚本把流程转为暂停，与 `verdict` 无关。
- `isolation`：要求隔离的阶段必须填写，取值为 `isolated` 或 `degraded`。`degraded` 的含义见第 9 节。

## 6. 门禁规则

新需求按[工程质量门禁](engineering-quality.md)登记基线、审查代码和归档命令。轻量方案也要隔离评审实际代码。未启用 `engineering` 的在途流程沿用原产物，开发和修复在本阶段交提测说明，直接转验证。

新需求派发 `design_guards`，按[技术方案与红线门禁](design-guards.md)判断新建、存量或混合范围。核对红线、技术预研、产品埋点、技术观测和故障应对的必要性与成本。独立工程评审和质量挑战无法隔离时提交 `needs-human`。必验决定须由测试规划覆盖，P0 用例或必验决定缺少当前构建证据时不得有条件放行。

### 6.1 每个阶段都检查

1. 回执存在，字段齐全，`stage`、`attempt` 及 `revision` 与状态一致。首次未修订时可省略 `revision`。
2. 检查本阶段必须产出的文件存在且非空。启用文档历史后，回执须列齐本次派发的 `artifacts`，包括适用的专项报告。脚本生成的 `generated_artifacts` 无需人工预写或声明。
3. 回执的 `verdict` 与产物中的结论行一致。比如独立审查报告写“审查结论：打回”，回执就不能是 `pass`。结论行的匹配规则写在 `stages.json` 中。
4. 要求隔离的阶段，`isolation` 字段必须存在。
5. 跳过的技能都写了理由。

### 6.2 阶段专属检查

| 阶段 | 检查内容 |
| :--- | :--- |
| `entry` | 半自动接受“待确认”，全自动接受“AI 已确认”，两者均接受“已确认”。评审结论为“可交付”或“修改后交付”。评审明确标注未隔离时拒绝启动。`has_ui` 为真时产品 H5 原型（`prototype/index.html`、`prototype/prototype-brief.md`）存在。第 9 节“验收要点”至少引用一条条款编号，第 8 节每条待决事项的“当前假设”非空 |
| `tech-design` | 回执写明定级并提交关键决策。仅确无关键取舍的轻量方案允许写空列表并注明原因。完整级仍需独立挑战，按执行授权决定是否暂停 |
| `implementation`、`fix` | 提交绑定简化、自审和度量。工程评审或提测打回后必须交新提交 |
| `engineering-review`、`build-check` | 隔离身份、评审结论、工程自测、命令状态和日志摘要与当前提交一致 |
| `verification` | 提交号匹配 `build_commit`，PRD 第 9 节条款均有结果。新需求还校验各次执行原件、判定表和适用的专项报告。用例失败、不稳定或有未关闭的阻塞问题时回执填 `fail` |
| `ux-review` | 走查结论不是“阻断发布”；可用性走查的 `isolation` 已填写 |
| `product-acceptance`、`release-gate` | 产物中的版本标识与 `build_commit` 一致；准出建议为三种之一 |

入口只认最后一条评审记录中的结论、隔离情况和需求修订号。存在澄清记录时还检查问答、阻塞项和 PRD 引用。具体格式、旧文件名和历史恢复见[交付文档与历史](document-history.md)。

PRD 中每条要求验收的条款都要有明确结果，“未验证”也要写出来。

## 7. 脚本命令

| 命令 | 作用 |
| :--- | :--- |
| `flow.py prepare <需求标识> [--auto]` | 产品分析前固定模式。已有完整材料也可直接 start |
| `flow.py preflight [需求标识] [--ui] [--auto]` | 只读检查项目和适用的入口材料 |
| `flow.py start <需求标识> --ui \| --no-ui [--auto] [--existing-code]` | 校验入口并切换到需求分支，分支不存在时创建。沿用已保存的模式。设计参数见第 1 节 |
| `flow.py next <需求标识>` | 返回团队技能名与路径、执行方式、隔离要求、专业技能、输入、产物和回执路径。需要上下文包时带 `knowledge.command` |
| `flow.py evidence <需求标识> <用例编号> ...` | 在验证阶段执行测试或导入证据。参数和归档要求见[测试取证](test-evidence.md) |
| `flow.py evidence-report <需求标识>` | 核对原件并重建 `quality/evidence/` 下的清单、判定表和离线报告。准出时脚本再次核验，旧需求不追补 |
| `flow.py complete <需求标识> <阶段>` | 执行门禁检查，根据结果推进、打回或暂停；检查不通过时返回非零退出码并列出原因 |
| `flow.py pause <需求标识> --reason <原因>` | 缺少输入或执行环境不具备时暂停 |
| `flow.py resume <需求标识> [--confirm <类型>] --decision <决定文件>` | 按暂停类型恢复，UTF-8 答复追加到 `flow/decisions.md` |
| `flow.py revise <需求标识> <目标> --reason <原因>` | 修订需求、体验或技术方案，作废受影响的结果，保留原档案 |
| `flow.py engineering-check <需求标识> --kind <检查项> --environment <环境> -- <命令及参数>` | 在独立副本中执行已登记的单项检查，保存退出码和原始日志 |
| `flow.py status <需求标识>` | 输出当前状态和历史 |
| `flow.py report <需求标识>` | 列出当前交付文件、指标、阶段历史、跳过的技能和人工决定 |
| `flow.py history <需求标识> [--path <相对路径>]` | 查询文档记录编号、修订号、交付阶段、轮次、结论和文件摘要 |
| `flow.py restore <需求标识> <记录编号> --output <新目录> [--path <相对路径>]` | 校验并导出指定记录，保留当前文件与流程状态 |
| `flow.py metrics <需求标识>` | 输出 JSON 格式的需求指标：总耗时、人工等待、各阶段耗时、门禁不通过与打回次数、暂停次数、人工决定数、一次通过率 |
| `flow.py quality-feedback <需求标识> --file <反馈.json>` | 登记已核实的上线反馈。`metrics` 与 `report` 展示最新累计快照，保留历史和原准出建议 |

在目标项目根目录运行 `python <Volvra目录>/delivery-flow/scripts/flow.py <命令>`，或在命令前加 `--root <项目根目录>`。流程状态保存在 `workspace/<需求标识>/flow/`。脚本不调用宿主的代理接口。

`start` 只自动切换到同一提交。若当前 HEAD 游离、`workspace/` 外有未提交的已跟踪改动，或目标分支指向其他提交，先按提示核对并保存工作。工程及验证任务派发的 `target_branch` 是本需求的目标分支。收到 `branch-required` 时检查 `git status` 和提交位置，切回目标分支后重跑 `next`。切错分支不消耗门禁重试次数，提交仍须与回执一致。

## 8. 主会话如何调度

主会话运行 `flow.py next`。已有状态文件时从这里继续，不重复启动。收到 `prepare` 后按模式补齐产品材料并运行 `start`。收到 `run-stage` 后，先按原命令运行可选的 `knowledge.command`，再按 `execution` 安排本次任务。

| `execution` | `isolation` | 默认阶段 | 执行方式 |
| :--- | :--- | :--- | :--- |
| `inline` | `false` | 体验设计、产品验收、经验沉淀 | 主会话读取 `owner_skill`，完成指定的专业技能 |
| `subagent` | `false` | 技术方案、测试规划、实现、修复、准出评估 | 委派给通用子代理，宿主不支持时可在主会话执行 |
| `subagent` | `true` | 方案评审与挑战、用例评审、工程代码评审、独立验证、体验走查、质量交付验收 | 使用不继承父对话的新上下文，按任务限制输入，回执记录隔离结果 |

`owner_skill` 是插件或仓库中团队技能的绝对路径。执行者先读该文件，再执行 `skills` 中的专业技能。委派时传入项目根目录、授权范围、模式、修订版本与意见、适用的决定、设计来源、决策字段和编号、阶段任务、所需文件路径、产物和回执要求，不转述作者推理。子代理直接执行任务，避免重复委派。

独立性还取决于收到的材料。启动前的 PRD 评审另开独立上下文，先封存原始需求再读 PRD。质量审查先独立列风险。体验走查先用目标、场景和构建完成盲测，报告写完后才提供设计稿和其余输入，完成还原走查。

两种方式都由执行者写回执，主会话运行 `flow.py complete`。按返回的 `next` 继续。需要补齐时，保留原始错误并使用新的轮次、回执路径和执行方式。状态为 `paused` 时交用户决定，收到决定再运行 `resume`。遇到 `awaiting-decision` 或 `aborted` 时停止。

## 9. 确认、修订和异常恢复

半自动流程即使复用“已确认”的 PRD 也要核对本次范围和原型。展示 `pause.artifacts`，用户明确同意后，用 `resume --confirm requirements` 或 `resume --confirm ux`，并用 `--decision` 提供本次答复。遇到 `style` 用相同命令提交偏好，不把它当成最终设计确认。普通恢复、错误类型或空答复不能替代确认。

两种模式都在入口和各阶段登记文档历史。确认、派发和阶段完成前核对需求、正式稿、UX 和技术方案。收到 `revision-required` 时，按 `changed_files` 和 `affected_stages` 核对差异。误改可用 `restore` 导出原稿后恢复。有意修改按下表处理。未启用文档历史的在途需求继续使用 `flow/baselines/<修订号>/`。

| `revise` 目标 | 后续动作 |
| --- | --- |
| `requirements` | 重新进入产品准备，修改规格及适用的原型，重新独立复核。评审文件增加一行“需求修订：N”，N 为当前 `revision`。重新运行 start |
| `ux` | 保留已确认需求，重新设计、自检。半自动再确认设计。正式稿覆盖范围变化时加 `--design-input both\|visual\|interaction\|partial\|none`，也可更新 `--visual-source` 和 `--style` |
| `tech` | 关键技术选择改变时保留产品与体验成果，重新提交方案和修订理由，按定级重跑挑战，避免把新方案的证据记到旧方案 |

修订后仅展示影响范围及变化，原轮次和历史保留。新回执沿用 `next.revision`，不能拿已作废的构建继续验收。

只补交完整视觉稿时，先把稿件或版本说明放进 `sources/design/`，再运行 `flow.py revise <需求标识> ux --design-input visual --reason "补交视觉稿"`。撤回全部正式稿时先移走文件，再指定 `--design-input none`。若业务规则或用户流程也改变，先修订需求。

准出建议为“不放行”时仍继续沉淀经验。`knowledge-capture` 首次失败后可补交一次，连续两次失败则暂停。处理原因后用 `resume` 继续沉淀，已完成的准出评估保留。只有沉淀通过后才进入 `awaiting-decision`。

两种模式都可因缺少环境、账号或授权、关键冲突无法消解、超过重试上限等阻塞暂停。完整级方案先独立完成分析和存档，逐项核对难以撤回的操作是否有授权。授权不足时记录 `human_decisions`，用普通 `resume --decision` 处理。若同时还有固定确认，解决异常后按下一次 `next` 继续。不得用修订跳过授权。

无法委派时，优先在独立会话完成要求隔离的任务。方案评审与挑战、用例独立评审、工程代码评审、缺陷关单和质量交付验收无法隔离时提交 `needs-human`。其他允许降级的阶段填 `degraded`，在产物顶部注明“未完全隔离上下文，可信度受限”，准出评估将其列为未验证缺口。启动前的 PRD 自查不能替代独立评审。

## 10. 平台适配

主会话和通用子代理使用同一组 Owner 技能。五个团队的定义各自保存在 `teams/<团队>/skills/`，总控与阶段配置、门禁脚本同属根目录下的 `delivery-flow/`。`.agents/skills/` 只存放公共技能，WorkBuddy 通过 `.workbuddy/skills/` 读取这些公共技能。

Cursor 源清单列出公共、总控和团队技能目录。安装脚本先检查总控及各阶段的 Owner，再将技能汇总到两个宿主各自的 `skills/`。安装副本的清单只声明这个目录，`flow.py next` 仍从 `teams/` 查找各团队的源文件。

在 Volvra 根目录运行 `python scripts/install_plugin.py` 后，重载 Cursor 窗口或重启 Codex。在新会话中，Cursor 输入 `/volvra-flow-owner`，Codex 输入 `$volvra` 并选择 `volvra:volvra-flow-owner`。调用单个团队时选择对应的 Owner 技能。安装脚本将带本插件安装标记的旧入口移至 `~/.volvra/legacy-agents/<宿主>/`，保留用户自建文件。

各平台都需要本机能运行 Python 3.10 及以上版本。

## 11. 已确认的决定

| 编号 | 问题 | 决定 |
| :--- | :--- | :--- |
| 1 | 总控放在哪里 | 主会话加载 `delivery-flow/skills/volvra-flow-owner/SKILL.md` |
| 2 | 重试上限 | 方案挑战和用例评审各回环 2 次，验证打回修复 3 次，单阶段门禁补齐 2 次 |
| 3 | 隔离降级时是否继续 | 依照各阶段隔离要求执行，允许降级的阶段在准出报告中列为未验证缺口 |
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

- `delivery-flow/stages.json`：阶段定义、结论行取值、回环上限。
- `delivery-flow/scripts/flow.py`：状态机和门禁，命令见第 7 节，另有 `abort`。
- `delivery-flow/scripts/test_flow.py`：门禁测试，运行 `python -m unittest discover -s delivery-flow/scripts`。
- 接入项目知识库：入口核实已提交的画像并固定 `knowledge_commit`，`next` 输出上下文包命令，`complete` 核对投递清单的版本，`release-gate` 之后新增 `knowledge-capture` 阶段。设计见 `docs/design/data-layer.md`。
- `delivery-flow/skills/volvra-flow-owner/SKILL.md` 定义主会话调度方式。五个团队 Owner 技能负责选择并执行专业技能。
- `AGENTS.md`：补充总控的位置说明。

与设计的差异和未完成项：

- 阻塞级待决事项是否已有决定，当前无法机器检查。PRD 模板的待决表没有“决定”列，脚本只检查“当前假设”非空。
- 结论行的匹配模式来自各技能的描述，还没有用真实产出验证。试跑时需要校对 `stages.json` 中的 `pattern` 和取值。
- 仍需在各宿主中用真实需求验证委派、隔离和降级路径。

## 13. 实施步骤

1. 编写 `stages.json` 和 `flow.py`，用构造的产物文件为每条门禁规则写测试。
2. 维护总控和团队 Owner 技能，更新 `AGENTS.md`。需求标识格式只在 `flow.py` 中校验，其他文件不需要同步修改（见第 11.1 节）。
3. 选一个小需求在 Cursor 中完整跑一遍，记录门禁误判和团队产物格式不一致的地方。
4. 根据试跑结果，调整结论行匹配规则和各团队技能中的产物约定。
5. 在 Codex 和 WorkBuddy 中各试跑一次，确认通用子代理的上下文隔离能力并更新第 10 节。
