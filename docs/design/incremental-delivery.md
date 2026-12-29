# 6.0 交付范围与复验

新建需求的状态带 `delivery_version=6`。已准备的需求沿用原回执和取证方式。用户明确要求从半自动转全自动时，在原工作目录运行以下命令。

```powershell
python delivery-flow/scripts/flow.py switch-auto $rid
python delivery-flow/scripts/flow.py next $rid
```

切换保留原编号、修订、输入快照、授权、测试限制和评审结果。尚未启动时按自动模式准备 PRD。已到常规确认点时沿用已评审的版本，风格待选且无指定偏好时由体验团队决定。脚本记录模式切换，不代填人工确认。手动暂停、需要决策、授权缺失和门禁失败仍按原原因处理。

## 1. 按影响范围安排工作

`next.delivery` 给出当前范围。准备时先把本次变化写进 PRD 第 9 节，不把旧产品的全部功能抄成新需求。技术设计根据条款、页面数量、已有产品和适用红线得到 `recommended_grade`。设计者核对真实读写方、依赖和风险，按实际情况定级。已有红线仍要求完整方案。

| level | 工程和质量团队的执行范围 |
|---|---|
| small | 单一路径的微调沿用既有规范。满足轻量条件时用 light，跳过两项独立方案评审，保留实现自审、独立工程评审和验收 |
| local | 核对新增行为、异常、相邻入口和核心冒烟 |
| cross-module | 追踪调用方、共享组件和共享数据，补交受影响模块的回归结果 |
| high-risk | 在实现期间分片做独立反例检查。权限、持久化、并发、隐私等风险按实际操作核对 |
| system | 全局组件变更、覆盖广泛的设计或无法归属的变化，回到完整影响范围核查 |

实际差异扩大时按最新派发增加检查。若原方案漏判红线、关键决定或依赖，先修订技术方案并重新规划。全量单元测试、静态检查及正式准出条件继续执行。具体分级依据见 `delivery-flow/scripts/change_scope.py`。

## 2. 复用历史测试设计

在 `context/test-planning.scope.json` 的 `paths` 中填写预计改动的项目相对文件名，再读 `next`。派发测试规划和验证任务时，总控自动从历史需求和本机 Git 公共目录的 `volvra/cases-v6/` 兼容缓存增量导入已评审的用例。只有质量团队在这两个阶段收到 `case_library`，独立评审者先自行列出风险。

按 `case_library.groups` 中的 `asset_ids` 到 `.volvra/testing/cases/active.json` 查当前定义。根据 `selected` 列出的原因，逐项核对冒烟、直接改动、间接调用、共享数据、红线和既往缺陷。对 `same_steps` 里的用例，先比对入口、环境和预期，再合并相同断言。遇到 `needs-review` 先核实需求、设计、代码、脚本和样本是否仍适用。

验证阶段按实际 Git 差异重新推荐。路径不明或用例库损坏时，按本轮材料完整复核。原计划未覆盖的风险要补充回归依据，验收条款或保护决策变化时先修订再重新规划。跨需求只复用测试设计，历史执行不能替代本次验收。

测试规划通过回执可以增加以下两个字段。路径、模块和数据关系由质量团队核实。测试优先级按失败后果决定，不能为缩短时间降低级别。

```json
{
  "impact_map": {
    "smoke": ["TC-01"],
    "modules": {
      "marks": {"paths": ["app/marks/"], "data": ["favorites"], "cases": ["TC-01"]},
      "gallery": {"paths": ["app/gallery/"], "depends_on": ["marks"], "pages": ["P01"], "cases": ["TC-02"]},
      "editor": {"paths": ["app/editor/"], "pages": ["P02"], "motion": ["M01"], "cases": ["TC-03"]},
      "save": {"paths": ["app/storage/Writer.kt"], "risks": ["write"], "cases": ["TC-04"]}
    }
  },
  "case_assets": {
    "TC-02": {"features": ["图库收藏"], "scripts": ["tests/gallery.py"], "environment": "隔离测试库"}
  }
}
```

`paths` 只接受精确文件名或以斜杠结尾的目录。`depends_on` 指向被调用方。数据的读写者共用相同 `data` 名称。`risks` 标明模块风险，影响全局时填 `global`。一个页面、动效或用例涉及多个模块时要在各模块列出。缺省映射时完整验证，未映射项不能继承。

用例评审先完成独立风险清单，再接收 `delivery.impact_map` 和 `delivery.impact_sha256`，核对路径归属、反向依赖和冒烟集。接受后将摘要原样写入评审回执的 `impact_sha256`。绑定已有项目编号、合并或退役用例时，按 `delivery.asset_review` 独立核对受影响的版本和变更，接受后回填 `asset_sha256`。

评审通过后，可共享的定义写入项目用例库 `.volvra/testing/`。项目方可通过 Git 提交并共享，流程不会自动提交或上传。用 `flow.py cases status` 查看现状，`flow.py cases sync --dry-run` 预览历史导入，`flow.py cases sync` 写入本地变更。指定目标项目和恢复用例库的方法见[项目测试资产](test-assets.md)。

## 3. 实现期间的独立检查

工程按模块分片提交，完成一片就执行相关测试并核对页面和动效。回到当前需求分支读 `next`。`delivery.pending_checks` 中每一项都要另派隔离评审者核对真实提交、失败反例和实测结果。`@unmapped` 表示在映射外识别到的高风险差异。以真实值填写以下记录。

```json
{
  "module": "save", "commit": "<完整提交号>", "isolation": "isolated",
  "author": "dev-1", "executor": "review-save-1", "verdict": "pass",
  "test": "cancelBeforeWrite", "counterexample": "写入前撤权，阻塞旧回调后再释放",
  "observation": "回调释放后写入次数为零，重开后原文件摘要一致"
}
```

```powershell
python delivery-flow/scripts/flow.py module-check $rid --file $record
python delivery-flow/scripts/flow.py next $rid
```

有反例未解决时填 `fail`。修复后复核受影响的模块，再提交独立检查。分片检查不能代替整版工程评审。工程自审失败的提交不充当增量基线。最终提交后一定重读派发，核对实际影响范围。

## 4. 本需求内的复验

脚本只在同一修订、同一计划、能核实 Git 祖先关系时计算继承。重命名同时核对新旧路径，沿调用方和共享数据传播。未识别的文件、敏感路径和全局组件发生变化时，完整复查。冒烟、P0、红线、技术决定、已知缺陷、测试限制和相关联动项保留实测。尚未覆盖、证据不足、失败或不稳定的用例不能继承。

- `fidelity.required_pages` 列出本次必须核对的页面。`page_checks` 可只填写这些页面。其余页面必须有同责任阶段的有效记录，脚本保留原构建、原始截图路径及摘要。必要时可以主动重测。首次验证未通过但其中某条页面用例允许继承时，独立 UI 人员仍要核对原件，填写真实来源构建号。
- `motion.required_ids` 对应本次自查或体验验收的动效。其余已通过的项在 `motion.inherited` 标出来源。没有新增行时保留表头和分隔行。未验证和失败的动效仍须处理。
- `delivery.test_batches` 按冒烟、风险、功能、回归列出未执行项。`delivery.inherit` 单列可继承的已通过用例。查阅页和判定表展示来源，不计为本次执行。任一新执行记录优先于继承，已登记失败不得用重试覆盖。原件缺失或变动时不得准出。
- 已经关联新缺陷的用例必须补录当前构建实测或未验证原因。准出仍核对独立验收、页面、动效、缺陷、测试政策和保护决策。

## 5. 并行测试和提前修复

先按[测试取证](test-evidence.md)核对素材、脚本、设备授权和资源预算，按任务的 `pending_capture` 分配执行者。各专项可读取同一操作的原件。每次状态变化使用[实时缺陷协议](quality-delivery.md)登记。先派发 `quality.live.repairs`，把已停测的路径从设备队列移出，其余路径继续。工程在独立工作树修复，QA 保留原构建。正式汇总时核对全部适用专项和已确认的缺陷。

`quality.recovery_queue` 区分脚本、素材、环境、断言及取证缺口。总控核对记录后自行修正脚本、准备样本或恢复环境。仅重试已确认安全的操作，避免重复写入。`recovery_steps` 提示超时、重复错误及待补正回执。先核对实际进程和新证据，再决定继续、交接或改用新修法。用户明确要求延期的事项按原约定保留。进度估算只计首轮待取证时间，不包含未来返工和验收。
