# 暂停期间的独立工作

全自动需求每交回一项结果，总控都重新读 `next`。先处理 `cancel_support` 中的失效任务、分支和知识告警，核对用户限制，再按 `continuation` 行动。主阶段暂停时只执行 `recovery.runnable` 列出的工作。不能自行跳到下游阶段。

| 返回值 | 总控动作 |
| --- | --- |
| `continue` | 继续准备、执行当前阶段或派发可独立完成的工作，不等用户再说“继续” |
| `wait-for-results` | 接收已领取任务的结果，提交后重读 `next`，不重复派发 |
| `resolve` | 处理失效任务、知识变动或基线差异。有旧账核对时先核对，再按原门禁处理修订 |
| `await-decision` | 只交人处理确实待答的事项或最终准出建议 |
| `blocked` | 先核对解除条件和新依据。能恢复就按原规则恢复，否则列出缺口、责任方和解除条件 |
| `done` | 停止调度，保留终止记录 |

`next`、阶段提交与暂停等返回下一步的命令，同时更新 `flow/progress.md`。用 `report` 查看最新进度和详细记录。进度区分当前提交、提测基线、工程自测、原始取证、独立验证和专项结果。每个用例只计一次，重试不能抹掉同构建的失败。进度汇总只检查摘要，正式验收仍须校验原件。总控只把各执行者需要的字段传给对方，不转发整份进度或上游结论。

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
