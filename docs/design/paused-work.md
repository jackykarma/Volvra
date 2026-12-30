# 暂停期间的独立工作

全自动需求每交回一项结果，总控都核对最新派发。写入命令已返回 `next` 或完整动作时直接使用。工作区变化、收到异步结果或回复中断时再查 `next`。先处理 `cancel_support` 中的失效任务、分支和知识告警，核对用户限制，再按 `continuation` 行动。主阶段暂停时只执行 `recovery.runnable` 列出的工作。不能自行跳到下游阶段。

| 返回值 | 总控动作 |
| --- | --- |
| `continue` | 继续准备、执行当前阶段或派发可独立完成的工作，不等用户再说“继续” |
| `wait-for-results` | 接收已领取任务的结果，提交后重读 `next`，不重复派发 |
| `resolve` | 核实超时或失效任务，处理知识变动或基线差异。有旧账核对时先核对，再按原门禁处理修订 |
| `await-decision` | 只交人处理确实待答的事项或最终准出建议 |
| `blocked` | 先核对解除条件和新依据。能恢复就按原规则恢复，否则列出缺口、责任方和解除条件 |
| `done` | 停止调度，保留终止记录 |

`next`、阶段提交与暂停等返回下一步的命令，同时更新 `flow/progress.md`。用 `report` 查看最新进度和详细记录。进度区分当前提交、提测基线、工程自测、原始取证、独立验证和专项结果。每个用例只计一次，重试不能抹掉同构建的失败。进度汇总只检查摘要，正式验收仍须校验原件。总控只把各执行者需要的字段传给对方，不转发整份进度或上游结论。

## 入口缺少指定授权

核对用户意图、原任务和项目约定。确认缺少执行许可时，只做必要的只读核对和项目规定的基线验证。新单无需先初始化、分流或编写产品材料。已有单据处于准备阶段时沿用编号，不覆盖原路由。以下为全自动新单的示例，半自动省略 `--auto`。

```text
python delivery-flow/scripts/flow.py pause REQ-20261230-catalog-edit-1 --auto --approver "目录负责人" --scope "仅调整目录显示名" --reason "项目约定要求负责人明确确认，尚未收到许可"
```

命令只登记流程元数据。`flow/state.json` 记录 `status=paused`、`stage=entry` 与 `pause.kind=authorization`。全自动返回 `continuation=await-decision`。同一事项重复暂停和读取 `next` 不会重复派发。未获许可时保持暂停，普通恢复和调整模式都不能代替授权。

收到对应授权人的明确答复后，先核实来源，再把脱敏记录保存为 JSON。示例结构如下。

```json
{"approver":"目录负责人","scope":"仅调整目录显示名","approved":true,"evidence":"本次变更单内负责人明确同意上述范围的记录位置"}
```

执行 `python delivery-flow/scripts/flow.py resume REQ-20261230-catalog-edit-1 --confirm authorization --decision grant.json`。脚本要求授权人、范围与暂停记录一致，明确同意且有依据。身份和依据真实性由总控核实，示例不能作为许可。拒绝、范围变化或证据不足时不得继续原操作。授权通过后回到准备阶段，保留历史。若返回 `needs_routing=true`，补齐事实后执行 `prepare --routing`。已完成分流的任务继续原有入口检查，范围修订后重新核实权限。

## 准备阶段等待答复

完成 `prepare` 后，若项目画像等信息须由用户确认，先在原单登记等待，再把问题交给用户。仅限 `stage=entry` 且 `status=preparing`、分流已完成的需求。把问题写成一行脱敏文字，它会出现在进度页。

```text
python delivery-flow/scripts/flow.py pause REQ-20261230-catalog-edit-1 --waiting --reason "请确认项目画像中的最低支持版本"
```

`pause.kind=entry-answer` 时停止准备和预算计时。重复登记同一问题或读取 `next` 都不会重置等待起点。收到答复后，把一行脱敏记录存为 UTF-8 文本，在原单执行以下命令。

```text
python delivery-flow/scripts/flow.py resume REQ-20261230-catalog-edit-1 --confirm entry-answer --decision answer.txt
```

恢复后继续准备，按原要求核对项目画像和入口材料。此命令只登记答复，不会自动确认画像或批准操作。缺少执行许可时按[入口授权](#入口缺少指定授权)处理。只登记实际发生的等待，不能追扣过去的离线时间。

## 整单预算与执行中断

阶段回环次数只能约束单个阶段。同一版先后在方案、用例、工程和提测退回时，各阶段都可能没有超限。新任务另存 `dispatch_budget`。`next` 在准备材料和派发阶段前检查整单预算。`status` 返回原始状态和当前 `budget`，`report` 说明停派原因。旧单不追补预算或改写历史。

| 触发条件 | 处理 |
| --- | --- |
| 默认累计 90 分钟，或跨阶段累计返工 4 次 | `action=checkpoint`。先汇报首个可用版本、已测指标、剩余风险、已用时间与返工原因。若有具体新依据，可自主续办一次，保证至少还可用 30 分钟、再返工 2 次。 |
| 自主续办后再次达到任一上限，或用户指定了整单预算并达到任一上限 | `budget.needs_user=true`，全自动也停止新派发。交代可用成果和未验证范围。只按用户明确决定续办或终止，不把沉默当成授权。 |
| 连续 30 分钟没有状态写入或已核实的心跳 | `budget.reasons` 含 `inactive`。核实原进程、设备和最近证据。超时本身不证明任务退出，禁止重复启动。单独核实失联不增加额度。 |

首次 `prepare` 或直接 `start` 可按用户约定传 `--budget-minutes 45`。修订、切换模式和普通恢复均不重置预算。

### 读懂用时和返工

进度页、`next` 的 `progress.runtime` 和 `metrics` 按下表统计。时间单位为秒。

| 指标 | 计算方式 |
| --- | --- |
| 总历时 `elapsed_seconds` | 从首条历史记录到查询时刻，含等待和中断。流程终止、调查结束或已交负责人作准出决定时，计至最后一条记录。 |
| 已用派发预算 `budget_seconds` | 与 `budget.active_seconds` 一致。从预算首次落盘起，计入准备、开发、评审、等待子任务及允许独立工作的自动暂停。已登记的确认等待、手动暂停和执行中断不计。旧单没有预算时为 `null`。 |
| 确认等待 `confirmation_wait_seconds` | 从明确登记等待到恢复，含仍在等待的时间 `current_wait_seconds`。修订、终止或切换模式解除确认时，等待也随之结束。 |
| 正式返工 `formal_reworks` | 以整单预算的返工次数为准。旧单按历史退回记录统计。同版技术方案收齐两方评审后合并退回只计一次。准出不放行不计返工。 |
| 失败回执 `failed_receipts` | 每份已受理的 `fail` 回执计一份。两方评审都失败、另有两次单独退回时，共 4 份失败回执、3 次正式返工。 |
| 格式补正 `format_errors` 和门禁补正 `gate_failures` | 分别按 `format-error` 和 `gate-fail` 记录计次。均不占返工额度，也不计入失败回执。 |

例如，准备 5 分钟后登记等待，1 小时后收到答复，再准备 1 分钟，总历时为 66 分钟，已用预算 6 分钟，确认等待 60 分钟。预算按状态记录间的时间计算。未登记的离线空档可能已计入预算，无法据此推算实际工时，也不能把总历时与预算的差额全部算作确认等待。

原有字段保留原口径。`metrics.total_seconds` 只算首末历史记录的间隔，`human_wait_seconds` 只算已恢复的人工暂停，`loop_backs` 按历史回环标记统计，缺少标记时计入所有 `fail`。`progress.runtime.rework` 仍按阶段列出失败回执数。

### 核对和恢复

`budget.token` 对应当前单据版本。读取 `next` 不算进展。长任务持续 15 分钟未交回结果时，核对实际进程和新产物。确认仍有进展，可运行 `python delivery-flow/scripts/flow.py heartbeat <需求标识> --token <当前标记>`。禁止只靠定时心跳维持执行。标记失效就重读 `next`，不要覆盖并发写入。

收到 `checkpoint` 后先收齐在途结果。用 `python delivery-flow/scripts/flow.py checkpoint <需求标识> --file <核对文件>` 提交脱敏 JSON，再读 `next`。核对文件示例如下。

```json
{
  "token": "取自本次 next.budget.token",
  "actor": "auto",
  "worker": "stopped",
  "evidence": "原验证进程已退出，设备空闲，提测提交与已归档原件一致",
  "next_step": "恢复中断原件，只重测未完成的授权返回路径"
}
```

只有 `inactive` 必填 `worker`。核实仍在运行填 `active`，继续接收原任务的结果，不重复领取。已退出填 `stopped`。用户明确续办填 `actor=human`，按决定用 `minutes` 指定额度，省略时按 90 分钟、4 次返工续办。已有剩余额度不会缩短。记录只给总控核对，不替代授权、独立评审或准出决定。

脚本没有常驻进程，停派在下一次查询或申请新任务时生效。宿主或总控确认运行中的执行者退出时，可立即运行 `flow.py pause <需求标识> --interrupted --reason "<停止依据>"`。在原工作树核对设备、提交、上次回执和证据目录。先恢复原件，按 `resume --decision <核对记录>` 回到原阶段，原回环与门禁计数保留。暂停不能强停已经启动的外部命令。仅发现心跳过期时先核实，不能自动清理设备或作废在途证据。

进度只用已实际执行的去重用例估算剩余首次取证时间，排除未验证项。到达检查点、没有实测或摘要损坏时不估算。即使显示估计，也不含修复、复测和后续验收。

## 测试延期与设备限制

在目标项目运行以下命令。文件为 UTF-8 JSON，路径按插件位置展开。

```bash
python delivery-flow/scripts/flow.py test-policy <需求标识> --file <决定文件>
python delivery-flow/scripts/flow.py support <需求标识> --file <专项回执>
```

`test-policy` 只记录用户已经明确给出的决定。例中仅限制系统交付，不影响其他本地测试。

```json
{
  "actor": "human",
  "scope": "系统真实分享",
  "rule": "physical-only",
  "cases": ["TC-021"],
  "defects": ["BUG-006"],
  "reason": "留到真机验证"
}
```

- `scope` 是稳定的范围名，`cases`、`defects` 至少给一组实际编号。规划前尚无编号时，先按范围登记用户决定。拿到用例后，总控按 `bind_test_scopes` 提示提交 `{"actor":"auto","rule":"bind","scope":"系统真实分享","cases":["TC-021"]}`。映射不能改变或解除原限制，无需再问用户。缺陷限制也适用于其关联用例。用例改号时核对映射，沿用用户原意。
- `physical-only` 限真机。普通测试仍优先用可用测试真机，其次用模拟器。限真机的 Android 用例用 `--package` 或 `--ui-plan` 绑定应用。没有真机时仅登记未验证，不能用手工导入的通过结果、模拟器或其他用例抵扣。
- `defer` 暂不执行，不能导入通过或失败。仅限真机和延期同时生效时，先遵守延期。限制不改需求、缺陷级别或授权，也不放宽准出条件。
- 同名范围按最后一次明确决定执行，原记录保存在 `state.test_policies`。仅在用户明确解除时提交 `{"actor":"human","scope":"系统真实分享","rule":"clear","reason":"用户已解除设备限制"}`。不同范围独立保留。变更前停下受影响的操作，变更后重新核对所有在办专项的授权和设备。旧领取记录作废，已提交的报告按原范围留档。
- 继续旧需求时核对已有明确决定，缺登记就补录。不要把测试笔记中的猜测当作用户决定。已给过的答复不重复询问。

## 核对旧版缺陷台账

旧版验证回执被门禁拒绝、随后修订技术方案且台账为空时，`step=reconcile` 只核对已消费的最后一份失败回执。由新开的独立 QA 会话执行。原样复制任务的 `step`、`revision`、`attempt`、`build`、`receipt_sha256`、`report_sha256`，填实际 `executor` 和 `isolation=isolated`。这里的修订和构建取自旧回执。

全自动技术或工程返工超限时，如果收到改变用户路径的需求，可以在核清旧账、结束在办专项、评审或撤回候选后直接修订需求或体验。原暂停原因随影响记录保留，未关单缺陷继续追踪。手动停止、授权待答和待核实失败回执仍需先处理。带 `fidelity` 的界面专项按[页面编号](page-fidelity.md)交回发现与复验依据。

- 原件可验证时填 `result=restored`。逐条核实 `exception_cases`。确有用例、环境、证据或需求争议时按[质量门禁](quality-gates.md)填写 `case_exceptions`。不得为了通过校验臆造归因。脚本用原计划、原构建和执行记录重算失败，保留阻塞单、待核实用例及红线缺口。原回执、阶段历史、当前提测提交和正式阶段不变。
- 无法恢复时填 `result=unrecoverable`、具体依据 `reason` 和后续安排 `next_step`。有新证据后按 `recovery.retry` 补核。还不能确定原单和必验范围时，先找回原件。能确定范围时，新构建仍须逐项独立验证、复验关单。缺失的旧附件要明确披露，不能推算结果或补造原件。

## 独立修复和专项检查

技术方案返工超限时，先按[候选修复约定](quality-gates.md)处理 `candidate` 和 `review`。核对已有修复提交，满足原验收基线、范围、回归和独立性要求时可据实登记，不重复修改代码。没有可独立修复的项目时说明依赖。评审通过后再按当前提交派发专项。缺陷修复只剩外部依赖或工程返工超限时，也可按派发清单检查。

| 任务 | 输入与限制 |
| --- | --- |
| `ux-walkthrough` | 新会话只接收脱敏的角色、场景、目标、禁止操作、构建和报告路径。先盲测，不能看设计稿、用例、实现说明或操作路线 |
| `ui-fidelity` | 质量团队按指定设计材料逐页对照，分别注明真实窗口、合成布局和未验证条件 |
| `qa-regression` | 按 `scope` 中的用例编号回归。排除 `excluded_cases`，不得执行受阻路径 |
| `qa-retest` | 按 `scope` 中的缺陷编号验证独立反例。多张单共用同一用例时只核对能分离的行为，不得跑被排除的整条用例 |

1. 总控给每项任务分配独立会话，先用 `support` 领取，再执行。领取时从任务复制 `step`、`task_id`、`revision`、`commit`，填写实际 `executor`、`isolation=isolated` 和 `verdict=running`。同一设备、可写图库或测试数据串行使用。只读和离线工作可并行。
2. 完成后把逐项依据写在任务指定的 `report`，原始材料保存在同一专项目录。沿用领取字段，再次用 `support` 提交。将 `verdict` 改为 `checked`、`findings` 或 `blocked`，写明 `summary`。按任务的 `scope` 分列已核对的 `checked` 和未覆盖的 `gaps`，不得遗漏或重复。没有任何可核对项时填 `blocked`。已核对 `physical_only` 项必须填 `device_kind=physical` 并在报告中留真机依据。
3. 主流程仍暂停。每次收到结果先读返回的新队列。遇到会话中断或 `cancel_support`，确认执行已停止，用 `task_id`、`verdict=cancelled` 及 `reason` 撤销领取。出现新的可用证据或环境时，用 `blocked_tasks` 中的 `step`、`task_id`、`verdict=retry` 和 `reason` 重派。不能无依据重试。
4. 恢复正式流程后，质量汇总者按 `quality.support` 的路径和摘要核对发现、版本和未覆盖项。新缺陷按正式回执登记，变更过的功能在正式构建上重测。不得用专项报告代替验收回执、独立复验或准出评审。

### 超时核对

领取满 30 分钟没有交回，或领取时间无法核实时，`recovery.overdue` 列出待核实的专项。还有可派任务时先继续其他工作，否则 `continuation` 返回 `resolve`。超时不会自动撤销、重派或重放操作。原会话仍在执行时可以继续交回结果。

总控核对进程、设备和最新原件。确认执行已停止后，按原 `task_id` 和 `executor` 提交撤销，注明核实依据。撤销保留领取历史和原始材料。

```json
{"task_id":"<原任务编号>","verdict":"cancelled","executor":"qa-01","stopped":true,"reason":"已核实原进程退出，设备已交还，原始回读已归档"}
```

只有取得新依据后才用 `blocked_tasks` 中的原编号重派。重读 `next`，另派独立会话领取新编号，报告写入新路径。旧编号的迟到结果不再受理。

```json
{"step":"qa-regression","task_id":"<原任务编号>","verdict":"retry","reason":"已核对原始回读，未执行的步骤可在恢复后的隔离设备继续"}
```
