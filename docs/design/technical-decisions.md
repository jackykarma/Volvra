# 技术决策档案

在需求工作区看 `engineering/technical-decisions.md`，按编号查当时的选择、修订和验证证据。跨需求分析可读同目录的 `technical-decisions.json`，用 `requirement_id` 和决策 `id` 联合定位。两种[交付模式](requirement-flow.md)使用同一套回执字段。

各阶段只写自己的产物和回执。流程脚本在校验通过后把决策记入 `flow/state.json` 的 `technical_decisions`。阶段结论为 `pass` 或 `fail` 都保留记录，`needs-human` 和未通过门禁的回执不入档。脚本按状态重建两份导出，直接编辑导出文件的改动会丢失。

## 技术方案回执

`tech-design` 在 `technical_decisions` 数组中逐项列出关键选择。正文和回执沿用相同编号。以下节选用假设的封面缓存需求说明决策字段。提交时按本轮派发补齐[方案评估](design-guards.md)、[工程检查计划及代码设计文件](engineering-quality.md)等要求。脚本将历次通过的方案评估保存在档案的 `assessments` 中。

```json
{
  "stage": "tech-design",
  "executor": "design-session-17",
  "attempt": 1,
  "revision": 0,
  "owner": "volvra-dev-owner",
  "verdict": "pass",
  "tech_grade": "standard",
  "artifacts": ["engineering/investigation.md", "engineering/volvra-tech-design.md", "engineering/code-design.md"],
  "skipped": [{"skill": "volvra-api-design", "reason": "只调整内存缓存，不改接口和持久化格式"}],
  "human_decisions": [],
  "blocking_issues": [],
  "technical_decisions": [
    {
      "id": "TD-001",
      "category": "内存管理",
      "spec_refs": ["prd.md §4.1.1", "prd.md §9 目录切换"],
      "actor": "ai",
      "context": "在长目录中来回滚动时，重复解码封面会阻塞列表刷新",
      "basis": "engineering/investigation.md 第 2 节记录了重复解码的调用栈和内存预算",
      "choice": "仅缓存可见行及其前后各一屏的封面",
      "alternatives": [
        {
          "option": "目录很小时缓存整个目录，回滚无需重新解码",
          "rejected_reason": "大目录下占用随文件数增长，会超过 10 MiB 的缓存预算"
        }
      ],
      "rationale": "内存占用主要取决于屏幕行数，短距离滚动可以复用相邻封面",
      "risks": "快速跳转时可能重复解码，需跟踪解码次数",
      "reversibility": "关闭内存缓存开关即可恢复原有逻辑",
      "reconsider_when": "连续滚动时封面缓存峰值超过 10 MiB",
      "validation": "在一万项的目录连续滚动并切换目录，测量缓存峰值并检查旧目录是否释放"
    }
  ]
}
```

以上决策字段必填。文本不能留空，`spec_refs` 至少引用一条规格。编号从 `TD-001` 起，数字至少三位。每个 `alternatives` 至少有一项，写明备选的适用条件和这次放弃的原因。脚本校验字段、编号和选项重复情况。备选是否可行、依据能否复核，由方案作者和挑战者判断。

派发 `engineering.trace` 的新单还要核对每项决定的 `spec_refs` 是否包含本版验收编号。实现后用 [flow.py trace](engineering-trace.md) 从决定关联的条款回查提交、文件、反例和测试证据。

收到 `engineering.slices` 时，技术方案回执还须交[切片计划](slice-plan.md)。技术决定说明为什么选择这套实现，切片计划说明哪片兑现哪条要求、怎样联测和回退。两份记录共用本版验收编号。

| `actor` | 决策主体 |
| --- | --- |
| `ai` | AI 自主决定 |
| `ai-human` | AI 提议，人工已确认 |
| `human` | 人工指定 |

按实际决策过程填 `actor`，不能从交付模式推断。只有 `light` 方案确实没有关键决定、此前也未记录决定时，才可交 `"technical_decisions": []`，并在回执顶层用 `no_decision_reason` 说明原因。

方案打回重做时，仍提交完整列表。保留所有原编号，按各项的最新内容填写。有变化的项加 `revision_reason`，说明哪条证据或约束促成更改。新增决定使用新编号。脚本只追加有变化的版本，首次决定和当时的验证结果都保留。

## 后续回执

实现与修复中若改选关键方案，先由总控执行 `flow.py revise <需求标识> tech --reason "<改选原因>"`，补齐技术决定后再验证。测试规划或准出评估有新增证据时也可提交完整的 `decision_updates`，没有新证据则省略。

下列阶段的 `decision_updates` 须逐项对应本次派发的 `decision_ids`。首轮方案评审覆盖全部决定，修复验证只核对本次相关编号。两方独立评审时，首份回执的意见暂存于流程状态，收齐后按登记顺序一起导出。漏填、重复或超出范围都会被拒绝。没有派发编号时可省略数组或填 `[]`。

| 阶段 | `summary` 应说明什么 |
| --- | --- |
| `tech-review` | 真实约束、试验和成本能否支持当前取舍，备选在什么条件下更好 |
| `design-challenge` | 哪个假设受到了挑战，反例是否成立 |
| `implementation` | 实际采用了什么，与方案不同的地方及原因 |
| `verification` | 测了什么、观察到什么，问题与决策有何关系 |
| `fix` | 改动范围、是否返工、复验还缺什么 |
| `ux-review`、`product-acceptance` | 该选择对体验和需求验收的实际影响 |
| `knowledge-capture` | 结合历次证据，哪些结论有依据，哪些仍待验证 |

下面节选一次因实现缺陷打回的验证回执。`blocking_issues` 中的新缺陷指向 `quality/defects.md`，`decision_updates` 的证据可以指向记录实际观察的验收报告。提交时按本轮派发填写完整提交号、执行会话、全部专项产物和报告结论，见[质量交付约定](quality-delivery.md)。

```json
{
  "stage": "verification",
  "attempt": 1,
  "revision": 0,
  "owner": "volvra-qa-owner",
  "verdict": "fail",
  "commit": "3f2a9c1b72f65403a21cba09d5498e10b80c51a7",
  "executor": "verification-session-32",
  "isolation": "isolated",
  "conclusions": {
    "quality/volvra-code-review.md": "pass",
    "quality/acceptance-test.md": "fail"
  },
  "artifacts": ["quality/volvra-code-review.md", "quality/acceptance-test.md", "quality/defects.md"],
  "skipped": [],
  "human_decisions": [],
  "blocking_issues": [
    {"id": "BUG-2", "severity": "P1", "open": true, "blocks_release": true, "source": "quality/defects.md"}
  ],
  "decision_updates": [
    {
      "id": "TD-001",
      "result": "unverified",
      "cause": "implementation",
      "summary": "切换目录时实现漏掉了旧封面的释放。修复前无法判断三屏缓存能否满足内存预算。",
      "evidence": "quality/acceptance-test.md 用例 TC-12 的内存快照保留了旧目录引用",
      "defects": ["BUG-2"],
      "rework": "补上切换目录时的释放逻辑，再复测峰值"
    }
  ]
}
```

- `id`、`result`、`cause`、`summary`、`evidence` 必填。证据写明可核对的文件位置、用例、测量或观察结果。涉及缺陷时用 `defects` 列出关联编号，有返工时用 `rework` 说明计划或已完成的工作。
- `result` 只反映本轮对该版决策的验证。证据支持填 `supported`，证据推翻填 `refuted`，未覆盖或证据不足填 `unverified`。即使阶段通过，未测的决定仍填 `unverified`，并在 `evidence` 写明覆盖缺口。
- `cause` 记录问题归因。实现、需求、环境、其他原因分别填 `implementation`、`requirement`、`environment`、`other`。无相关问题填 `none`，归因未明填 `unknown`。`decision` 和 `refuted` 必须同时出现。比如正确实现三屏缓存后，实测仍超过既定预算，才有依据推翻该选择。

## 导出结构与恢复

`technical-decisions.json` 与状态中的 `technical_decisions` 对象一致。顶层保存 `requirement_id`、`mode` 和 `decisions`。轻量方案的空列表理由另存于 `no_decisions[].reason`。

每个 `decisions[]` 元素保留首次决定的全部字段，`revisions[]` 依次保存每次修订的完整内容，`updates[]` 依次保存后续证据。`updates[].revision` 为 0 时指首次决定，为 1 时指第一条修订，依此类推。统计时区分原方案、修订和复测，不能把多轮验证当成多项决定。

脚本附上带时区的 `recorded_at`、阶段 `stage`、轮次 `attempt`、阶段结论 `verdict` 和构建 `build_commit`。实现、验证和修复取本轮校验过的提交，其他阶段取当前构建，尚无构建时为 `null`。技术方案另记 `tech_grade`。回执顶层的 `revision` 沿用 `next` 给出的需求版本，在档案中记作 `flow_revision`，与单项决定的修订号分开。

脚本先保存状态，再写两份临时文件并逐个原子替换。若在两次替换之间中断，两份导出可能暂时不同步。排除文件占用等原因后，再运行 `flow.py next <需求标识>` 从状态恢复，无需重交已入档的回执。
