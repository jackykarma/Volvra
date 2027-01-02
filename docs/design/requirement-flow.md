# 需求自动工作流设计

> 更新于 2026/12/30

[需求澄清与验收标准](requirement-coverage.md)　[架构设计与模块详解](../html/volvra-architecture.html)　[跨模块协作全图](../html/volvra-architecture.html#module-collaboration)　[按模块查看流程图](../html/volvra-architecture.html#module-flows)　[按任务查看 Skill 协作图](../html/volvra-architecture.html#skill-flows)　[对比交付路径](../html/volvra-architecture.html#pipeline)　[按问题查方案](../html/volvra-architecture.html#case-finder)　[工程和测试如何把关](../html/volvra-architecture.html#quality-chain)　[按团队查找 Skill](../html/volvra-architecture.html#skill-index)

## 1. 运行模式与输入

项目信息已明确指定授权人且缺少许可时，先[登记入口暂停](paused-work.md#入口缺少指定授权)，核实授权后继续准备。入口、技术和验收门禁仍按原分级执行。

`prepare`、`start`、`next`、`complete`、`live-qa`、`module-check` 可以在命令末尾加 `--brief`。它只精简控制台显示。正在准备或执行时，省去进度中的重复字段、历史清单、已完成专项的计时和验证阶段已结束专项的输入细节。待执行、无效回执、解除条件、阻塞和错误继续显示。进度原件保留在 `flow/progress.md`。需要完整字段时运行普通 `next`。同一次提交返回的派发可以直接使用，不能跨异步更新、修订或提交复用。

7.0.0 起，用户照常描述问题或目标。总控先核对在途任务，调查期望和实际行为，再按[入口规则](flow-routing.md)分派。纯咨询和只要方案时不启动交付。独立 Bug 从 [QA 原版复现](bug-reproduction.md)开始，确认后走 `fix` 和独立复验。新需求按微小、局部、跨模块、高风险、系统级选择[入口材料](entry-materials.md)。微小需求用变更单，局部需求用简版规格，其余用完整规格。复用已核实界面时保留实测和体验走查，省去新原型、设计和设计确认。下文完整 PRD 与设计步骤只适用于要求这些产物的路径。

项目首次接入时，可在主会话调用 [`volvra-project-init`](../../delivery-flow/skills/volvra-project-init/SKILL.md)，无需需求标识。新项目先登记平台、知识库和测试环境。有了首个需求，`volvra-flow-owner` 可在候选画像下继续产品准备。入口材料通过检查后，按 `project_setup.new_phase=baseline` 完成工程选型、验证和画像确认。正式启动仍须通过[项目预检](engineering-quality.md)。

需求交付的两种模式共享独立评审、质量门禁、打回修复、技术决策档案和交付标准。

| 调用示例 | 运行方式 |
| --- | --- |
| `volvra-flow-owner 给订单列表增加导出功能` | 默认半自动。先澄清需求，确认规格和产品原型后再设计。确认最终 UX/UI 后自动执行工程、质量和验收 |
| `volvra-flow-owner --auto 按原始 PRD 和附件设计稿实现订单导出` | 全自动。AI 记录关键假设、取舍和依据。独立评审和设计自检通过后继续，不设常规人工确认 |

一句话、原始 PRD、完整规格书、原型、正式稿和风格参考可以组合提供。总控保留 `sources/` 原件，产品团队按缺口完善工作副本。产品原型验证功能、流程和规则。体验设计确定完整交互和最终视觉。无界面需求跳过原型、体验设计、UI 还原测试和体验走查，半自动只确认需求。

5.0 起新建的界面需求按[从原始需求到页面验收](page-fidelity.md)登记各入口。准备阶段读取 `ui_fidelity`，后续执行者读取 `fidelity`。独立评审先从原件确定预期，再对照工作稿和实现。逐页记录实际窗口和差异，修复后重验。原有确认次数不变。

需要交付代码时，两种模式都把代码留在 `artifact/<需求标识>` 分支，自动执行到准出建议和经验候选。正式合入、发布、放行和知识入库由人决定。已核实无需改动的独立 Bug 以 `no-change` 结束，不生成准出建议。总控一次只调度一个需求。

### 写 PRD 前的需求澄清

启用[需求覆盖检查](requirement-coverage.md)的简版和完整规格按本轮派发执行。版本 2 按 `coverage.parallel` 并行分析需求、存量影响和质量约束。同一技能下的原意与质量核对按 `focus` 区分，独立挑战者只读原件与项目事实，另找风险和反例。产品 Owner 收齐同一版结果后合并去重。半自动可同批提出少量互不影响的问题，逐条记答复。前一答会改变后一问时先问前一题。全自动在授权内写明假设、依据、风险和验证方法，无法消解的冲突或越权事项交总控。

团队逐项检查八个需求维度、九类异常和 17 类非功能需求，给每条承诺制定验收标准。另一位独立评审者查漏。打回时按问题补证或追问，修订后独立复核。通过后才写 PRD 和适用的原型，成稿另交独立评审。这些工作都在启动前完成，不增加正式阶段或用户确认点。微小变更、独立 Bug 和未启用检查的旧单继续按原协议交付。

### 设计来源

全自动决定何时继续，设计来源决定允许改动的内容。新单在 `ux-design` 内按[体验设计分流与评审](ux-design.md)工作。即使带 `--auto`，有正式稿也只核对原稿、补齐缺口。只有无稿的新产品才研究和试选方案。已有设计体系时沿用现有规范。

先判断用户提供的是本次正式设计稿还是风格参考。正式稿存 `sources/design/`，参考材料存 `sources/reference/`。不能复制的外部稿保留链接、版本和采用范围，执行者须核实可读性。

| 条件 | 派发的 `design.strategy` | 工作方式 |
| --- | --- | --- |
| 有正式稿 | `provided` | 保留设计意图，核对规格并补齐缺失页面和状态。仅有视觉稿要补齐交互。仅有交互或局部稿还要补齐视觉 |
| 无稿，存量产品 | `existing` | 从知识库、组件、Token、已有页面及代码提取规范 |
| 无稿，新产品，已有偏好 | `preference` | 按截图、指定产品、文字偏好或自由发挥授权设计，不重复询问 |
| 无稿，新产品，无偏好 | 全自动 `autonomous`，半自动 `preference` | 全自动根据产品、用户及场景建立视觉和组件体系。半自动在需求确认后先收集偏好，只在最终设计完成时确认 |
| 需要交互设计，已明确免做视觉稿 | `skip` | 保留交互稿和规格，记录免交理由。复用界面另按入口契约验收 |

`--project new|existing` 表示产品类型。省略时以是否传入 `--existing-code` 推断，改动代码与沿用设计规范不一致时单独指定。`--design-input both|visual|interaction|partial` 表示正式稿覆盖范围。前两种默认 `visual_source=external`，记录视觉规格和采用说明。其余默认 `h5`，同时产出高保真视觉稿和规格。已有风格传 `--style`。只有 `ui_scope=design` 可指定 `--design-input`、`--style` 或 `--visual-source`。复用界面时，脚本自动将 `visual_source` 设为 `skip`，仍按旧版对照图和约定差异检查布局与视觉。

移动端采用 H5 视觉稿时，在同一份 `experience/visual-design.html` 里提供多屏切换、并排对比、主题、字号和无障碍预览。体验团队按[移动端预览与验收](../../teams/experience-polish/standards/visual-fidelity-standard.md#四移动端预览与验收)自检，在 `experience/a11y-adaptation-report.md` 中区分网页模拟与设备实测。复用完整外部视觉稿时，在规格中引用画板并补充适配规则。评审沿用原有 UX 确认步骤。

有动效时按[动效清单与逐项核对](motion.md)交付 `experience/motion-spec.md`。新设计由体验团队在设计阶段提交，复用界面在启动前随页面契约提交。工程自查、测试用例和体验走查使用同一组编号。新设计没有动效时，在设计回执的 `skipped` 中说明理由。

## 2. 总体结构

![需求自动工作流](../diagrams/requirement-flow/requirement-flow.svg)

[查看交互版](../diagrams/requirement-flow/requirement-flow.html)

图中展开需要新设计、技术方案为标准级或完整级的新需求。工程评审与质量挑战可并行派发，按队列登记回执，收齐意见后集中修改并按原编号复核。轻量方案跳过这两项评审，见[评审与修复验证](design-guards.md#一轮评审和修复验证)。复用界面、无界面和独立 Bug 的差异见[交付路径对比](../html/volvra-architecture.html#pipeline)和第 3 节。

系统由四部分组成：

| 部分 | 形态 | 职责 | 位置 |
| :--- | :--- | :--- | :--- |
| 流程总控 | 技能 | 在主会话查询下一步，安排执行，提交门禁，向用户转达待决事项 | `delivery-flow/skills/volvra-flow-owner/SKILL.md` |
| 状态与门禁脚本 | Python 3.10+，基础命令只用标准库。核验 JPEG 等格式的图片需 Pillow | 保存流程状态，决定下一阶段，校验回执和产物，记录重试次数 | `delivery-flow/scripts/flow.py` |
| 阶段定义 | JSON | 每个阶段的执行者、技能、执行条件、必须产出和通过条件 | `delivery-flow/stages.json` |
| 团队 Owner | 技能 | 定义职责、专业技能路由和交付标准，可由主会话或通用子代理加载 | `teams/<团队>/skills/volvra-<名称>-owner/SKILL.md` |

脚本决定能否进入下一步。执行者按团队技能完成阶段并写回执。主会话回到调度后，不代改产物或回执。

`stages.json` 中的 `owner` 指定团队技能。`subagent_owners` 列出默认委派的团队，当前为工程和质量。阶段的 `isolation` 独立控制隔离要求。

## 3. 阶段定义

[阶段配置](../../delivery-flow/stages.json)定义 18 个可派发阶段。`entry` 是启动检查，`no-change` 和 `awaiting-decision` 是两种不同的结束状态。下表按当前源码的新单说明，旧单沿用建单时的协议。“总是”指进入交付的任务。产出路径相对于 `workspace/<需求标识>/`。“隔离”表示脚本是否校验隔离回执，执行方式见第 8 节。

| 阶段 | 执行者 | 执行的技能 | 执行条件 | 必须产出 | 通过条件 | 隔离 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `entry` 入口门禁 | 脚本 | 无 | 启动时 | 微小需求交 `change.md`，简版和完整规格交 `prd.md`、`prd-review.md` 及[需求覆盖材料](requirement-coverage.md)，独立 Bug 交 `bug.md`。界面任务另交 `product-intent.json`，新设计加产品原型和说明，复用界面加页面契约和对照依据 | 按 `routing.required` 和[入口材料](entry-materials.md)检查 | — |
| `bug-reproduce` 原版调查 | 质量 Owner | 原版复现、证据核验 | 独立 Bug，含产品复核后的再核实 | `quality/reproduction.md` 和原版证据 | 确认偏差后进入技术方案，符合原约定时交产品复核。证据不足先补证，核实无需改动可结束 | 是 |
| `bug-assessment` 产品复核 | 产品 Owner | 产品验收 | 原版调查判为 `expected-behavior` | `bug-assessment.md` | 新行为按需求重新分流，无需改动交 QA 再核实。不重复发起同一复核 | 否 |
| `ux-design` 体验设计 | 体验 Owner | 自主设计先研究和试选。交互、文案、视觉、无障碍，按需加动效和设计系统，有视觉任务时定稿前另派评审 | `ui_scope=design` | `experience/interaction-prototype.html`、`experience/interaction-spec.md`、`experience/ux-copy.md`、`experience/a11y-adaptation-report.md` | 按页面交 `experience/page-contracts.json` 及适用的对照图。有动效时交 `experience/motion-spec.md`。按视觉来源交视觉规格及适用的 H5 视觉稿。半自动等待 UX/UI 确认 | 否 |
| `tech-design` 技术方案 | 工程 Owner | 调查、技术方案、代码设计和适用的接口设计 | 总是 | `engineering/volvra-tech-design.md`、`engineering/code-design.md`，改已有代码时加 `engineering/investigation.md` | 定级并校验关键决策和检查计划。脚本生成决策档案 | 否 |
| `tech-review` 工程评审 | 工程 Owner | 独立工程架构评审 | 启用了 `design_guards` 的标准级或完整级方案 | `engineering/tech-review.md` | 明确通过，按编号核对决定及依据 | 是 |
| `design-challenge` 方案挑战 | 质量 Owner | 方案挑战 | 定级为标准级或完整级 | `quality/design-challenge.md` | 结论为“通过”或“有条件通过”，无被推翻的当前决定 | 是 |
| `test-planning` 测试规划 | 质量 Owner | 测试策略、测试用例设计 | 总是 | `quality/volvra-test-strategy.md`、`quality/test-cases.md` | 策略可交出或修改后交出。新需求须覆盖验收条款并登记取证类型 | 否 |
| `test-case-review` 用例评审 | 独立质量评审者 | 测试用例设计中的评审步骤 | `case_review` 为真 | `quality/test-cases-review.md`，启用 `red_line_scope` 时另交 `quality/red-line-scope.md` | 先独立列风险再核对本版用例，需修改时退回测试规划 | 是 |
| `implementation` 实现 | 工程 Owner | 功能开发、单测、简化、自审 | 新需求首次编码及其返工，独立 Bug 走 `fix` | `engineering/simplification.md`、`engineering/volvra-code-review.md` | 度量符合工程基线，自审可合入 | 否 |
| `engineering-review` 工程代码评审 | 独立工程评审者 | 复核设计、可读性、维护成本和并发风险 | 新流程每次实现或修复后 | `engineering/engineering-review.md` | 独立复核本轮提交，阻塞项逐一解决 | 是 |
| `build-check` 提测检查 | 工程 Owner | 合入检查、命令取证、工程自测 | 新流程工程代码评审通过后 | `engineering/build-readiness.md` 和执行原件 | 同一提交的必需检查均通过 | 否 |
| `verification` 独立验证 | 质量 Owner | 准入核对、独立代码审查、验收测试，按风险安排专项测试，收到修复后先复验 | 总是 | `quality/volvra-code-review.md`、`quality/acceptance-test.md`，有缺陷时加 `quality/defects.md`，待复验时加 `quality/retest.md` | 见第 6 节验证门禁 | 是 |
| `fix` 缺陷修复 | 工程 Owner | 修复、回归保护、简化、自审 | 独立 Bug 确认并通过用例评审，或验证、走查发现待修缺陷 | `engineering/simplification.md`、`engineering/volvra-code-review.md`，另交逐单修复依据 | 产生新提交，重走工程代码评审和提测检查 | 否 |
| `ux-review` 体验走查 | 体验 Owner | 先盲测可用性，再核对设计还原度 | 新设计或复用界面 | `experience/volvra-design-fidelity-review.md`、`experience/usability-walkthrough-report.md` | 没有 P0，P1 记入准出报告 | 是 |
| `product-acceptance` 产品验收 | 产品 Owner | 对照原始需求、澄清和决定记录验收 | 总是 | `acceptance.md` | 绑定当前提交号，阻塞项交质量团队复核 | 否 |
| `quality-review` 质量交付验收 | 独立质量评审者 | 质量交付验收 | `quality_review` 为真（`quality.version` 至少为 2） | `quality/delivery-review.md`，启用 `red_line_checks` 时另交 `quality/red-line-review.md` | 逐项复核八个维度，任一阻塞退回验证 | 是 |
| `release-gate` 准出评估 | 质量 Owner | 准出评估 | 总是 | `quality/volvra-release-gate.md` | 建议为三种之一，评估版本与当前提交号一致；建议不放行时也进入下一阶段 | 否 |
| `knowledge-capture` 经验沉淀 | 知识 Owner | 经验沉淀 | 总是 | `knowledge/candidates.md` | 回执为通过 | 否 |
| `awaiting-decision` 等待放行决定 | 人 | 无 | 经验沉淀通过 | 无 | 总控停止，正式放行另行决定 | — |
| `no-change` 调查结束 | 脚本 | 无 | QA 核实已修复或没有产品缺陷，且无未决事项 | 保留原版调查和适用的产品复核记录 | 不建修复单，不进入准出流程 | — |

补充说明：

- `routing.ui_scope` 决定界面范围。`design` 要求新原型、新设计和走查，`reuse` 仅复用设计，仍要走查。两者都传 `--ui`，`has_ui=true`。`none` 传 `--no-ui`，不做界面验收。`--existing-code` 必须与分流记录一致。范围改变时修订需求。
- 部分技能允许把结论写进合并请求评论。在流程中，所有结论统一写成文件，方便脚本校验。
- 暂时缺少测试真机时，限真机用例登记为“未验证”，按[遗留项台账](test-evidence.md#遗留项与自动补测)跟进。其他独立测试继续。同一条件下首次缺测后最多自动补测两次，再次未能开测时先核实条件。操作可能已经生效时只补原件。已进入后续阶段的在途需求由总控在交接时返回原构建验证，随后重新验收、复核和评估准出。
- 复验时缺设备，原单[待补测](quality-gates.md)，保留上次真实失败的对照。整页缺证时按[页面缺口](page-fidelity.md)交付。两种情况都可走完验收并建议不放行，不因缺测派修。只有核实的失败才重开原单。
- 任务已固定 `knowledge_commit` 且阶段声明了 `knowledge_domains` 时，执行 `next.knowledge.command` 组装 `context/<阶段>.md`。经验沉淀不另组包，有使用记录时接收 `knowledge/feedback.json`。详见[知识投递](data-layer.md#9-接入需求自动工作流)。

## 4. 状态文件

新单另存 `dispatch_budget`，跨阶段累计运行时间、实际返工次数和检查点。`next` 返回 `action=checkpoint` 时停止派发新任务，先检查目标是否可测、已交付成果、进程与剩余风险。核对后重读 `next`，不会改变原阶段或替代确认。旧单维持原流程。详见[整单预算与执行中断](paused-work.md#整单预算与执行中断)。

每个需求的状态保存在 `workspace/<需求标识>/flow/state.json`。只有脚本写这个文件，Agent 不直接修改。出现未验证用例后，`retest_ledger` 按修订、构建、计划轮次和用例编号记录缺口，另导出 `quality/retest-ledger.json`。调度时重查执行原件。交接时返回原构建补测会保留历史、撤销验证及后续阶段的完成标记，记一条 `retest` 事件，不计工程返工。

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
  "runs": { "verification": 1, "fix": 1 },
  "attempts": { "verification": 0, "fix": 0 },
  "loops": { "verification": 1 },
  "pause": null,
  "history": [
    { "at": "2026-12-25T10:02:11+08:00", "stage": "entry", "result": "pass" },
    { "at": "2026-12-25T11:40:05+08:00", "stage": "verification", "result": "fail", "reason": "D-003 P0" }
  ]
}
```

准备时选择 `semi` 或 `auto`。暂停、恢复、修订和跨会话继续沿用原值。用户明确要求自动接续时，可用 `switch-auto` 在原需求切换。旧版在途状态没有 `mode`，`next` 返回 `legacy` 并沿用旧门禁，不补造确认及历史证据。示例节选自修复后准备第二次验证的状态。`runs` 记录已处理的回执轮次，下一轮 `attempt` 为对应值加一。`attempts` 统计连续门禁错误，合规的通过或打回都会清零。`loops` 单独记录返工次数。

`status` 取值包括 `preparing`（产品准备或需求修订）、`running`（运行中）、`paused`（主阶段暂停，按 `recovery` 核对责任人、解除条件和可独立执行的任务）、`awaiting-decision`（准出建议和经验候选已交出，等放行决定）、`no-change`（独立 Bug 已核实无需改动）、`aborted`（人工终止）。

`knowledge_commit` 固定首次启动时知识库最近一次提交。普通修订不刷新。需要换版时，先核对任务是否仍允许修订需求。在途取证、未决修复或授权暂停要先处理。已确认的独立缺陷不能借换版清除，结束的任务不能修订。经负责人决定后，执行 `revise <需求标识> requirements --refresh-knowledge --reason <依据>` 换版并重新核对入口，详见[项目知识分层与维护](knowledge-lifecycle.md)。现有入口要求项目画像已生效、基线可查、测试环境通过或明确不适用。缺少必要前置条件时应先补齐，全自动也不代替人批准项目画像。工程基线未验证的提示记入 `warnings`。

## 5. 阶段回执

阶段执行者提交产物并写入 `workspace/<需求标识>/flow/receipts/<阶段>-<第几次>.json`。两种执行方式使用同一份回执格式。`owner` 始终填团队技能名，`attempt` 和 `revision` 沿用本次 `next` 返回的值。以下节选说明首次验证如何登记缺陷，提交号已缩写。实际按 `next.receipt` 写入完整回执，另附派发要求的测试证据、执行者和专项记录。

```json
{
  "stage": "verification",
  "attempt": 1,
  "revision": 0,
  "decision_updates": [{"id":"TD-001","result":"unverified","cause":"unknown","summary":"修复前无法验证选择","evidence":"quality/defects.md D-003","defects":["D-003"]}],
  "owner": "volvra-qa-owner",
  "commit": "2c378ad",
  "verdict": "fail",
  "conclusions": {"quality/volvra-code-review.md":"pass", "quality/acceptance-test.md":"fail"},
  "artifacts": ["quality/acceptance-test.md", "quality/volvra-code-review.md", "quality/defects.md"],
  "skipped": [{ "skill": "volvra-device-testing", "reason": "会话环境没有真机，列为未验证" }],
  "blocking_issues": [{ "id": "D-003", "severity": "P0", "source": "quality/defects.md", "open": true, "blocks_release": true }],
  "human_decisions": [],
  "isolation": "isolated"
}
```

派发 `design_review` 时，体验设计的通过回执按[分流协议](ux-design.md#通过回执)填写同名字段。总控只隔离评审子任务，体验 Owner 汇总一份回执。旧单未派发该字段时沿用旧回执。

技术方案回执交 `technical_decisions`。后续收到 `decision_field=decision_updates` 的阶段按编号追加结果、归因和证据。脚本生成两份可重建的档案，保留原始选择、修订理由、构建和验证历史。未验证的选择不计入成功。字段和完整示例见[技术决策档案](technical-decisions.md)。

收到 `engineering.slices` 时，工程按[垂直切片与整体验收](slice-plan.md)在方案回执交 `slice_plan`。总控生成 `engineering/slice-plan.json` 并随技术方案归档。独立工程评审通过时交 `slice_review`。质量团队从原件设计完整用例并核对联测。每轮实现或修复前登记测试，按切片顺序执行。新单按[分层测试、批量执行与证据复用](test-execution.md)核对早期实测和最终提交。没有复用依据的测试在最终提交复测。缺少联测通过证据时不得建议放行。

`next` 返回 `quality` 时，按[用例评审与缺陷追踪](quality-gates.md)补齐交接材料。全量评审先看 `inputs`，写完风险再看 `review_inputs`。验证时 `blocking_issues` 只登记新单。工程按 `quality.fix_ids` 分批提交 `fixes`，受阻单列入 `blocked_fixes`。质量按 `quality.retest_ids` 逐单给出结论。独立验证发现的用例争议单列为 `case_exceptions`，只剩争议时返回测试规划和独立评审，再用原构建重新取证。旧需求沿用原有交接方式。

`quality.version=2` 时，按[质量团队交接与验收](quality-delivery.md)登记专业任务及会话标识。`next` 列出本轮可执行任务，报告和上游摘要均匹配后才能完成交接。产品验收后独立复核，通过后才进入准出评估。

收到 `design_guards.review_guide` 时，按[红线独立审查](red-line-review.md)提交范围报告、各项专项报告和独立复核结论。任一红线阻塞，准出只能建议不放行。

字段说明

- `verdict`：`pass`、`fail` 或 `needs-human`。`fail` 走打回路径，方案评审先收齐同版意见，`needs-human` 转为暂停。
- `human_decisions`：本阶段产生的、需要人拍板的事项，每项写摘要和简报位置。非空时，脚本把流程转为暂停，与 `verdict` 无关。
- `isolation`：要求隔离的阶段必须填写，取值为 `isolated` 或 `degraded`。`degraded` 的含义见第 9 节。

### 5.1 结构化结论

新需求的 `next` 返回 `receipt_version=2` 和 `conclusion_options`。按产物路径在回执的 `conclusions` 中逐项选择枚举。选项为空或 `verdict=needs-human` 时可省略。每个路径只能出现一次。工程自审、质量交付验收等另有专门的证据字段，仍按各阶段约定提交。

- `pass` 表示通过，`conditional` 表示附条件通过，`fail` 表示拒绝。以本轮派发的可选项为准。任一项为 `fail`，或验证有失败、不稳定用例或阻塞缺陷，阶段就不能报通过。
- Markdown 写依据、风险和限制。可省略结论行。需要突出显示结论时，单独一行填写本轮枚举对应的完整中文值，理由、提交号和缺陷编号另起一行。脚本只核对显式字段，不从段落推断决定。入口 PRD 评审及没派发上述协议的在途需求仍按原约定交付。
- 准出建议分别对应“建议放行”“建议有条件放行”“建议不放行”。有未验证项时不能直接放行，全部未验证时只能建议不放行。已延期的 P1、红线和取证缺口仍须通过各自的门禁。放行由人决定。

## 6. 门禁规则

新需求按[工程质量门禁](engineering-quality.md)登记基线、审查代码和归档命令。轻量方案也要隔离评审实际代码。未启用 `engineering` 的在途流程沿用原产物，开发和修复在本阶段交提测说明，直接转验证。

新需求派发 `design_guards`，按[技术方案与红线门禁](design-guards.md)判断新建、存量或混合范围。核对红线、技术预研、产品埋点、技术观测和故障应对的必要性与成本。独立工程评审和质量挑战无法隔离时提交 `needs-human`。必验决定须由测试规划覆盖，P0 用例或必验决定缺少当前构建证据时不得有条件放行。

### 6.1 每个阶段都检查

1. 回执存在，字段齐全，`stage`、`attempt` 及 `revision` 与状态一致。首次未修订时可省略 `revision`。
2. 检查本阶段必须产出的文件存在且非空。启用文档历史后，回执须列齐本次派发的 `artifacts`，包括适用的专项报告。脚本生成的 `generated_artifacts` 无需人工预写或声明。
3. 按第 5.1 节核对 `conclusions`、`verdict` 和验证结果。实现与修复还须按派发的 `engineering.tdd` 交切片测试记录。
4. 要求隔离的阶段，`isolation` 字段必须存在。
5. 跳过的技能都写了理由。

### 6.2 阶段专属检查

有[性能目标](routing-facts.md#性能任务的测量条件)时，入口核实原版和目标环境，规划时固定测量脚本与每次采样条件。准出按本次构建的执行原件复算，缺实测不能建议放行。用例评审先核对[测试文件归属和共享数据读写](incremental-delivery.md)。工程和命令取证共用[宿主内存与并发名额](test-evidence.md#宿主内存和并发)，容量不足先归档已有结果。

| 阶段 | 检查内容 |
| :--- | :--- |
| `bug-reproduce`、`bug-assessment` | QA 核对原版、反例和证据。行为符合预期时产品复核，按结论重判需求或由 QA 核实无需改动。`no-change` 不产生准出建议 |
| `entry` | 按 `routing.required` 校验，以下为完整规格的校验要点，其他入口按[材料类型](entry-materials.md)核对，旧单沿用原协议。半自动接受“待确认”，全自动接受“AI 已确认”，两者均接受“已确认”。评审结论为“可交付”或“修改后交付”。评审明确标注未隔离时拒绝启动。需要新设计时产品 H5 原型（`prototype/index.html`、`prototype/prototype-brief.md`）存在。第 9 节“验收要点”列齐全部有效条款，至少一条，第 8 节每条待决事项的“当前假设”非空。PRD 列出“适用红线”时，按[红线门禁](design-guards.md)检查编号和格式 |
| `ux-design` | 有 `design_review` 时核对分流、逐页观察、评审身份或降级说明。自主设计核对试选依据与选择，正式稿核对每页的覆盖维度和原件来源。通过后封存当版规格、页面契约与对照图 |
| `tech-design` | 回执写明定级并提交关键决策。仅确无关键取舍的轻量方案允许写空列表并注明原因。完整级仍需独立挑战，按执行授权决定是否暂停 |
| `implementation`、`fix` | 提交绑定简化、自审和度量。收到 `engineering.trace` 时按条款、反例与实际差异核对切片。工程评审或提测打回后必须交新提交 |
| `engineering-review`、`build-check` | 先核实独立评审者身份和本轮评审结论。提测时再核对工程自测、命令状态和日志摘要是否对应同一提交 |
| `verification` | 提交号匹配 `build_commit`，当前入口的有效验收条款均有结果。新需求还校验各次执行原件、判定表和适用的专项报告。用例失败、不稳定或有未关闭的阻塞问题时回执填 `fail` |
| `ux-review` | 先隔离盲测，再核对还原。两份报告均不得阻断发布。按派发提交[页面实测](page-fidelity.md)和[动效核对](motion.md)。新版要求记录窗口和控件位置，有对照图时另报实测环境，判定动效通过时提交 `motion_checks` |
| `product-acceptance`、`quality-review`、`release-gate` | 产物中的版本标识与 `build_commit` 一致。质量交付验收和准出评估重新核对测试原件、清单和报告。准出建议为三种之一 |

入口读取最新 PRD 评审记录的结论、隔离情况和需求修订号。启用覆盖检查时还要匹配本轮“覆盖核对”摘要，验收条款号、预期原文和澄清引用要与已审标准一致。具体格式、旧文件名和历史恢复见[交付文档与历史](document-history.md)。

当前入口材料中每条要求验收的条款都要有明确结果，“未验证”也要写出来。必验条款关联的用例缺少本构建通过证据时，只能建议不放行。详见[取证与准出](test-evidence.md#判定归档和准出)。

## 7. 脚本命令

| 命令 | 作用 |
| :--- | :--- |
| `flow.py workspace <需求标识> [--base <本地分支名>] [--worktree]` | 可选。新需求在准备材料前指定本地基准或新建独立工作树 |
| `flow.py triage --file <事实文件> [--requirement <需求标识>]` | 总控用[分流事实](routing-facts.md)只读预览，决定续跑、调查、拆分或新建 |
| `flow.py prepare <需求标识> --routing <事实文件> [--auto]` | 保存单项事实、派发路径和模式。旧单沿用原记录 |
| `flow.py switch-auto <需求标识>` | 明确切换原需求为全自动，保留授权及异常暂停 |
| `flow.py cases status`、`flow.py cases sync [--dry-run]` | 查看、预览或同步[项目测试资产](test-assets.md)。不自动提交或上传 |
| `flow.py module-check <需求标识> --file <JSON>` | 登记分片独立检查，见[增量交付](incremental-delivery.md) |
| `flow.py live-qa <需求标识> --file <JSON>` | 登记专项进展、确认阻塞和领取隔离候选修复，见[质量交接](quality-delivery.md) |
| `flow.py preflight [需求标识] [--routing <事实文件>] [--ui] [--auto]` | 只读检查项目和适用的入口材料。未建单时带编号和单项事实也能取得适用的 `coverage` |
| `flow.py start <需求标识> [--routing <事实文件>] --ui \| --no-ui [--auto] [--existing-code]` | 跳过 prepare 首次启动须带 `--routing`。校验入口并切换到需求分支，分支不存在时创建。沿用已保存的模式。设计参数见第 1 节 |
| `flow.py next <需求标识>` | 返回团队技能名与路径、执行方式、隔离要求、专业技能、输入、产物和回执路径。需要上下文包时带 `knowledge.command` |
| `flow.py heartbeat <需求标识> --token <标记>` | 仅在核实原任务仍有进展后使用。不会重置预算 |
| `flow.py checkpoint <需求标识> --file <文件>` | 在整单预算到期或失联时登记核查结果。用户指定首次预算时在 `prepare` 或直接 `start` 加 `--budget-minutes` |
| `flow.py trace <需求标识>` | 按文件和条款反查本修订的工程证据。编码前用 `--plan <草稿>` 预检，`--register <草稿>` 登记。新单提交后用 `--reuse` 看复测范围，交审前用 `--check <草稿或回执>` 核实。只有登记会写入状态。见[首版实现查漏](engineering-trace.md) |
| `flow.py trace <需求标识> --register <草稿>` | 新切片协议使用。预检并保存当前修订、阶段和轮次的测试分工，不切换阶段。已启动的测试不能改绑 |
| `flow.py page-check <需求标识> <页面编号> --file <单页实测 JSON>` | 在工程实现或修复时预检一页的实测数据和截图，不推进阶段。见[页面验收](page-fidelity.md) |
| `flow.py evidence <需求标识> <用例编号> ...` | 在验证阶段执行测试或导入证据。参数和归档要求见[测试取证](test-evidence.md) |
| `flow.py evidence-report <需求标识>` | 核对原件并重建 `quality/evidence/` 下的清单、判定表和离线报告。准出时脚本再次核验，旧需求不追补 |
| `flow.py complete <需求标识> <阶段> --revision <修订号> --attempt <轮次>` | 执行门禁检查，根据结果推进、打回或暂停。检查不通过时返回非零退出码并列出原因 |
| `flow.py intake <需求标识> --key <事项> --decision <文件> [--actor human或auto]` | 记录本次[授权、范围和决定来源](flow-intake.md)，不替代固定确认 |
| `flow.py repair-batch <需求标识> --file <文件>` | 仅按暂停任务登记[候选修复与独立复核](quality-gates.md)，主流程继续阻止放行 |
| `flow.py support <需求标识> --file <文件>` | [核对旧回执、领取和交回独立检查](paused-work.md)。全自动模式每次读 `continuation` 和 `recovery` 继续调度 |
| `flow.py test-policy <需求标识> --file <文件>` | [记录按范围生效的延期、真机限制和解除决定](paused-work.md) |
| `flow.py pause <需求标识> [--interrupted] --reason <原因>` | 手动暂停。已核实执行中断时加 `--interrupted`，保留原阶段和回环次数 |
| `flow.py pause <需求标识> --waiting --reason <问题>` | 仅在完成分流后的准备期[登记等待答复](paused-work.md#准备阶段等待答复)。收到答复后用 `resume --confirm entry-answer --decision <文件>` 恢复准备。缺少授权另行处理 |
| `flow.py resume <需求标识> [--confirm <类型>] --decision <决定文件>` | 按暂停类型恢复。入口答复和授权记入历史，其他 UTF-8 答复追加到 `flow/decisions.md` |
| `flow.py abort <需求标识> --reason <原因>` | 终止在途任务，保留历史。已终止、已交付或已核实无需改动的任务不能再终止 |
| `flow.py revise <需求标识> <目标> --reason <原因> [--routing <事实文件> --revision <当前修订号>]` | 纠正分流时按当前修订号提交新事实。修订需求、体验或技术方案，作废受影响的结果，保留原档案 |
| `flow.py engineering-check <需求标识> --kind <检查项> --environment <环境> -- <命令及参数>` | 在独立副本中执行已登记的单项检查，保存退出码和原始日志 |
| `flow.py status <需求标识>` | 输出当前状态和历史 |
| `flow.py report <需求标识>` | 汇总当前提交、验收覆盖、未完成阶段、受阻项和下一步，附交付文件、指标、阶段历史与人工决定。`next` 同时更新 `flow/progress.md` |
| `flow.py history <需求标识> [--path <相对路径>]` | 查询文档记录编号、修订号、交付阶段、轮次、结论和文件摘要 |
| `flow.py artifacts <需求标识>` | [只读盘点需求目录](artifact-storage.md)，核查基线、原件、重复副本和 Git 索引。按需用 `--protect` 在本单创建 Git 规则 |
| `flow.py artifacts <需求标识> --archive <新归档>` | 在项目外按内容去重，保留补充材料和历史，排除缓存与锁。受限原件只在本机保管 |
| `flow.py artifacts <需求标识> --restore <归档> --output <新目录>` | 核验归档并还原到项目外。不会写回原单，也不改动流程状态 |
| `flow.py restore <需求标识> <记录编号> --output <新目录> [--path <相对路径>]` | 校验并导出指定记录，保留当前文件与流程状态 |
| `flow.py metrics <需求标识>` | 分列总历时、派发预算、确认等待、正式返工、失败回执与补正，保留各阶段耗时和一次通过率。详见[统计口径](paused-work.md#读懂用时和返工) |
| `flow.py quality-feedback <需求标识> --file <反馈.json>` | 登记已核实的上线反馈。`metrics` 与 `report` 展示最新累计快照，保留历史和原准出建议 |

在目标项目根目录运行 `python <Volvra目录>/delivery-flow/scripts/flow.py <命令>`，或在命令前加 `--root <项目根目录>`。流程状态保存在 `workspace/<需求标识>/flow/`。脚本不调用宿主的代理接口。

默认在当前目录准备材料，`start` 从当前提交创建 `artifact/<需求标识>`。若已约定独立工作树或其他本地基准，先运行 `workspace`。它会提前创建需求分支。加 `--worktree` 时在仓库旁创建 `<仓库名>-<需求标识>`，原目录保持原分支。核对返回的提交和 `root`，后续准备、执行、复查和继续需求都使用这个目录。已有需求沿用原工作区。

`start` 只自动切换到同一提交。若当前 HEAD 游离、`workspace/` 外有未提交的已跟踪改动，或目标分支指向其他提交，先按提示核对并保存工作。工程及验证任务派发的 `target_branch` 是本需求的目标分支。收到 `branch-required` 时检查 `git status` 和提交位置，切回目标分支后重跑 `next`。切错分支不消耗门禁重试次数，提交仍须与回执一致。

## 8. 主会话如何调度

新单将方案阻塞项交给[主责切片测试](slice-plan.md#3-编码前登记测试)。按[可派发模块](incremental-delivery.md#3-实现期间的独立检查)安排复核，同源问题复用证据。作者在交审前[合并诊断并按原命令复测](engineering-quality.md#补充诊断与专项复验)。独立工程评审按测试名核实设计反例和失败原因，符合条件的测试改动走[稳定性专项复验](incremental-delivery.md#稳定性专项复验)。未核实的阻塞项照常退回。

主会话运行 `flow.py next`。已有状态文件时从这里继续，不重复启动。收到 `prepare` 后按 `routing.required` 补齐变更单、规格或缺陷报告和适用的界面材料并运行 `start`。收到 `run-stage` 后，先按原命令运行可选的 `knowledge.command`，再按 `execution` 安排本次任务。

| `execution` | `isolation` | 默认阶段 | 执行方式 |
| :--- | :--- | :--- | :--- |
| `inline` | `false` | Bug 产品复核、体验设计、产品验收、经验沉淀 | 主会话读取 `owner_skill`，完成指定的专业技能 |
| `subagent` | `false` | 技术方案、测试规划、实现、修复、提测检查、准出评估 | 委派给通用子代理，宿主不支持时可在主会话执行 |
| `subagent` | `true` | 原版调查、方案评审与挑战、用例评审、工程代码评审、独立验证、体验走查、质量交付验收 | 使用不继承父对话的新上下文，按任务限制输入，回执记录隔离结果 |

`owner_skill` 是插件或仓库中团队技能的绝对路径。执行者先读该文件，再执行 `skills` 中的专业技能。委派时传入项目根目录、授权范围、模式、修订版本与意见、适用的决定、设计来源、决策字段和编号、阶段任务、所需文件路径、产物和回执要求，不转述作者推理。子代理直接执行任务，避免重复委派。

准备期的产品 Owner 在主会话执行，按 `next.coverage` 中的 `step`、`skill` 和 `isolation` 安排专业任务。每次更新材料后重读 `next`，按首个缺口继续。挑战者、作者和完整性评审者须相互独立。PRD 评审默认另派，只有 `simple` 首轮才可由已先行封存原意且与 `resume_reviewer` 相符的独立评审者续审。两份结论缺一不可。无法隔离时退回总控，不得自审代签。

同在 `prd` 这一步，先由 `volvra-prd-writing` 使用已审核的 `acceptance_lines` 写稿，再由 `volvra-prd-review` 核对。新评审者先只读 `coverage.inputs`，封存 `flow/review/原意清单.md`，总控重读 `next` 后再交 `coverage.review_inputs` 和 `coverage.prd_sha256`。这些准备步骤通过 `next` 复查，无需调用 `complete`。

质量审查先独立列风险。体验走查先用目标、场景和构建完成盲测，报告写完后才提供设计稿和其余输入，完成还原走查。

正式阶段无论在主会话执行还是委派，都由执行者写回执，主会话运行 `flow.py complete`。按返回的 `next` 继续。需要补齐时，保留原始错误并使用新的轮次、回执路径和执行方式。`paused` 时按 [`recovery` 和 `continuation`](paused-work.md) 核对解除条件及可独立推进的工作，需要用户决定时等待答复，再按暂停类型恢复。遇到 `awaiting-decision`、`no-change` 或 `aborted` 时停止。

提交时使用本次 `next` 返回的 `revision` 和 `attempt`。旧调用可同时省略两项。响应丢失时先读 `next`，带原参数重试最近一次提交，脚本按阶段、修订号、轮次和原文件摘要返回上次处理结果与当前派发。更早的轮次或已改写的原回执会被拒绝。结构化回执还没写入时，补齐当前文件，不消耗轮次。

新协议把 JSON 解析失败、基础字段格式不合法、枚举缺失或结论行冲突记为 `format-error`。按新的回执路径补交。格式错误单独计数，默认连续 3 次内容相同或连续 6 次格式错误时暂停。先核对模板和错误提示，再恢复当前阶段。提交不符、证据不足等仍按门禁失败处理。

## 9. 确认、修订和异常恢复

半自动模式下，新需求按本轮入口确认范围和材料。即使复用“已确认”的 PRD 也要核对本轮内容。需要新设计时随需求确认产品原型，设计完成后再确认最终稿。独立 Bug 没有这两次固定确认，遇到授权或证据问题仍可暂停。展示 `pause.artifacts`，用户明确同意后，用 `resume --confirm requirements` 或 `resume --confirm ux`，并用 `--decision` 提供本次答复。遇到 `style` 用相同命令提交偏好，不把它当成最终设计确认。普通恢复、错误类型或空答复不能替代确认。

两种模式都在入口和各阶段登记文档历史。确认、派发和阶段完成前核对需求、正式稿、UX 和技术方案。收到 `revision-required` 时，按 `changed_files` 和 `affected_stages` 核对差异。误改可用 `restore` 导出原稿后恢复。有意修改按下表处理。未启用文档历史的在途需求继续使用 `flow/baselines/<修订号>/`。

| `revise` 目标 | 后续动作 |
| --- | --- |
| `requirements` | 重新准备本轮入口材料，按分流结果复核。准备期纠正分流、产品改判时要同时提供 `--routing` 和 `--revision`。启用需求覆盖检查时从独立挑战重新开始。有 PRD 时追加本轮评审记录，填写当前需求修订号和适用的覆盖摘要，再运行 `start` |
| `ux` | 仅适用于需要新设计的任务。复用页面契约变化时改用 `requirements`。保留已确认需求，按新来源重派，复评受影响的内容。半自动再确认设计。正式稿覆盖范围变化时加 `--design-input both\|visual\|interaction\|partial\|none`，也可更新 `--visual-source` 和 `--style` |
| `tech` | 关键技术选择改变时保留产品与体验成果，重新提交方案和修订理由，按定级重跑挑战，避免把新方案的证据记到旧方案 |

修订后仅展示影响范围及变化，原轮次和历史保留。新回执沿用 `next.revision`，不能拿已作废的构建继续验收。

只补交完整视觉稿时，先把稿件或版本说明放进 `sources/design/`，再运行 `flow.py revise <需求标识> ux --design-input visual --reason "补交视觉稿"`。撤回全部正式稿时先移走文件，再指定 `--design-input none`。若业务规则或用户流程也改变，先修订需求。

准出建议为“不放行”时仍继续沉淀经验。`knowledge-capture` 首次失败后可补交一次，连续两次失败则暂停。处理原因后用 `resume` 继续沉淀，已完成的准出评估保留。只有沉淀通过后才进入 `awaiting-decision`。

两种模式都可因缺少环境、账号或授权、关键冲突无法消解、超过重试上限等阻塞暂停。完整级方案先独立完成分析和存档，逐项核对难以撤回的操作是否有授权。授权不足时记录 `human_decisions`，用普通 `resume --decision` 处理。若同时还有固定确认，解决异常后按下一次 `next` 继续。不得用修订跳过授权。

无法委派时，优先在独立会话完成要求隔离的任务。独立 Bug 原版调查、方案评审与挑战、用例独立评审、工程代码评审、红线专项复核、缺陷关单和质量交付验收无法隔离时提交 `needs-human`。其他允许降级的阶段填 `degraded`，在产物顶部注明“未完全隔离上下文，可信度受限”，准出评估将其列为未验证缺口。启动前的 PRD 自查不能替代独立评审。

## 10. 平台适配

主会话和通用子代理使用同一组 Owner 技能。五个团队的技能保存在 `teams/<团队>/skills/`，总控、阶段配置和门禁脚本都在 `delivery-flow/`。`.agents/skills/` 只存放公共技能。仓库已移除 `.workbuddy/skills` 链接，安装脚本只处理 Cursor 和 Codex。

Cursor 源清单列出公共、总控和团队技能目录。安装命令从 `flow.py` 开始，沿每个脚本的顶层导入逐一检查同目录依赖。脚本有语法错误、缺失或未纳入 Git 跟踪时，命令报错并保留原安装。检查只解析源码，跳过标准库、条件分支和函数内的导入。另有[结构检查](structure-check.md)覆盖整个脚本目录，检测条件分支和函数内的静态导入环。

安装脚本核对总控及各阶段的 Owner 后，将技能汇总到两个宿主各自的 `skills/`。安装副本的清单只声明这个目录，`flow.py next` 仍从 `teams/` 查找各团队的源文件。

安装器跳过源码仓库根目录的 `eval/` 和 `workspace/`。前者用于[对照评测](../../eval/README.md)，后者保存[流程测试](../../workspace/README.md)的项目基线、场景和本机运行副本。团队目录下的评测材料和知识库模板仍随插件安装。技能中提到的 `workspace/` 和 `.volvra/` 都在目标项目中。

在 Volvra 根目录运行 `python scripts/install_plugin.py` 后，重载 Cursor 窗口或重启 Codex。在新会话中，Cursor 输入 `/volvra-project-init` 接入项目，输入 `/volvra-flow-owner` 交付需求。Codex 输入 `$volvra` 后选择 `volvra:volvra-project-init` 或 `volvra:volvra-flow-owner`。调用单个团队时选择对应的 Owner 技能。安装脚本将带本插件安装标记的旧入口移至 `~/.volvra/legacy-agents/<宿主>/`，保留用户自建文件。

各平台都需要本机能运行 Python 3.10 及以上版本。

## 11. 已确认的决定

| 编号 | 问题 | 决定 |
| :--- | :--- | :--- |
| 1 | 总控放在哪里 | 主会话加载 `delivery-flow/skills/volvra-flow-owner/SKILL.md` |
| 2 | 重试上限 | 同一阶段出现 `gate-fail` 后可补交 2 次，`format-error` 不计入重试。阶段返回 `fail` 时另按 `max_loops` 计数。新需求的工程评审和质量挑战共用 2 次方案返工额度。验证和体验走查各可打回 3 次，经验沉淀可补交 1 次，准出评估直接进入沉淀，其余阶段各 2 次 |
| 3 | 隔离降级时是否继续 | 严格要求隔离的评审无法隔离时暂停。允许降级的阶段须在报告中注明限制，准出时按第 6 节处理 |
| 4 | 代码提交位置 | 每个需求使用独立分支 `artifact/<需求标识>` |
| 5 | 测试规划与技术方案是否并行 | 串行。技术方案及适用的评审、挑战通过后再做测试规划 |

### 11.1 需求标识格式

需求标识格式为 `REQ-<日期>-<需求英文名>-<需求ID>`，例如 `REQ-20261225-trash-auto-cleanup-1024`。

- `<日期>` 用 8 位数字表示立项日期，格式为 `yyyyMMdd`，精确到日，不含时分。
- `<需求英文名>` 概括本次改动的对象和动作，至少用两个不同的英文词，词中可以带数字，单词之间用单个短横线连接。纯数字、版本号不计入词数。例如「全产品体验精修与动效升级」用 `ux-motion-polish`，「收藏夹批量导出」用 `favorites-batch-export`。同一应用的不同需求应能从名称分辨。
- `<需求ID>` 使用需求管理系统中的编号，只含大小写英文字母和数字。

总控先根据用户原话、PRD 标题和范围选名。已知应用名时加 `--app-name`，多个别名可重复指定。例如为拾光 Lumen 的动效需求建单可运行 `flow.py prepare REQ-20261228-ux-motion-polish-003 --routing facts.json --app-name "拾光 Lumen" --auto`。只写 `lumen` 无法说明本次改动。

`workspace`、`prepare`、带标识的 `preflight` 和直接 `start` 先按 [stages.json](../../delivery-flow/stages.json) 的 `id_pattern` 校验格式。日期只校验位数和数字。没有流程状态的新需求还要检查英文名。脚本排除常见占位词组合，核对仓库目录名、Gradle 项目名、Android 默认资源中的 `app_name`、根目录 `package.json` 中的名称和传入的应用名。`workspace` 在创建分支或工作树前也会检查所选基准提交中的名称。

脚本只读取上述位置中不超过 1 MiB 的 UTF-8 普通文件。项目尚未初始化、名称存放在其他位置或配置无法解析时，总控从用户提供的材料中提取应用名。总控对照原始材料核实名称与需求是否相符。命名未通过时，保留日期和编号，自动改写名称后重试。

已有 `flow/state.json` 的需求沿用原标识、目录和分支，状态中的标识必须与目录一致。`next` 和 `report` 会显示本轮入口材料首行的纯文本标题，便于识别旧需求。标题不参与路径计算，修订时也不改名。

## 12. 实施状态

| 已实现的内容 | 仓库依据与验证范围 |
| :--- | :--- |
| 总控与五个团队的派发规则 | [总控技能](../../delivery-flow/skills/volvra-flow-owner/SKILL.md)和 [stages.json](../../delivery-flow/stages.json) 定义执行者、产物、隔离要求和回环上限。[安装测试](../../scripts/test_install_plugin.py)检查两个宿主的技能清单和 Owner 入口 |
| 半自动与全自动流程 | [flow.py](../../delivery-flow/scripts/flow.py) 管理确认、修订、打回、重试和暂停。[模式测试](../../delivery-flow/scripts/test_modes.py)覆盖跨会话继续、修订和旧状态兼容 |
| 需求澄清和验收标准 | [需求覆盖门禁](../../delivery-flow/scripts/requirement_coverage.py)按当前材料判定下一步。[入口测试](../../delivery-flow/scripts/test_requirement_coverage.py)覆盖独立评审、过期摘要、条款核对和旧单兼容 |
| 产品并行与增量复核 | [调度脚本](../../delivery-flow/scripts/requirement_plan.py)推导策略、复核范围及可续审人员。[调度测试](../../delivery-flow/scripts/test_requirement_plan.py)核对范围扩大、依赖传递、对照件失效与归档版本 |
| 评审与修复验证 | [评审调度](../../delivery-flow/scripts/review_cycle.py)收齐双方意见并派发复验。[评审测试](../../delivery-flow/scripts/test_review_cycle.py)覆盖独立交接、集中修改、漏验和旧需求兼容 |
| 阶段回执 | [回执校验脚本](../../delivery-flow/scripts/receipt_protocol.py)按产物路径核对新需求的 JSON 结论。旧协议的在途需求和入口 PRD 评审仍读取报告结论行。[回执测试](../../delivery-flow/scripts/test_receipt_protocol.py)覆盖格式错误和报告与回执不一致的情形 |
| 知识投递和经验沉淀 | [命令行集成测试](../../delivery-flow/scripts/test_flow_cli.py)在临时 Git 仓库中调用 `flow.py` 和 `kb.py`，用样例产物验证自动流程能否走到 `awaiting-decision`。投递规则见[项目知识库设计](data-layer.md) |

在仓库根目录运行 `python -m unittest discover -s delivery-flow/scripts` 可复查流程门禁。要在实际 Web 项目中验证交付，请按[流程测试指南](../../workspace/README.md)创建独立副本。交付记录位于 `workspace/runs/<运行名>/project/workspace/<需求标识>/`。第 13 节单列真实宿主试跑的条件和结果。

入口能检查 PRD 第 8 节已列事项的“当前假设”，并拒绝澄清记录中明确标为阻塞开工的挂起项。独立评审者仍需核实是否漏列阻塞问题，以及决定是否出自有权确认的人。

## 13. 宿主试跑与待验证项

2026 年 12 月 27 日，在 Windows 11 的 Codex 会话中使用仓库源码执行 `REQ-20261227-duration-001`。样例是独立 Git 工程的本地命令行工具，使用测试画像。主会话按 `--auto` 调度，工程、质量和独立评审由新上下文执行。13 个适用阶段均已通过，最终状态为 `awaiting-decision`。当时保存在 `workspace/duration-auto/workspace/REQ-20261227-duration-001/` 下的 `report.md`、`metrics.json` 和 `flow/receipts/` 未随仓库提供。

准出报告曾将系统版本和“没有失败”写在同一行，取证门禁误把版本号当成条款。修正 [qa_evidence.py](../../delivery-flow/scripts/qa_evidence.py) 后，保留原句和取证记录，第二次提交通过。[回归测试](../../delivery-flow/scripts/test_evidence.py)同时核对了真正的条款冲突。试跑期间修过脚本，结果不能当作固定版本的无干预成功率。

后续仍需核实以下场景。

1. 在 Cursor 和安装后的 Codex 插件中分别试跑固定版本，记录宿主和插件版本、执行会话及结果。在获准的存量业务项目核对项目接入和知识投递。
2. 核对独立评审者能看到的输入和上下文。分别验证无法隔离时必须暂停的路径，以及允许降级时如何披露缺口、限制准出建议。
3. 对照实际报告和回执复查误判。将可复现的差异补成回归用例，再同步调整门禁、团队技能和第 10 节的宿主说明。
