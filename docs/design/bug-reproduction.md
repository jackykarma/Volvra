# 独立 Bug 的复现、建单与复验

这条路径适用于总控已按[入口分流](flow-routing.md)判为 `bug` 的独立事项。在途需求的验收偏差仍按[原有缺陷流程](quality-gates.md)登记。用户说“有 Bug”只是一条线索。QA 先核实目标版本、已有承诺和实际偏差。

## 原版调查

准备期由 QA 按[入口材料](entry-materials.md)写 `bug.md`。启动后，`bug-reproduce` 的执行者在隔离上下文中核对 `next.reproduction.baseline_commit`。它是本次选定的维护基线。若用户报告的是另一版本，先核对两者关系。不能在维护基线上重现时，保留调查缺口。

复现前先查 `reproduction.restrictions`。仅使用获准的隔离设备和测试样本。延期范围禁止执行。限真机时，回读须同时记录 `"device_kind": "physical"`。遇到 R01 还须保留原件和索引的回读依据。

回执写到 `next.receipt`，沿用[通用字段](requirement-flow.md)。`executor` 填本次执行会话标识，`isolation` 填 `isolated`。`blocking_issues` 留空，不填 `commit`。在 `quality/reproduction.md` 记录执行环境、初始条件、操作、观察结果和调查依据，写明完整基线提交、`outcome` 及对应的条款号。下例为首次确认偏差时的回执。提交号、路径和执行者均为示例，实际以派发和执行记录为准。

```json
{
  "stage": "bug-reproduce",
  "revision": 0,
  "attempt": 1,
  "owner": "volvra-qa-owner",
  "executor": "qa-original-1",
  "isolation": "isolated",
  "verdict": "pass",
  "artifacts": ["quality/reproduction.md"],
  "skipped": [],
  "human_decisions": [],
  "blocking_issues": [],
  "reproduction": {
    "outcome": "confirmed",
    "baseline_commit": "2a13e9176bf3b415325c89d3a72896a1e8f32c1d",
    "clause_ids": ["4.1.1"],
    "source": "导出规范 4.1.1",
    "environment": "本地测试环境与空相册样本",
    "steps": "导出空列表",
    "actual": "IndexError",
    "expected": "返回空状态",
    "severity": "P0",
    "red_lines": [],
    "evidence": ["quality/reproduction/original.json"]
  }
}
```

`source`、`environment`、`steps`、`actual`、`expected` 等文字用一行脱敏摘要。`clause_ids` 引用 `bug.md` 的验收条款。`red_lines` 列出适用的 R01 至 R08，不能少于入口已确认的范围。原件放在 `quality/reproduction/`，至少提供一份能核验完整提交、环境、实际和期望结果的回读或日志。JSON 回读中的 `baseline_commit`、`environment`、`actual` 和 `expected` 要与回执逐项相同。普通日志用 `.log` 或 `.txt`，须能查到这四项的值。涉及 R01 或限真机时必须有 JSON 回读。截图、录屏只作补充。

脚本核对字段、原件格式和摘要。执行者与评审者仍须核实原件来自所述版本和环境，且覆盖同一反例。受限原件留在 QA 目录，交给产品和工程的内容须脱敏。原件按提交时的摘要校验，补证另存新文件。

| 判定 | 回执和后续动作 |
|---|---|
| 偏差已证实 | `pass` 和 `confirmed`。结果须有差异，按[缺陷与打回标准](../../teams/quality/standards/defect-and-blocking-standard.md)填写 `P0` 或 `P1`。涉及红线时按 `P0` 处理。进入技术设计，此时还没有交付构建 |
| 缺少复现条件或结论不明 | `fail`，`reproduction` 填 `outcome: inconclusive`、`reason` 和 `next_step`。记录尝试和缺口，等待新证据后再查。需人决定时用 `needs-human` |
| 现有行为符合约定，需产品复核用户期望 | `pass` 和 `expected-behavior`。产品在 `bug-assessment.md` 引用该结论和原约定，回执顶层填写 `assessment`。选 `requirement` 时由总控按当前修订号重新分流，选 `no-change` 时交回 QA 核实 |
| 目标版本已有修复，或核实仅为环境等问题 | `pass` 和 `already-fixed` 或 `no-product-defect`。提交核验依据。没有未决问题时以 `no-change` 结束调查，不登记修复、关单或准出建议 |

产品给出 `assessment=no-change` 后，QA 仍须独立核实。确有偏差交 `confirmed`，已排除偏差交 `already-fixed` 或 `no-product-defect`。证据不足交 `inconclusive` 并说明补证办法。意见仍不一致时交 `needs-human`。不能再以 `expected-behavior` 发起相同复核。

后三种 `pass` 结论都按目标版本的现行承诺填写 `expected`。实际结果须与该承诺相符，不填 `severity`。仍须填写 `clause_ids` 和 `red_lines`，无适用红线时 `red_lines` 填 `[]`。未能复现的偶发问题仍需调查。若有事项需负责人决定，或本轮发现必需知识有误，请用 `needs-human` 暂停。核实后才能按 `no-change` 结束调查。

**结束调查前逐条核实。** 只要证实一项偏差，就可以用 `confirmed` 交给工程分析。若要以 `already-fixed` 或 `no-product-defect` 结束，`clause_ids` 和报告须列出 `bug.md` 的全部验收断言。报告逐条说明实际结果如何符合承诺，或根据哪些原件排除了产品缺陷。条款号须完整，例如 `4.1.20` 不能代替 `4.1.2`。

有多条断言时，在 JSON 回读的 `clause_ids` 中列出该原件核实的编号，或在对应的日志里写明编号。原件合起来须覆盖所有断言。涉及 R01 或限真机时，每一条都须有符合要求的回读。若只缺 `4.1.2`，保留已核实的原件，补查这一条，再把新旧原件一起列入 `evidence`。只有一条断言时，原件可以省略编号。

## 从原版反例到正式缺陷

1. 工程按 `bug.md` 调查根因和同源位置，核实最小修复范围。P0 至少采用标准方案，红线要求完整方案。原版复现者不能兼任设计、开发或工程评审。
2. QA 在 `test-planning` 同时交测试计划和 `quality/defects.md`。使用[缺陷单字段](quality-gates.md)，编号为 `BUG-1`。构建、级别、来源、版本与环境、复现步骤、实际和期望结果均与复现回执一致。证据字段引用原件相对路径。关联用例依次列出原始反例、同源变体、相邻行为，三条用例要能区分不同的错误。关联用例须覆盖适用红线，首条须覆盖全部原断言。P0 缺陷的首条用例须为 P0。
3. 独立用例评审先列风险，再核对 `review_inputs` 及原件。评审通过后才登记 `BUG-1`。脚本检查当前修订、用例版本和单据摘要，拒绝由规划者代审。退回后保留原始证据。
4. 若修改原反例的前置条件、操作或断言，在原版重新执行。规划回执增加 `reproduction_update` 对象，写入新用例的 `signature` 和新的 `evidence` 路径列表。签名取 `qa_evidence.plan` 的 `signatures` 中对应项，缺失时门禁也会返回需要的值。补充回读写入同一 `signature`，日志则需包含该签名。新证据须能证实原偏差，另有不同问题时单独处理。

## 修复与关单

工程按 `quality.fix_ids` 执行 `fix`，逐项填写 `fixes`。遵循[工程质量要求](engineering-quality.md)，保留同一回归测试的失败与通过记录。修复提交须从原版和最近一次经 QA 核实的失败构建派生。工程评审或提测检查退回时重交修复，原失败对照不变。

独立 QA 在修复构建上重新运行关联用例，按[测试取证](test-evidence.md)归档本轮结果，并在 `quality/retest.md` 逐单复验。重开原单须有本构建关联用例失败、不稳定的证据，或有独立专项核实的实际偏差。写清失败现象和证据，以本次失败构建作下一次对照。原始反例、变体、相邻行为和各来源的确认都通过后才能关单。原版取证不计入修复版通过率。

缺少设备或样本时，逐条登记未验证和恢复条件。复验用例中有未验证项、没有失败或不稳定项，且专项未发现其他偏差时，复验结论填“待补测”，保留原回归保护用例。缺陷仍为 `pending-retest`，沿用上次真实失败对照，不重开、不派修。

脚本核对后把原单列入本轮交付记录的 `pending_retests`。QA 可交出已测结果和缺口，继续产品验收和质量评审。未关单前，准出报告须列明缺陷编号，只能建议不放行。条件恢复后按[遗留项与自动补测](test-evidence.md#遗留项与自动补测)补验原单。旧流程不支持“待补测”或需要负责人裁定时，用 `needs-human` 暂停。

关单后仍按派发完成适用的体验走查、产品验收、质量交付评审、准出评估和经验记录。放行由负责人决定。

若体验走查打回或技术修订后再次进入 `fix`，先核对 `quality.fix_ids`。有待修单时仍逐项交付。只有 QA 已关闭原单，且没有待修或待复验缺陷时，派发才会列出 `reproduction.followup_base`。此时把 `fixes` 写成空列表，保留关单历史。新提交须继承已关单的修复，相对派发的基线有可核实的代码变化。空提交或只更新交付材料不能通过。新构建仍要经过工程评审、提测检查和独立验证。
