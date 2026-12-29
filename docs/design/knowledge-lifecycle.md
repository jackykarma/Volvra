# 项目知识分层与维护

项目沿用现有 `.volvra/knowledge/` 和 Git 历史。已有知识库先运行 `status`、`check`，只在缺少模板时用 `init` 补齐。无需批量重写旧条目。新增字段见[条目标准](../../teams/knowledge-data/standards/knowledge-entry-standard.md)。[交互版](../html/data-knowledge-lifecycle.html)可按层查看接入材料和责任人。

## 首次接入

首次建库时，从插件目录运行以下命令。后文的 `$project` 是目标仓库，知识库、代码提交和需求目录均属于它。`--input` 和 `--samples` 的相对路径从当前目录计算，`--candidates` 的相对路径从目标仓库计算。

```powershell
$kb = 'teams/knowledge-data/scripts/kb.py'
$project = 'D:\Projects\Example'
python $kb --root $project init
python $kb --root $project status
python $kb --root $project check
```

新项目只做配置时，先记录平台、测试环境和已有约束。此时画像可为 `candidate`，没有代码时 `base_commit` 填 `none`。首个需求的预检返回 `new_phase=baseline` 后，工程团队才按需求选型、验证骨架，知识团队在骨架提交上实测并补齐画像。

`check` 允许候选画像，通过后重建通用索引。画像确认后再运行只读的 `python $kb --root $project check-profile`。生效画像须为 `active`，版本为正整数，已登记确认人、确认日期和可查到的基线提交。预检与启动另查画像第八节的测试环境，每项都应为“已验证”或“不适用”。第二节工程检查未验证会给出提示。

| 层级 | 已有材料时 | 缺少资料时 | 谁负责和何时刷新 |
| :--- | :--- | :--- | :--- |
| L0 通用规范 | 按专业技能读取插件标准 | 提交缺口和可复现案例 | 插件维护者在升级时核对差异。投递清单记录插件版本 |
| L1 项目全局 | 按提交核对技术栈、资产边界、构建与测试环境 | 新项目先确认红线和约束，骨架提交后实测并补画像 | 项目负责人确认。画像变化后更新版本号，重新提交 |
| L2 业务场景 | 通过原系统定位条款、组件和交互规则 | 访谈与实现分别取证，补充正反例，无法查证的记为问题 | 产品、业务或体验负责人裁定。来源修订后同步再复核 |
| L3 模块约定 | 从接口、测试、技术决策核实边界 | 先调查本次涉及模块的入口、写入点和依赖 | 工程团队核实，项目负责人确认。接口和依赖变更时复核 |
| L4 实现事实 | 按提交读取源码和测试，图谱辅助定位 | 无实现时保留待验证假设 | 工程和质量团队回到当前版本验证。索引可重建，决定的原因、反例和验证方法写入条目 |

产品、业务、UX、UI 各自选择链接、聚合或共建模式。接入模式为“待定”时，只能登记问题。完整输入示例见[来源登记、试读与知识起草](../../teams/knowledge-data/standards/intake.md)。已有外部知识库时，宿主使用获准的连接按修订试读，脚本接收结构化结果。仅同步来源不会向需求投递知识。链接模式下，来源状态为 `available` 时可提供 `reference_id` 和 `applies_when` 生成引用候选。没有事实时把问题写入 `wiki/open-questions.md`，不要把代码现状写成业务约束。

图谱默认关闭。获准项目按[图谱说明](../../teams/knowledge-data/standards/graph.md)启用。接入或骨架提交后核对首个版本。启动、打包和合入复核时自动核对提交。工具缺失或与构建不一致时，检索继续使用条目和全文索引，调查人员用源码与 Git 复查。合入由人完成，框架不安装钩子，不监听后台事件。

## 批准与投递

下例假定已有一条经负责人批准的候选。执行前换成实际编号、确认人和决定依据。`review` 用执行当天的日期写入确认记录，不验证操作者身份。权限沿用仓库和原系统的授权。

```powershell
python $kb --root $project review KB-ui-0001 activate --by '确认人' --reason '已核实的审批位置'
python $kb --root $project check
```

正式启动前单独提交知识库。首次启动时，`flow.py` 核对工作区画像与最近一次知识库提交中的画像，固定 `knowledge_commit`。有 `knowledge.command` 的阶段，由主会话按 `next` 给出的命令执行 `kb.py pack`。两套脚本通过命令和文件交接。[各阶段检索领域](data-layer.md#93-上下文投递)由阶段配置决定。

1. 在 `knowledge_commit` 读取画像和条目，只保留已生效、仍有效且获准投递的内容。当前来源撤权优先于旧快照。只有质量团队负责的阶段可在 `pack` 中使用 `--include-restricted`。
2. 合并可选的 `prd.md`、本阶段的 `context/<阶段>.scope.json` 和命令行查询词。L1、`required: true`、查询中出现的知识编号以及 `--require` 指定的编号都是必需依据。其余条目先按阶段领域筛选。没有查询词和图谱线索时，必需依据排在前面，同组按领域和编号排序。
3. 对可见内容建立内存索引。按编号、模块、符号、路径、别名、图谱关系和中文双字词匹配。全文检索有 SQLite FTS5 时采用 BM25，否则按匹配词计分。层级偏好只影响已命中的条目。`related_entries` 只扩展一跳，`requires` 与 `conflicts_with` 则沿关系继续补齐。依赖和冲突双方都要能投递。
4. 按默认 60000 字符的预算整条装入。普通条目装不下时写入清单的 `omitted`。必需依据缺失或装不下时，命令返回失败，正文改为缺口说明，`delivered` 为空。先按 `missing_required` 补核依据或预算，再重新组包。
5. 调查发现新模块时，更新当前阶段的范围文件并重跑原命令。`paths` 只参与匹配。脚本不会自动读取 `change.md` 和 `bug.md` 做知识检索。假设缺陷修复必须核对 `KB-code-0001`，可在 `context/fix.scope.json` 中这样写。

```json
{"query":"KB-code-0001 恢复照片时同时清理","modules":["feature-trash"],"symbols":["TrashCleanupWorker"],"paths":["app/Trash.kt"]}
```

当前包和同名清单在 `context/`，历史副本和 `manifest.json` 在 `context/history/<阶段>/<摘要>/`。`pack` 按两份正文各自的位置换算画像和条目中的相对链接，两份正文都须符合字符上限。核对 `chars` 和 `sha256` 时使用正文旁的清单。重跑不会修订旧归档中的链接。

## 核对工程与画像

对于 `delivery_version=6` 的需求，总控启动时对比画像的 `base_commit` 和当前工程提交，记录 `knowledge_baseline`。每次生成阶段包，`pack --current-facts` 再核对工程提交。已有构建时，除实现、修复阶段外，按构建提交核对。没有指定提交时默认使用 HEAD。未提交的工程文件不会混入这份观察记录。

清单里的 `current_facts` 只展示部分线索。脚本过滤不可展示的路径后，最多列出 32 个变动文件、24 个顶层目录和 16 个入口文件候选。漏列某条路径仍可能有实际改动。需要复查时，可将下例中的两个占位符换成真实提交号。

```powershell
python $kb --root $project facts --commit '知识提交' --code-commit '工程提交'
```

项目负责人可在已确认画像的头部用 `released_commit` 记录实际发布的提交。缺少可查记录时，包内标明未登记。开发中版本号、标签、准出建议都不能证明已经发布。工程观察只说明该提交包含哪些文件和声明，运行行为和业务意图要按需求、设计与实测依据核实。

画像基线之后有工程变化、包内没有投递任何条目、条目可能过时或缺少工程观察时，阶段记录标注 `needs_refresh`。仅缺某个业务领域的条目不会单独触发提示。执行者依据 `knowledge_health` 回查本轮材料，必要时补充检索范围。原画像、确认记录和设备授权保持不变。提示本身不暂停流程。

## 跨需求复用测试用例

项目用例库位于目标仓库的 `.volvra/testing/`，由质量团队维护，与 `.volvra/knowledge/` 分开存放。独立评审通过后，总控保存可共享的用例正文、条款、页面、动效、风险、模块映射和来源摘要。验证或准出评估后，再更新关联缺陷的编号、等级与状态。项目方审核并提交这组文件后，其他克隆可通过 Git 获取同一版用例。流程不会自动提交或上传。

对 `delivery_version=6` 的需求，总控在派发测试规划和验证任务时，自动从 `workspace/` 和 6.0 的兼容缓存增量导入历史用例，跳过当前需求。缓存通常位于 `.git/volvra/cases-v6/`，同仓库各工作树共用。可用 `git rev-parse --git-common-dir` 确认 Git 公共目录。

同一需求的同一修订优先采用可核实的工作区记录。规划摘要未变时不重复导入。缺少评审记录、文件摘要不符或来源冲突时，查看 `warnings` 核对原件。

也可从插件目录手动检查。`cases status` 只读现有用例库，`cases sync --dry-run` 预览导入和复核结果，`cases sync` 将变更写入目标项目工作区。

```powershell
$flow = 'delivery-flow/scripts/flow.py'
python $flow --root $project cases status
python $flow --root $project cases sync --dry-run
python $flow --root $project cases sync
```

有可复用脚本、测试样本或特定环境时，质量规划者在 `test-planning` 回执提供 `case_assets`。脚本和样本路径相对于项目根目录。只记录脱敏的环境条件和获准复用的步骤。受限用例标记 `restricted: true`，不进入共享库。不要写入凭据、个人数据和受限引文。

```json
{"case_assets":{"TC-001":{"features":["照片收藏"],"scripts":["tests/favorites.py"],"fixtures":["tests/fixtures/gallery.json"],"environment":"本地合成图库，初始收藏为空"}}}
```

总控仅向质量团队的测试规划和验证汇总派发 `case_library`。独立评审的盲测阶段不接收该字段。提交后文件的可见范围由仓库权限决定。

1. 规划前将预计改动的项目相对路径写到 `context/test-planning.scope.json` 的 `paths`，再读取 `next`。验证时按需求基线与待验提交的实际差异重新选择。
2. 查看 `groups` 中的 `selected`，按 `asset_ids` 到 `.volvra/testing/cases/active.json` 查当前定义。核对冒烟、直接改动、调用方、共享数据读写方、相关红线和历史缺陷。保留未映射的用例。遇到未知文件、全局组件、敏感路径或无法计算差异时按完整范围复核。
3. `same_steps` 仅说明操作与断言摘要相同。复用前核对本轮条款、数据、入口和预期，审查脚本后再执行。实际改动超出计划时先补规划和评审。跨需求不能沿用历史通过结论或原始证据。

用例库缺文件或摘要不符时，先按本轮材料完整规划。核实本地改动后，从同一可信 Git 版本恢复整组文件，再预览同步。用例编号、版本、合并和退役规则见[项目测试资产](test-assets.md)。

## 回流和复核

阶段回执可以记录实际使用情况。每个编号在一次回执中只能出现一次，且须填写非空的 `reason`。`used`、`unused` 和 `error` 必须已经投递。`missed` 只记录未投递的编号。没有反馈时仍统计组包次数、投递数和预算遗漏数。

```json
{"knowledge_feedback":[{"id":"KB-code-0001","result":"error","reason":"定时任务也能写入删除时间，需补查第二处写入点"}]}
```

回执通过校验后才计入统计。必需条目标为 `error` 时流程暂停，交负责人核实后决定继续或重走需求确认。普通条目报错留待复核，未采用不代表过期。用 `flow.py metrics` 和 `report` 查看统计。

准出建议之后，`knowledge-capture` 不另组包。有投递记录时，总控生成 `knowledge/feedback.json`。其中 `summary` 汇总全部记录，`feedback` 和 `refresh` 排除允许访问受限知识的阶段。原始反馈原因留在回执里。知识团队按事件去重，写入本需求的 `knowledge/candidates.md`，不直接修改知识库。

[体验设计](ux-design.md)的复盘区分实测与偏好。可复验的取舍、结果和反例可进入 `experience` 候选。用户明确纠正且允许复用的偏好，只在事件摘要注明适用范围和脱敏出处，交 UX 或 UI 领域负责人按已选模式核对。自主选案、单次交稿、默认确认或用户未回复，都不足以推断长期偏好。

**导入经验。** 负责人同意收录后，在流程外运行下例的 `intake`。该入口只接收架构、代码、质量、经验四个领域。每条使用完整的 `markdown` 围栏，状态为 `candidate`，`confirmed_by` 和 `confirmed_at` 均填 `none`，正文保留“结论”“例外与反例”“怎样核实”三个二级标题。产品、业务、UX、UI 另按[领域起草规则](../../teams/knowledge-data/standards/intake.md)处理。没有候选时写明“本需求没有新增候选”及理由即可。

```powershell
python $kb --root $project intake --candidates workspace/REQ-20261226-trash-cleanup-001/knowledge/candidates.md
```

**合入后复核。** 将下例的占位符换成上次复核的提交号，首次复核用画像基线。外部来源变更时先用 `source-sync` 同步修订。

```powershell
python $kb --root $project stale --since '上次复核提交'
python $kb --root $project impact
```

先核对预览结果。确认后加 `--mark`，直接受文件变更、来源异常、日期或错误反馈影响的生效条目会转为 `stale`。图谱提示的间接影响列在 `indirect`，要另查调用方。脚本跳过状态为 `aborted` 的需求，只沿用仍对应同版条目的错误反馈。可用 `--reported` 补充待查编号。

**撤回授权。** 在来源同步记录里用 `revoked` 表示撤权。`revoked` 和 `denied` 都会阻止投递，旧的固定版本也受影响。脚本把本工具生成且正文未改的相关包替换成撤权提示，保留清单。无法安全替换的副本见 `cache.manual_review`。宿主缓存和 Git 历史中的许可引文由原系统和项目负责人按授权处理。

- **仍然成立。** 生效或待核条目可执行 `review <编号> refresh --by <确认人> --reason <依据>`。更新来源时按原顺序重复 `--source` 传入完整列表。若来源数量变动、带逐字引文的条目要换来源、结论改变或已到失效日，都要另建候选。
- **复核日和失效日。** 到达 `review_on` 后，组包会提示复核。若执行 `stale --since <提交号> --mark`，该条目转为待核。确认仍成立时用 `--review-on` 登记新的复核日。到达 `expires_on` 当天就停止投递，不能靠刷新日期延长原条目。
- **替代或作废。** 新候选的 `supersedes` 指向生效或待核条目，新旧条目须归属相同、可见范围一致。执行 `activate` 同批更新新旧状态。无后继时用 `retire` 作废，驳回候选用 `reject`。两者都会将条目标为 `retired` 并保留决定人和原因。
- **写入中断。** 批量写入时脚本校验变更并更新索引，普通校验失败会恢复原文件。中断后先核实剩余的 `.write.lock`、工作区差异和索引。知识库由项目方另行提交。
- **在途需求。** 提交后新需求使用新版本，旧需求保留原提交。收到 `knowledge_alert` 时，用 `impact --requirement <需求标识>` 核对本轮变化。当前阶段已投递的来源被撤权、移除登记或条目到期时，`complete` 会拒收，需要重新组包。

**更换固定版本。** 负责人明确决定换版且流程允许修订需求时，执行 `flow.py revise <需求标识> requirements --refresh-knowledge --reason <决定依据>`，重新确认范围。若因必需依据有误暂停，先通过 `resume --decision` 处理暂停。待放行决定的需求、已经确认原版问题的独立缺陷，均不能用这条命令重置入口。

## 验证检索效果

将已人工标注的同一组需求保存为 JSON 数组。下面的编号仅示范格式，评测前要对照所选知识版本和团队可见范围标注。

```json
[{"stage":"implementation","query":"恢复回收站照片","expected":["KB-code-0001"],"forbidden":["KB-quality-0002"]}]
```

执行 `kb.py --root <项目> evaluate --commit <知识提交> --domains architecture,code,experience --samples samples.json --k 10`。样本列表不能为空。`baseline` 按领域和编号取前 10 条，`ranked` 从命中项和必需项中按检索得分取前 10 条。比较召回率、精确率、漏检数、无关比例和禁投命中。比率的分母为零时返回空值。评测不模拟实际组包的图谱扩展、依赖与冲突补齐或字符预算，最终投递结果还要查阶段清单。
