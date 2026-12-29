# 项目知识分层与维护

项目沿用现有 `.volvra/knowledge/` 和 Git 历史。已有项目先运行 `status`、`check`，用 `init` 补缺失模板。旧条目不用批量改名或重写。新增字段见[条目标准](../../teams/knowledge-data/standards/knowledge-entry-standard.md)。[交互版](../html/data-knowledge-lifecycle.html)可按层查看接入材料和责任人。

## 首次接入

从插件目录运行以下命令。后文的 `$project` 是目标仓库，知识库、代码提交和需求目录均属于它。文件参数相对当前目录解析，经验导入的相对路径从目标仓库计算。

```powershell
$kb = 'teams/knowledge-data/scripts/kb.py'
$project = 'D:\Projects\Example'
python $kb --root $project init
python $kb --root $project status
python $kb --root $project check
```

画像确认后可运行 `python $kb --root $project check-profile`，只检查生效条件，不生成索引。生效画像须为 `active`，版本为正整数，已登记确认人、确认日期和可查到的基线提交。流程预检和启动检查当前画像，`pack` 按相同规则检查需求固定版本中的画像。

| 层级 | 已有材料时 | 缺少资料时 | 谁负责和何时刷新 |
| :--- | :--- | :--- | :--- |
| L0 通用规范 | 按专业技能读取插件标准 | 提交缺口和可复现案例 | 插件维护者在升级时核对差异。投递清单记录插件版本 |
| L1 项目全局 | 按提交核对技术栈、资产边界、构建与测试环境 | 新项目先确认红线和约束，骨架提交后实测并补画像 | 项目负责人确认。画像变化后更新版本号，重新提交 |
| L2 业务场景 | 通过原系统定位条款、组件和交互规则 | 访谈与实现分别取证，补充正反例，无法查证的记为问题 | 产品、业务或体验负责人裁定。来源修订后同步再复核 |
| L3 模块约定 | 从接口、测试、技术决策核实边界 | 先调查本次涉及模块的入口、写入点和依赖 | 工程团队核实，项目负责人确认。接口和依赖变更时复核 |
| L4 实现事实 | 按提交读取源码和测试，图谱辅助定位 | 无实现时保留待验证假设 | 工程和质量团队回到当前版本验证。索引可重建，决定的原因、反例和验证方法写入条目 |

产品、业务、UX、UI 各自选择链接、聚合或共建模式。完整输入示例见[来源登记、试读与知识起草](../../teams/knowledge-data/standards/intake.md)。已有外部知识库时，宿主使用获准的连接按修订试读，脚本接收结构化结果。仅同步来源不会向需求投递知识。同步时提供 `reference_id` 和 `applies_when` 会生成引用候选。没有事实时写入 `wiki/open-questions.md`，不要把代码现状写成业务约束。

图谱默认关闭。获准项目按[图谱说明](../../teams/knowledge-data/standards/graph.md)启用。接入或骨架提交后核对首个版本。启动、打包和合入复核时自动核对提交。工具缺失或与构建不一致时，检索继续使用条目和全文索引，调查人员用源码与 Git 复查。合入由人完成，框架不安装钩子，不监听后台事件。

## 批准与投递

以下操作中的确认人、依据和时间必须来自实际决定。CLI 记录决定，不验证操作者身份。项目沿用仓库和原系统的授权。

```powershell
python $kb --root $project review KB-ui-0001 activate --by '确认人' --reason '已核实的审批位置'
python $kb --root $project check
```

正式流程启动前提交画像与知识库。缺少生效画像、画像与固定版本不一致、基线不可查或测试环境未就绪都会阻断启动。阶段输入由总控执行 `next` 下发的命令生成，`flow.py` 不导入知识库模块。按以下顺序筛选。

1. 在 `knowledge_commit` 读取画像和条目，只保留已生效、仍有效且获准投递的内容。当前来源撤权优先于旧快照。只有质量团队负责的阶段可在 `pack` 中使用 `--include-restricted`。
2. 读取本需求 `prd.md` 和本阶段可选的 `context/<阶段>.scope.json`。L1、`required: true` 以及需求中明确引用的知识编号作为必需依据。其他条目先按阶段领域筛选。无查询时保留领域和编号顺序。
3. 对可见内容建立内存索引。按编号、功能、模块、符号、文件路径、别名、图谱关系和中文双字词匹配。SQLite FTS5 可用时采用 BM25，否则按匹配词计分。相关条目扩展一跳，依赖和冲突并列投递。层级偏好只影响已命中的条目。
4. 按字符预算整条装入，默认 60000 字符。必需依据缺失或放不下时命令返回失败。普通遗漏记在清单。清单还记录代码版本、来源、命中原因、可能过时的依据和正文摘要。当前包与历史副本分别在 `context/` 和 `context/history/`。门禁核对版本、阶段、可见范围和正文。
5. 调查发现新模块时，把附加范围写入该阶段的范围文件并重跑原命令。路径只参与匹配，不能借此加载指定文件。以下为回收站示例。

```json
{"query":"恢复照片时同时清理","modules":["feature-trash"],"symbols":["TrashCleanupWorker"],"paths":["app/Trash.kt"]}
```

## 核对工程与画像

6.0 新需求启动时，总控从固定知识版本读取已经确认的画像，把 `base_commit` 与当前工程提交对比，记录 `knowledge_baseline`。每次生成阶段包，`pack --current-facts` 再从所选工程提交核对目录、入口文件、版本声明与变动路径。包内的 `current_facts` 和历史副本保留提交号。未提交的工作区内容不会混入结果。需要复查时可以单独运行只读命令。

```powershell
python $kb --root $project facts --commit <知识提交> --code-commit <工程提交>
```

项目负责人可在已确认画像的头部用 `released_commit` 记录实际发布的提交。缺少可查记录时，包内标明未登记。开发中版本号、标签、准出建议都不能证明已经发布。工程观察只说明该提交包含哪些文件和声明，运行行为和业务意图要按需求、设计与实测依据核实。

画像基线之后有工程变化、阶段没有投递业务条目、条目可能过时或没有工程观察时，阶段记录标注 `needs_refresh`。执行者依据 `knowledge_health` 回查本轮材料，必要时补充检索范围和知识候选。收尾时 `knowledge/feedback.json` 汇总非受限阶段的复核线索。复核提示本身不暂停流程，必需依据有误仍按原规则处理。原画像、负责人确认记录和设备授权保持不变。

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

阶段回执可以按以下形式记录实际使用情况。每个编号在一次回执中只能出现一次。`used`、`unused` 和 `error` 必须已经投递。`missed` 只记录漏掉的编号。没有反馈时只统计投递量。

```json
{"knowledge_feedback":[{"id":"KB-code-0001","result":"error","reason":"定时任务也能写入删除时间，需补查第二处写入点"}]}
```

必需条目报错时流程暂停，按负责人决定继续或重走需求确认。回执只在通过校验后计入统计。用 `flow.py metrics` 和 `report` 查看条次。准出建议之后的 `knowledge-capture` 接收 `knowledge/feedback.json`，受限反馈只汇总数量。错误触发复核，未采用不代表过期。经验候选按事件去重，单独核对原因、干预与效果，未经确认不生效。

```powershell
python $kb --root $project intake --candidates workspace/REQ-20261226-trash-cleanup-001/knowledge/candidates.md
python $kb --root $project stale --since '上次复核提交'
python $kb --root $project impact
```

上面的提交占位符需换成实际提交号。代码合入后先预览，确认影响范围后在 `stale` 末尾加 `--mark`。外部来源变更先同步修订，权限撤回使用 `revoked`。脚本停用已撤权来源，替换由本工具生成且内容未被修改的相关上下文正文，保留历史清单。自行修改过的副本见 `cache.manual_review`，宿主缓存、历史 Git 中的许可引文需由原系统和项目负责人按授权处理。

- 仍成立时运行 `review <编号> refresh --by <确认人> --reason <依据>`。来源变化要重复 `--source` 传入完整列表。到复核日后用 `--review-on` 指定新的日期。引文或结论变化要另建候选。
- 替代时在新候选上填写 `supersedes`，执行 `activate` 同批更新新旧状态。无后继时用 `retire` 作废，驳回候选用 `reject`。两者保留决定人和原因。复核日只提醒，失效日停止投递。
- 知识库操作会校验并更新索引，普通校验失败会恢复原文件。中断后先核实剩余的 `.write.lock`、工作区差异和索引。知识库由项目方另行提交。
- 提交后新需求使用新版本。旧需求保留原提交，`next` 提示已投递依据变化，`impact` 列出受影响的需求和阶段。负责人明确决定换版后才使用 `flow.py revise <需求标识> requirements --refresh-knowledge --reason <决定依据>`，重新确认范围。新旧版本留在流程历史中。

## 验证检索效果

将已人工标注的同一组需求保存为 JSON 数组。下面的编号仅示范格式，评测前要对照所选知识版本和团队可见范围标注。

```json
[{"stage":"implementation","query":"恢复回收站照片","expected":["KB-code-0001"],"forbidden":["KB-quality-0002"]}]
```

执行 `kb.py --root <项目> evaluate --commit <知识提交> --domains architecture,code,experience --samples samples.json --k 10`。比较 `baseline` 和 `ranked` 中的召回率、精确率、漏检、无关比例和禁投命中。该对比针对同一批可见条目的排序，图谱和字符预算的最终影响还要核对实际投递清单。没有样本的比率返回空值。
