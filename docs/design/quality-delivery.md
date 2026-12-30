# 质量团队如何交接、验收和复盘

当 `flow.py next` 返回 `quality.version=2` 时，执行本页约定。已启动的旧需求继续使用原有阶段及回执。文件路径相对于 `workspace/<需求标识>/`。总控派发任务，质量 Owner 统一交付，独立评审者复核，负责人决定是否放行。

## 规划与分工

收到 `engineering/slice-plan.json` 时，质量团队先按原始需求独立列出完整路径和禁止结果，再核对[切片与联测](slice-plan.md)。用例评审逐项比对联测编号、操作顺序和断言。交付验收还要在整版构建上复核跨片状态、性能及存量行为。联测失败、未验证、不稳定或原件无效时，保留真实结论并阻止放行。

在 `test-planning` 阶段按[用例评审与缺陷追踪](quality-gates.md)编写策略和用例。回执加上 `specialists`。每项都要写明执行范围或不适用的依据。示例中的探索预算由本次策略决定。

```json
{
  "specialists": {
    "formal": {"required": true, "reason": "并发删除不得影响未到期文件，验证重试幂等性"},
    "exploration": {"required": true, "reason": "用 20 分钟探索清理中断和切换时区"}
  }
}
```

用例评审者先独立列风险，再对照入口改动、影响范围和取证标签。`feasibility.actions` 提示入口含接口改动时，必须有标注 `api` 的可执行用例。若旧计划遗漏，接口专项仍会派发，空范围只能报未验证。放行前须补齐用例并重新评审。真机和关键不变量也要逐项核对，缺少环境、工具或样本时登记未验证。

## 验证任务

准入通过后，先分配用例和环境。每条记录指定一位执行者，多个专业可以共用同一次执行的原件。按[取证约定](test-evidence.md)分配资源，保留失败和重试。并行执行时不能共用会互相影响的账号、设备、数据或可写报告。先完成取证，再把最终判定表写入需要引用它的专项报告。

缺设备、脚本或样本时，执行者登记未验证，交付已有结果，其他独立专项继续。总控按[遗留项台账](test-evidence.md#遗留项与自动补测)安排补测。批次 `delivery.test_batches.retest` 包含此前未验证、现在可执行的用例。下表的 `quality.tasks.retest` 专门复验缺陷。缺环境本身不产生缺陷单。重新进入验证时，按新的 `quality.round` 交付专项和汇总回执，同一构建上仍有效的其他用例原件可继续使用。

| 任务编号 | 触发和依赖 | 交给下游的材料 |
| --- | --- | --- |
| `review` | 每次提测，独立审查实际变更 | 代码位置、反例和影响范围 |
| `formal`、`exploration` | 依据规划，可分别执行 | 不变量与阴性对照，或探索记录和盲区 |
| `ui`、`api`、`device` | 界面标志触发 UI，入口改动或用例标签含 `api` 触发接口，`device` 标签触发设备专项 | 设备条件、契约或设计对照及执行原件 |
| `R01` 至 `R08` | [红线独立审查](red-line-review.md)按适用编号分别派发 | 每项风险、反例、实际观察和当前构建的执行原件 |
| `retest` | 存在待复验单，逐单对照修复前后 | 关单或重开的证据，或待补测原因与恢复条件 |
| `regression` | 存量项目或修复构建，等审查和适用的复验交付 | 受影响范围、相邻行为及实际回归结果 |
| `acceptance` | 等所有适用任务交付，包括有失败和缺口的任务 | 条款判定、缺陷、剩余风险与交付清单 |

每次读 `next`，`quality.round` 标识修订、构建和验证轮次。`quality.tasks` 按编号列出技能、触发条件、范围、输入、依赖、接收方、产物、隔离要求和验收标准。`quality.ready` 列出可派发和需纠正的编号。启用实时交接时，在办或等待接管的任务会从这份列表中排除，先查 `quality.live.in_flight` 和 `quality.live.handoff_ready`，避免重复派发。`waiting` 等上游，`skipped` 附跳过依据，`invalid` 看 `error`，`done` 仅表示已交付。`result` 才说明验证结果。

代码审查者先从规格独立列出风险，再核对 `quality.tasks.review.review_scope`。报告注明 `base`、`build` 和实际检查过的路径。

- `full` 覆盖本需求相对基线的全部实现改动及其影响。同一修订首轮集中列齐阻塞问题。没有可靠基线、差异不明、涉及全局改动或高风险时也按此范围审查。若 `changed` 为 `null`，先查清提交关系，不能据此认定没有变化。
- `fix` 从上次独立审查的构建算起，核对原反例、累计修复差异和受影响路径。沿 `direct`、`indirect` 和 `affected_paths` 检查调用方及共享数据读写方。发现漏项就扩大检查范围，不能只看工程最后一次提交。代码审查范围不减免用例、红线专项或缺陷复验。
- `reuse` 仅用于台账发起的同构建补测。脚本核对上次已通过的独立审查、原报告与回执摘要，以及修订、基线、技术决定、计划、影响范围和测试限制。沿用时 `review` 已是 `done`，`reused_from` 指向原轮次，保留原执行人和原件。出现新失败、不稳定、待核实发现、隔离降级或尚未解除的体验条件时重新审查。红线专项和并发风险不走这条路径。补测后重新汇总、验收和评估准出。

1. 总控将每个可执行任务分别交给新会话。只发本任务的输入，独立审查与探索不得提前接触汇总结论。缺陷由执行者提供原始材料，质量 Owner 按 `volvra-defect-reporting` 统一分配编号、去重并登记，避免并发改写同一份缺陷单。
2. 执行者写 `artifact`。形式化验证、回归和探索报告须注明当前构建。总控再读 `next`，把这个任务的 `binding` 原样交还执行者。它包含 `task`、`round`、`build`、`sha256` 及 `upstream`，无需手算摘要。
3. 把 `binding` 的所有字段放在回执顶层，再加下列字段，将 JSON 写入任务指定的 `receipt`。`executor` 用本次实际派发的会话标识，避免记录个人姓名。`summary` 写事实或无法核实的原因。`result` 取 `passed`、`failed`、`unverified`。实现问题须列出阻塞单。独立测试确认的用例歧义等问题按[缺陷追踪规则](quality-gates.md)在专项回执的 `exception_cases` 列出本任务范围内的用例编号，并由汇总者逐项提交 `case_exceptions`。未修的原单沿用已有编号。

```json
{
  "executor": "session-47",
  "isolation": "isolated",
  "result": "failed",
  "defects": ["BUG-01"],
  "summary": "清理后重启，未到期的文件和索引均已消失，见 TC-01 的回读记录"
}
```

4. 重读 `next` 再派发下一批。上游报告或回执有变，依赖它的回执失效。下游核对差异后再交付。脚本校验摘要和会话标识，实际隔离、证据内容和判断依据仍由总控和独立评审者核实。
5. 所有适用任务完成后，汇总者按 `artifacts` 列齐报告，在 `verification` 阶段回执中另填自己的 `executor`。不要把任务回执当阶段回执提交。`complete` 统一验收并归档。产品有阻塞缺陷时交 `fail`，按原缺陷编号交工程修复。门禁格式错误时先修改回执，保留有效任务和原件。

### 复核工程原件

收到 `engineering_evidence` 的回归与验收专项，可按[独立引用规则](test-execution.md#qa-独立引用工程原件)在本专项回执附 `engineering_refs`。只引用本版已核实的原件，保留 QA 的实际操作、回读和结论。若缺少该字段、输入有变化或断言不等价，按原范围执行。独立审查和探索任务不接收此索引。

## 验证期间提前修复

6.0 新需求收到 `quality.live` 时，专项发现阻塞立即提交。质量 Owner 分配编号，确认缺陷后总控马上派发工程，其他专项继续验证未受影响的范围。正式汇总仍须交齐任务、证据及未测原因。已有正式单走原单复验，禁止为同一个问题反复开新单。

在原需求分支执行 `python delivery-flow/scripts/flow.py live-qa <需求标识> --file <操作.json>`。每次写一项操作，`round` 原样取自 `quality.round`，`executor` 填执行会话。重读返回的 `next`，核对是否有在办任务，避免重复领取。任务分配、等待和交接时分别按实际情况登记。

```json
{"action":"activity","task":"ui","round":"<本轮标识>","executor":"qa-ui","status":"waiting","resource":"device","reason":"等接口专项交还隔离设备"}
```

`status` 取 `running`、`waiting`、`stopped` 或 `done`。等待或停止时写 `reason`，`resource` 按情况填 `device`、`fixture`、`upstream` 或 `other`。同一会话再次提交当前状态会更新最近活动时间。`done` 不代替专项回执。主会话在 `progress.runtime` 查看各任务的执行和等待用时、返工次数以及按本轮速度估算的剩余首次取证时间。并行用时有重叠，不能相加。30 分钟未更新状态时，按 `recovery` 核对进程和最近原件。先确认原任务已经停下，再重新分配。

### 会话中断后的交接

原执行者能恢复时，由原会话核对断点并补交。原会话失联且已有在办发现时，总控先确认进程停止、设备和样本状态可控，再用原执行者标识登记 `activity` 的 `stopped`，在 `reason` 中说明核实依据。超时本身不能证明任务已停。

新隔离会话先独立核查本专项的原始材料和当前构建，再逐项核对 `quality.live.handoff_ready.<任务编号>` 列出的全部快照。不能确认时保留现场并说明缺口。核实后通过 `live-qa` 一次交接整个专项。

```json
{
  "action": "handoff",
  "round": "<本轮标识>",
  "task": "review",
  "previous_executor": "qa-review",
  "executor": "qa-review-2",
  "isolation": "isolated",
  "reason": "已核实原会话退出，原始回读和设备日志均已封存",
  "snapshots": {"BUG-01": "<原快照的 SHA-256>"},
  "review": "已核对当前构建的过期条件和回读记录，确认 BUG-01 中未到期的原件被删除"
}
```

脚本核对轮次、执行者和快照摘要，保留原发现人、编号、停测范围及工程候选，在 `state.json` 的 `quality.live.handoffs` 中记录交接。接管后任务进入 `running`。重读 `next`，按新 `receipt` 和 `binding` 交回结果。原回执路径不再参与验收。已确认缺陷仍须按原编号交失败回执，未核实的发现继续逐项核实。

有发现只登记了 `report` 时，提前提交的回执不能结束专项。原执行者或接管人先确认或排除，再按当前派发核对回执。若接管人排除了所有发现后也已停止，专项仍未完成，按相同步骤再次交接。此时 `snapshots` 为空对象，上一任的回执仍不能替代本轮结果。

### 试跑受阻

已确认停测的用例，或按 `evidence-report --recover` 封存为未验证的中断用例，均不自动重跑。总控按 `delivery.capture.pilots` 改派同组另一条待测用例，执行前确认它不经过停测路径，也不会重复写入。其他同组用例等试跑通过。设备、脚本、样本有共同问题或无法核实原件时，查 `delivery.capture.blocked` 中的受阻编号、原因和解除条件，先执行其他组。恢复环境后只补安全可执行的步骤，保留原始失败和未验证记录。

### 登记与核实

发现人先把脱敏证据写入 `quality.live.snapshots` 指定目录下的 `BUG-01.md`。写全构建提交号、缺陷编号、标题、级别、用例编号、复现条件、实际结果、预期结果和原件路径。脚本记下摘要，后续不得改写。将下列操作交总控执行。

```json
{"action":"confirm","task":"review","round":"<本轮标识>","executor":"qa-review","id":"BUG-01","title":"提前清理照片","severity":"P0","cases":["TC-01"]}
```

- `report` 留待核实，原专项核实后交 `confirm`，或交 `dismiss` 并写明 `reason`。证据明确时可直接 `confirm`。独立审查没有关联用例时填空数组。
- 确认阻塞后立即停止 `paused_cases` 对应路径。在途操作按数据安全要求收尾并保留现场。归档已有结果，未执行的逐条登记为 `unverified`，说明对应缺陷和复验条件。没有关联编号的危险路径也要停测。其他专项继续执行。
- `quality.live.missing` 列出专项回执引用但尚未登记的编号，立即回到发现人补查。只给每个专项派发自身任务和适用的停测范围，其他团队的发现及分析不能发给独立审查者。

### 交接隔离候选

总控先处理 `quality.live.repairs`。在已有本地提交和工作树授权范围内，分配工程会话并提交以下操作。无法创建隔离环境时保留已确认发现，继续其他验证，正式打回后再修复。

```json
{"action":"claim","round":"<本轮标识>","id":"BUG-01","executor":"dev-01"}
```

领取时脚本从原提测提交创建独立工作树。工程只在 `quality.live.findings.BUG-01.workspace.root` 修复、自测和本地提交，质量团队继续使用原构建。总控仍在原分支登记结果。若已转入 `fix`，从 `quality.early_repairs` 取回原轮次，先收齐在办候选，再改动提测分支。无法继续时总控交 `withdraw` 并写明 `reason`，脚本保留原工作树和记录。

```json
{"action":"candidate","round":"<本轮标识>","id":"BUG-01","executor":"dev-01","commit":"<候选完整提交号>","summary":"按删除日期计算保留天数，原反例和边界用例已通过"}
```

候选不改变原构建判定。汇总者照常用原编号、标题、级别和关联用例登记正式阻塞缺陷，交 `verification` 失败回执。工程在正式 `fix` 阶段复核候选变更及冲突，采用后在对应的 `fixes` 项填 `from_commit`。重新实现时填 `replacement_reason`。脚本检查来源提交号，实际改动由独立工程评审核对。只有经过正式工程检查和新构建独立复验才能关单。

## 独立验收与准出

产品验收提交 `fail` 时，质量团队收到 `acceptance.md` 和 `quality.product_issues`，在同一构建上重新验证。独立代码审查和探索测试先按各自的输入执行。汇总者逐项核对产品意见，确认实现问题后在缺陷单的来源中引用产品问题编号，按缺陷编号修复、复验。未关闭的阻塞项不能直接通过。双方意见不一致时提交 `needs-human`，由负责人裁定后再继续。

产品验收通过后，总控另派未参与本轮交付的评审者，按[质量交付验收技能](../../teams/quality/skills/volvra-quality-review/SKILL.md)写 `quality/delivery-review.md`。阶段回执填 `isolation=isolated` 和新的 `executor`。可信性一行须写明抽查的用例编号。八项逐项给出依据，任何一项阻塞都退回质量团队。

补正沿用当前构建并开启新的验证轮次。质量团队根据退回意见复核原件、补测或补证，重新完成适用的体验走查、产品验收和交付验收。若发现实现问题，先登记缺陷再交工程。连续退回超过两次暂停，交负责人处理。

`release-gate` 收到 `receipt_version=2` 时，在回执 `conclusions` 中以 `quality/volvra-release-gate.md` 为键，填 `pass`、`conditional` 或 `fail`。报告可只写依据。如保留“准出建议”“建议”或“结论”字段，只写一行，与派发的中文选项完全一致。`conditional` 表示建议有条件放行，阶段 `verdict` 填 `pass`。合法的“建议不放行”交 `fail`，总控仍派发知识沉淀，完成后等负责人决定。

- 对未验证专项逐项注明任务编号、影响及补测安排。验证汇总或体验走查未完全隔离时，`quality.degraded` 为真，报告须写明“隔离降级”。存在这些缺口时不能建议无条件放行。适用红线的版本只能建议不放行。
- 若有[未解除的体验条件](page-fidelity.md)，按 `ux_conditions.items` 每项单列编号和处置，例如 `- 体验条件：UX-DESIGN 在指定屏幕复核横屏布局`。已获准延期的 P1 也要逐单写明编号和处置。这两种情况都排除无条件放行。
- [用户明确延期的测试](test-evidence.md)尚未解除，或限真机的用例缺少当前构建的真机通过记录时，只能建议不放行。未决用例争议、待核实发现、未决红线和仍在处理的阻塞缺陷须先消解。
- [缺陷待补测](quality-gates.md)或[页面缺证](page-fidelity.md)时，验证回执的 `pass` 仅说明结果与缺口已交齐。对应专项写 `unverified`。准出报告逐项列出任务名、编号、原因、责任人和恢复条件，例如“retest BUG-01 等待原机型，QA 接入后复验”“ui TC-02 等待图库授权，QA 补测 P01”。`quality.pending_retests` 或 `quality.unverified_ui` 非空时只能建议不放行。

## 上线反馈

`awaiting-decision` 表示准出建议和知识候选已交付，仍需负责人决定是否发布。负责人确认实际上线版本后，按本需求和构建汇集已核实的事实，手动导入累计快照。导入不会发布版本、改变门禁结论或改写原有缺陷单。

```powershell
python delivery-flow/scripts/flow.py quality-feedback <需求标识> --file feedback.json
python delivery-flow/scripts/flow.py metrics <需求标识>
python delivery-flow/scripts/flow.py report <需求标识>
```

以下示例假定准出前没有缺陷单。用 `flow.py status <需求标识>` 查 `build_commit`，将完整值原样填入 `build`。`skill` 填质量团队专业技能目录名去掉 `volvra-` 前缀后的部分，不能填 `qa-owner`。每条记录使用唯一编号，附 P0、P1 或 P2 级别与可核查的脱敏证据位置。

```json
{
  "build": "3f2a9c1",
  "version": "3.2.0",
  "released_on": "2026-12-20",
  "through": "2026-12-26",
  "records": [
    {"kind": "injection", "id": "I-1", "severity": "P1", "skill": "test-case-design",
     "evidence": "隔离测试记录 I-1", "detected": true},
    {"kind": "audit", "id": "A-1", "severity": "P1", "skill": "acceptance-testing",
     "evidence": "独立重放记录 A-1", "case": "TC-01", "passed": false, "action": "补查媒体索引"},
    {"kind": "defect", "id": "D-2", "severity": "P0", "skill": "device-testing",
     "evidence": "线上复盘 D-2", "discovery": "post", "confirmed": true, "classification": "missed",
     "fixed": false, "closed": false, "reopened": false, "protection": null,
     "review": "风险清单漏掉跨时区恢复", "owner": "设备测试组", "action": "新增跨时区恢复用例并复核修复"}
  ]
}
```

- 注入实验只在授权隔离环境进行，记录每个已知故障是否被发现。抽检由独立人员复查本构建用例，失败写 `action`。
- 缺陷逐单去重。上线前发现填 `pre`，上线后首次发现填 `post`。准出前台账中每张非建议单都要用原编号和级别登记。已判误报填 `confirmed=false`，尚未判定的反馈先核实。
- 线上缺陷分为已验证路径 `verified`、已声明未验证缺口 `gap` 和未识别风险 `missed`。前两种填写 `case` 并核对本版判定。若线上命中已知延期问题，保留 `pre`，原单标 `deferred`，计入线上影响，避免重复计为新逃逸。
- 已确认缺陷填写是否已修复、是否曾关闭、关闭后是否重开。复验第一次就失败且从未关单的缺陷不计为关单后重开。有效回归保护写 `protection` 证据位置，否则填 `null`。每个已确认 P0 逐单写复盘、责任团队和行动。
- 后续快照保持版本和上线日不变，推进 `through`，保留此前编号和发现阶段，补充进展。`status` 保留历次快照，`metrics.quality.feedback` 按最后一份累计快照统计，避免重复累计。

| 指标 | 分子 | 分母 |
| --- | --- | --- |
| 已知缺陷发现率 | 被发现的注入故障 | 所有注入故障 |
| 缺陷逃逸率 | 上线后首次发现的确认缺陷 | 全部确认缺陷 |
| 验证结论抽检失败率 | 结论抽检失败次数 | 抽检次数 |
| 缺陷误报率 | 确认误报数 | 已判定报告数 |
| 缺陷重开率 | 关单后重开过的缺陷 | 曾关闭的缺陷 |
| 风险遗漏率 | 未识别风险导致的线上缺陷 | 线上缺陷，含命中已知延期 |
| 回归保护率 | 有有效回归保护的已修复缺陷 | 已修复缺陷 |

结果给出分子、分母和 0 到 1 的比率。无样本返回 `null`。先看需求和版本，再按严重度和专业技能排查问题。跨需求汇总要按同一观察窗口去重后重算，不平均各组百分比。指标用于改进流程，不给个人排名。

质量 Owner 将复盘结论转成具体变更。缺少场景就补用例，判定失真就补取证或抽检规则，专业判断反复出错就补[盲测题](../../teams/quality/eval/README.md)。记录变更位置和复测结果，下一次快照核实保护是否生效。可复用的脱敏经验交知识团队复核。
