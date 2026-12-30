# Flow Owner 如何登记分流依据

单模块存量需求若只读现有数据、无界面、可撤回，且没有共享改动、关联事项或未知影响，在 `changes` 如实列出 `read` 及适用的 `feature`、`api`、`rule`。项目红线或 R02、R03 以外的风险不适用合并分析。涉及写入、迁移、并发、依赖或其他变化时要完整登记。符合条件时只合并产品作者对相同原件的读取，保留红线分级和独立审查。质量规划按实际风险判断是否需要额外专项。

用户只需描述目标和现象。总控按[分流规则](flow-routing.md)核对在途任务、目标版本和已有承诺，把查到的事实写成 UTF-8 JSON。脚本按这些事实选择入口材料和技术方案下限。用户把新增水印叫作“修 Bug”，也要先查原版是否承诺过水印。单凭“修”“优化”等词不能决定路径。

## 两份单项示例

假设已查明设置页的帮助文案没有其他调用方，用户只要更换标题。将下列内容保存为 `help.json`。

```json
{
  "relation": "change",
  "goal": "把设置页的帮助改成使用帮助",
  "expected": "只替换原按钮文字，点击后仍打开帮助页",
  "basis": [
    {"source": "sources/request.md", "finding": "用户明确新旧标题和保留的行为"},
    {"source": "app/HelpRow.kt", "finding": "设置页独立按钮，不与其他入口共用"}
  ],
  "existing_code": true,
  "ui_scope": "reuse",
  "pages": ["P01"],
  "modules": ["settings"],
  "changes": ["copy"],
  "shared": false,
  "reversible": true,
  "unknowns": [],
  "risk_review": {"applicable": [], "unknown": [], "basis": "仅显示标题，未改变权限、数据和交互"}
}
```

用户说“优化一下，空相册导出就退出，顺便加水印”。先核实原有功能和当前异常，将修复所需事实保存为 `export.json`，水印作为关联事项保留。

```json
{
  "relation": "harm",
  "goal": "恢复空相册的导出行为",
  "observed": "空相册点击导出后应用退出",
  "expected": "显示空状态，应用保持可用",
  "expected_basis": "现行导出规格要求空相册显示空状态",
  "reported_version": "测试包 A",
  "repro_steps": ["选择空相册", "点击导出"],
  "basis": [
    {"source": "sources/request.md", "finding": "用户报告空相册导出崩溃"},
    {"source": "docs/export.md", "finding": "空相册应显示空状态，规格没有水印要求"}
  ],
  "existing_code": true,
  "ui_scope": "reuse",
  "pages": ["P01"],
  "modules": ["export"],
  "changes": ["fix"],
  "shared": false,
  "reversible": true,
  "unknowns": [],
  "risk_review": {"applicable": [], "unknown": [], "basis": "空相册无文件可写，故障发生在写入前"},
  "related": [
    {"source": "sources/request.md", "goal": "导出时可选水印", "status": "pending", "depends_on": "恢复导出后重查基线"}
  ]
}
```

在业务项目根目录运行。`$flow` 指向本机插件的 `delivery-flow/scripts/flow.py`。在 Volvra 仓库中试读时可直接使用下列相对路径。文件路径和示例编号须按实际项目替换。

```powershell
$flow = "delivery-flow/scripts/flow.py"
python $flow triage --file help.json
python $flow triage --file export.json
```

第一项应返回 `new`、`requirement`、`small` 和 `change`。第二项应返回 `new`、`bug` 和 `defect`，`level` 为 `null`。没有提供任务编号或示例文件尚未就位时，预览会列出 `missing_sources`。预览不建单，不切分支，不表示已经复现。

## 从预览到建单

先由总控选定基准和工作树，按[范围与授权](flow-intake.md)归档来源。下面只启动标题变更，假设项目已提交 `app/HelpRow.kt`，原话保存在 `workspace/REQ-20261229-settings-help-1/sources/request.md`。

```powershell
$rid = "REQ-20261229-settings-help-1"
python $flow triage --file help.json --requirement $rid
python $flow prepare $rid --routing help.json
python $flow next $rid
```

确认 `action=new`、`missing_sources=[]` 才执行 `prepare`。默认半自动，明确要求全自动时在 `prepare` 加 `--auto`。依据 `next.routing.required` 和[入口材料](entry-materials.md)准备变更单、原意和页面约定，完成后运行 `python $flow start $rid --ui --existing-code`。无界面改用 `--no-ui`。只有 `ui_scope=design` 才传设计输入和风格。

未运行 `prepare` 时也可用 `python $flow preflight $rid --routing help.json` 只读核对，首次直接 `start` 同样要带 `--routing`。上面的文案变更和独立 Bug 不检查需求覆盖情况。

若另一项新需求分流为 `brief` 或 `full`，带编号预检会返回 [`coverage`](requirement-coverage.md)。例如，假设已把新增水印的单项事实存入 `watermark.json`，原件已放入新需求目录，可执行以下命令。

```powershell
$watermark = "REQ-20261229-export-watermark-2"
python $flow preflight $watermark --routing watermark.json
```

材料不足时，按 `coverage` 中的 `step`、`skill` 和 `reason` 处理首个缺口，沿用本步派发的输入和摘要。未建单时重跑带事实文件的预检，建单后改读 `next`。`ready` 只表示覆盖检查通过，其余入口要求仍然有效。

已准备的单据沿用保存的事实和模式。旧单按 `next` 继续，无需补填入口字段。发现新事实时重读 `next`，按返回的 `target` 修订。更新入口时用当前修订号替换示例中的 `0`。

```powershell
python $flow revise $rid requirements --routing revised.json --revision 0 --reason "另一个模块也在使用同一标题"
```

`--routing` 只接收一项事实。使用预览结果时取 `routing.facts`，保留已有 `related`。不能提交整份预览、手填等级、跳过阶段或借事实文件修改授权。

## 事实字段

只提交核实的事实。新建简版和完整规格的 `coverage.strategy` 由脚本推导，不能在事实文件中指定。原件相同但模块、风险、基准提交或其他分流事实变化时，也要按[需求覆盖检查](requirement-coverage.md)重新核对。直接从预检启动时，沿用预检时的完整事实文件。

文本写单行脱敏摘要，列表内不重复。使用 JSON 布尔值。每项先核对来源，不把下列例子当作默认值。

| 字段 | 填写方式 |
|---|---|
| `relation` 或 `kind` | 已有承诺偏差填 `deviation`，明显伤害填 `harm`，新增或改变行为填 `change`。前两项对应 `kind=bug`，后一项对应 `kind=requirement`。两者同时给出时须一致 |
| `goal`、`expected` | 本项任务的目标和可核查结果 |
| `observed`、`expected_basis` | Bug 必填实际表现和期望依据。可补 `reported_version` 字符串和 `repro_steps` 字符串列表。需求不填这些字段 |
| `basis` | 至少一项，每项只写 `source` 和 `finding`。`sources/` 相对于任务目录，其他路径相对于项目根目录，使用正斜杠。项目来源使用与基准提交一致的 UTF-8 文本，大小不超过 1 MiB。来源须非空，不允许链接、越界或直接引用其他任务的工作目录 |
| `existing_code`、`modules` | 是否改动存量工程，以及实际模块标识列表。与影响分析沿用同一命名。没有已界定模块时填空列表，按系统级核查 |
| `ui_scope`、`pages` | `none` 对应空列表。`reuse` 和 `design` 列出 `P01` 等页面编号。只有存量项目能复用旧稿。独立 Bug 新增交互需另列需求 |
| `changes` | 非空列表，填写下表中的所有适用变化 |
| `shared`、`reversible` | 是否影响共享组件、规则或数据，能否撤回。回滚代码后仍无法恢复数据时填 `reversible=false` |
| `unknowns` | 调查后仍无法界定的影响范围列表，非空时按系统级核查。预期不明或证据冲突时先调查 |
| `risk_review` | `applicable` 列出适用的 R01 至 R08，`unknown` 列出未排除的风险，`basis` 说明判断依据。项目红线另用 `project` 列出知识库编号，如 `KB-architecture-0002`。未决红线会阻止建单 |
| `related` | 可选列表。每项写 `source`、`goal` 和 `status`。未处理填 `pending`，已有对应任务填 `linked` 并附 `requirement_id`。可用 `depends_on` 说明依赖 |

| `changes` 可选值 | 用途 |
|---|---|
| `copy`、`resource` | 文案、资源。只有单一变化且满足其余微小条件时可走变更单 |
| `interaction`、`layout`、`state`、`visual`、`entry` | 新增或改变交互、布局、页面状态、视觉、入口，须用 `design` |
| `rule`、`feature`、`api`、`data`、`read`、`write`、`dependency` | 规则、新能力、接口、数据、读取、写入、依赖 |
| `performance`、`concurrency`、`analytics`、`mitigation`、`spike` | 性能、并发、埋点、止损措施、关键预研 |
| `shared`、`global` | 共享行为、全局能力 |
| `migration`、`protocol`、`consistency`、`irreversible` | 迁移、已被依赖的协议、关键一致性风险、不可逆操作 |
| `fix` | 恢复原承诺，仅用于 Bug。修复涉及的其他变化也要列出 |

## 性能任务的测量条件

首页首次可用原先约定 1.5 秒，用户反映要白屏几秒，又要求缩短到 500 毫秒。先查目标版本和计时起止。恢复原承诺用 `deviation`，将上限改为 500 毫秒用 `change`。同一请求有两项目标时用 `items` 预览，把后续目标记入 `related`。没有改动界面行为时沿用 `ui_scope=reuse`。新增等待状态或改变点击规则时，单独核对设计范围。

两项的 `changes` 都包含 `performance`。总控先核对样本、设备、用户已有决定和计时工具，可在事实文件中增加以下字段。只写脱敏结论。

```json
{
  "performance": {
    "readiness": "blocked",
    "reason": "验收限真机，当前只有隔离模拟器"
  }
}
```

`ready` 表示可以开始测量，`blocked` 说明已确认的障碍，未核实时用 `unknown`。不填时按 `unknown` 提醒。总控在 `triage` 和 `next` 的 `routing.performance.advice` 看到入口提示。入口记录不授予操作权限，也不裁定是否达标。验证阶段按当前设备、[测试限制](flow-intake.md)和实际记录判断，障碍解除后可在本轮补测。

**确定性能目标。** 启用需求覆盖检查时，产品在写规格前把量化目标写入 `requirement-coverage.json` 对应条款的 `performance`，关联性能澄清项并列为必验。发现漏报性能目标，先修订分流。目标缺依据时回到澄清，不能用测量条件的 `blocked` 或 `unknown` 代替目标。

**在用例评审前核对验收条件。** 矩阵中的每条性能承诺至少要有一条关联用例，性能字段必须与已审标准一致。QA 在 `quality/test-cases.md` 的对应 `### TC-...` 下补一行，继续使用原有追溯和取证字段。不同指标、环境或要单独判定的样本组分开编号。示例中的次数只适用于本例。

```markdown
- 性能：{"metric":"首屏全部可点","unit":"ms","op":"<=","target":500,"environment":"physical","samples":3}
```

| 字段 | 验收要求 |
|---|---|
| `metric`、`unit` | 指标名称和单位。用例写清起止事件、构建类型、冷热状态、样本和计算方法。若约定 P95，每个读数为按事前方法计算的一组 P95，保留原始样本 |
| `op`、`target` | 比较符取 `<=`、`<`、`>=` 或 `>`，目标为有限数值。评审者对照原承诺和已确认修改核实目标 |
| `environment` | `physical` 为 Android 测试真机，`emulator` 为允许用于验收的 Android 模拟器，`host` 为主机命令。设备类型不符或超出授权范围时不得替代 |
| `samples` | 事先确定的正整数，基准和候选各按此次数测量。同一用例逐个读数验收 |

**测量与回读。** 取证标签中至少有一项要求回读，如 `data`、`api`、`device`。在规划回执的 [`case_assets`](test-assets.md) 中将测量脚本列入对应用例的 `scripts`。用[取证命令](test-evidence.md)的 `--exec` 直接执行项目脚本，如 `--exec python tests/measure.py`。设备用例同时指定 `--package` 或 `--ui-plan`，按项目授权选机。脚本在 `VOLVRA_EVIDENCE_DIR` 写入 `readback.json`，例如以下结构。正式运行由脚本采集实际值和完整提交号。

```json
{
  "expected": true,
  "actual": true,
  "performance": {
    "metric": "首屏全部可点",
    "unit": "ms",
    "baseline_build": "入口基准提交",
    "build": "当前提测提交",
    "baseline": [1020, 1030, 1200],
    "candidate": [475, 500, 490]
  }
}
```

`expected` 和 `actual` 沿用原回读断言。本例表示目标画面可点击且打开正确内容。脚本需核对两版使用相同的测试环境、计时方法和样本，在日志中保留逐次观测依据。新项目没有旧版时可省去 `baseline_build` 和 `baseline`。独立评审检查计时代码、样本和日志，脚本校验只覆盖执行记录、构建、设备类型和数值，不判断业务起止事件是否选对。

**无法计时或不达标时。** 有一项候选值超限即记失败，重试不能抹掉失败。不能测量、数据缺项或条件不符时保留缺口，无法执行的用例登记 `unverified`，继续无关功能检查。尚未启动的测量进入[遗留项台账](test-evidence.md#遗留项与自动补测)。总控按原计划核对设备、脚本和样本，条件恢复后安排补测。已开始的操作先核对现场，避免重复执行。

未启用需求覆盖检查的任务，尚未确定量化目标时仍可先准备功能验证。规划中没有性能用例、沿用旧版结果、手工导入通过或没有当前构建合格实测时，均不能给出放行或有条件放行建议。可以交付明确标注“性能未验证”的功能调试包，按实际证据提交不放行结论。总控不为缺设备反复派修。旧任务未保存 `routing.performance` 时不追补这套格式。

## 修订与复核

事实变化后，先重读 `next`，在原工作树运行 `flow.py revise <rid> requirements --routing <事实文件> --revision <当前修订号> --reason "<新依据>"`。重新提交完整单项事实。原有关联事项须保留，已另建任务的 `pending` 可以改为 `linked` 并填写编号。

缩小检查范围或取消原有性能目标时，原负责团队要另交排除依据。例如产品独立复核发现资源没有共享调用方，将新记录保存到 `sources/recheck.md`，在 `basis` 增加该来源和结论，并附 `"reassessment": {"revision": 0, "owner": "volvra-product-owner", "source": "sources/recheck.md"}`。修订号须对应本轮。未确认的 Bug 由 `volvra-qa-owner` 复核。尚有打回项或正式缺陷不能靠缩小范围减免，已登记红线不得删除。

改为 `ui_scope=none` 后不再派发体验走查。若旧版仍有体验条件，即使分级不变也要先复核。用 `reassessment` 指向新增的复核依据，在对应的 `basis[].finding` 中逐项写明编号和不再适用的原因。脚本把旧条件和复核依据一起保存在本次修订历史的 `excluded_ux` 中。

## 只读匹配与拆分

- 明确属于在途任务时，可只传 `{"candidate_id":"REQ-20261229-settings-help-1"}`。返回 `continue` 后核对 `next` 和原暂停原因。多个候选用 `candidate_ids`，结果为 `investigate` 时先查版本和范围。已结束的历史任务需同时提供新事项的事实，历史编号将保留在 `related`。
- 混合请求可以用仅含 `items` 的对象预览，每个元素是一项独立事实。`split` 中逐项查看 `action`。按依赖顺序只启动一单，其他目标写入 `related`，后续按最新基线重新分流。
- `investigate` 先按 `reason` 查证。`new` 时检查 `routing.reasons`、`required`、`omitted`、`minimum_tech_grade` 和来源缺口。独立 Bug 的调查结论和严重度由 QA 按[原版复现](bug-reproduction.md)决定。
