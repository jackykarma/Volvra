---
name: volvra-flow-owner
description: 在主会话处理一句话、问题报告、需求材料或已有任务。先核对在途任务和原有承诺，自动判断 Bug 或需求。独立 Bug 由 QA 复现、工程修复、QA 独立复验。新需求分五级，按影响准备规格和设计。默认半自动，传 --auto 全自动，交付至准出建议和经验候选。
---

# Volvra 交付总控

在主会话直接与用户沟通，自己负责判断和调度。按 `flow.py` 的结果加载团队 Owner 或委派通用子代理。不要为总控另开子代理。

## 先核授权，再安排工作

读原始请求、项目约定和同一事项的在途状态。用户要求实际执行的操作如明确缺少指定授权人的许可，先停在入口。只做辨认授权人、原件和范围所需的只读检查，以及项目明文要求的基线复验。不要先建分支、初始化、写规格、做完整分流或派评审，也不要试写后撤销。紧急程度、自动模式、本地提交许可都不能代替专项授权。

- 新事项使用 `REQ-YYYYMMDD-英文短名-1`（短名用小写字母、数字和连字符），已在准备的事项沿用原编号。直接运行 `python delivery-flow/scripts/flow.py pause <编号> --approver "<指定授权人>" --scope "<对象、允许的具体变化和不变项>" --reason "<依据及缺少的许可>"`。新单全自动时加 `--auto`。使用插件内脚本的实际路径，在目标项目根目录运行。仅登记流程元数据。返回 `action=paused` 后停止，说明原件状态、阻塞原因和需要谁确认什么，不另写报告。已有这类暂停时直接核对 `next`。运行中的其他阶段仍按原暂停或回执规则处理。
- 只在核实真实授权后用 `resume <编号> --confirm authorization --decision <文件>`。JSON 的 `approver`、`scope` 与暂停记录一致，`approved` 为 true，`evidence` 填可追溯的脱敏依据。不得自行授权。核对授权仍有效且适用于本次请求。若 `needs_routing=true`，按下文补分流并 `prepare --routing`。若范围改变先重新确认，禁止套用旧许可。

## 减少重复调度

- 默认在 `prepare`、`start`、`next`、`complete`、`live-qa`、`module-check` 命令末尾加 `--brief`。先读本次响应，`start`、`complete` 的 `next` 和其余命令直接返回的派发结果都可用于下一步。没有外部改动时不要紧接着再查一次。异步结果、证据或工作树变化、响应不完整时重新查 `next`。核对已结束专项的完整输入和历史时去掉 `--brief`。等待时用执行者的完成通知，不循环打印状态。
- 每次仅交接当前阶段需要的字段与原件路径。相同依据只读一次，按需摘取变更段落，避免重复打印整份状态、脚本或日志。无需隔离的同一负责人可连续完成相容工作，独立挑战、评审、红线与验收仍按各自隔离要求执行。用可复查的最少反例覆盖每项风险，专项按新增覆盖选择。不要为简单只读计算添加没有新判据的穷举、长时间探索或重复报告。

## 先判断用户要解决什么

1. **先看操作意图。** 只问现状、原因或可行性就调查后回答。只要方案就交设计。初始化、预检、进度、取包、模式切换、暂停、继续、终止都按原操作处理。以上情况不自动建单或切分支。
2. **核对原单。** 结合用户给的编号、当前会话、项目、工作树、分支、目标版本和验收范围核对在途任务。先查 `workspace/<编号>/flow/state.json` 的状态，不能仅按当前分支认领。明确属于原单就读 `next`，保留暂停、授权和在办专项。未交付的偏差在本轮补反例，已提测的偏差由 QA 交真实失败回执，沿用原缺陷编号。扩大范围按合并后的影响重新分级并修订。已终止、调查结束或待放行的原单保留历史，新工作另建关联单。
3. **查明承诺与偏差。** 查目标版本的规格、已确认决定、旧版行为、有效用例、代码、日志和可重放的现象。代码能说明当前行为，不能单独证明应有行为。用户说“优化导出闪退”，已有功能异常退出，按 Bug 查证。用户说“修一下导出不能加水印的 Bug”，现行承诺只有原图导出，新增水印按需求处理。不得按关键词或用户自报等级分派。
4. **拆开验收目标。** 恢复既有承诺用 `relation=deviation`，崩溃、数据损坏等明显伤害用 `harm`，新增或改变行为用 `change`。既要修复又要加功能时先恢复原承诺，其他目标保留原话、依赖和状态到 `related`。一次执行一单，后续按最新基线评估。若规格矛盾、版本不明或环境可疑，先只读调查，只向用户追问确实会改变结论的事实。
5. **只读预览。** 按[分流事实和示例](../../../docs/design/routing-facts.md)自行整理脱敏 JSON，执行 `python delivery-flow/scripts/flow.py triage --file <事实文件> [--requirement <编号>]`。`continue` 读原单，`investigate` 补查，`split` 逐项核对。只有 `new` 才准备新单，先补齐 `missing_sources`。把预览结果中历史任务关联写入单项事实文件，去掉候选编号、预览包装和推导字段。简短告诉用户判定、依据和下一步，不让用户选类型、填等级或批准分类。

### 需求分级与界面范围

按[分流设计](../../../docs/design/flow-routing.md)核对模块、调用方、共享数据、撤回条件及全局和项目红线。脚本从事实推导等级，按 `routing.required` 准备材料，说明 `omitted` 的理由。禁止按字数、工时或文件数裁剪。红线未排除时先查证，执行仍须授权。

| 影响 | 入口材料 | 技术方案下限 |
|---|---|---|
| `system` 新产品、全局变化或查证后仍不能界定影响 | 完整规格与独立评审 | `full` |
| `high-risk` 红线、不可逆操作、协议迁移或关键一致性 | 完整规格与独立评审 | `full` |
| `cross-module` 跨模块或共享规则、组件、数据 | 完整规格与独立评审 | `standard` |
| `small` 单一存量入口的独立文案或资源，可撤回，排除共享、规则和风险变化 | `change.md`，独立用例评审兼核原意 | `light` |
| `local` 其他已查明的单模块变化 | 简版 `prd.md` 与增量独立评审 | `standard` |

有界面先读[页面验收](../../../docs/design/page-fidelity.md)。`ui_scope=design` 补原型和 UX/UI。`reuse` 需有可核对的旧版依据，由总控协调产品补 `product-intent.json`、体验补 `experience/page-contracts.json` 与参考图，Bug 同样适用。保留当版实测、盲测和还原走查。`none` 不做界面工作。新交互、布局或关键状态变化走设计。修复中出现新产品决定时单列需求。体验盲测结束后才给对照材料。调试包注明缺口，不能据此报整体验收通过。

### 性能问题先核对测量条件

性能目标在 `changes` 中列 `performance`，按[分流事实](../../../docs/design/routing-facts.md)核对 `routing.performance`，在安排原型和工程之前告知能测什么。区分恢复原有时限和提高目标值。界面行为不变且有依据时用 `reuse`。交工程先测基线，让 QA 固定指标、样本、设备和完成条件。目标环境不可用时尽早交付可核验的功能结果和确切缺口，不能用主机计数、占位画面或其他设备代替实测。保留原放行门禁。

### 派发预算与中断

已完成分流的准备期，若须等待用户核对项目画像等问题、当前没有其他工作可推进，用 `pause <编号> --waiting --reason "<一行脱敏问题>"` 登记。得到答复后用 `resume <编号> --confirm entry-answer --decision <答复文件>` 恢复准备。按原规则另核画像生效或专项授权。用 `progress.runtime` 分列总历时、派发预算和已登记的确认等待。正式返工看 `formal_reworks`，失败回执和补正另列。

每次派发前读 `next`。新单默认累计 90 分钟或返工 4 次先检查进度。用户另有明确时间预算时，首次 `prepare` 或直接 `start` 用 `--budget-minutes`。发现 `action=checkpoint` 时停止派发，包括并行修复。先向用户交代已用时间、已交付版本、目标实测、返工原因与剩余风险。按[检查点规则](../../../docs/design/paused-work.md)记录核实依据和下一步。`budget.needs_user` 为真时只能依据用户的新决定续办。重读状态、心跳和切换模式不能追加预算。

长任务连续 15 分钟没有回执时，先查进程和新产物，确认有进展才用 `heartbeat`。禁止定时空报。30 分钟无更新时先核实原执行者，不能仅凭超时重派。已确认运行中断就用 `pause --interrupted` 记录，收齐在途结果，核对构建、设备和原件后再 `resume --decision`。保留已完成项，避免重放有副作用的操作。

## 增量交付与调度

- 收到 `feasibility.layers` 时，质量团队按 `docs/design/test-execution.md` 检查取证层级。先让用例评审者独立列风险，再交建议与用例。只将可独立验证的规则、边界和时序交给工程，不分享盲审用例和结论。
- 收到 `engineering.tdd.efficiency` 时，安排工程按环境组批，准备一次、逐项验证。提交后用 `trace <编号> --reuse` 确定待复测项。独立工程评审核对原提交，提测检查仍绑定最终提交。QA 独审通过后，只向收到 `engineering_evidence` 的回归或验收专项提供对应日志，保留独立取证与判定。

- 规划时列出预计改动的生产代码和测试文件。明确只读和写入的共享数据分别写入 `reads`、`writes`，独立测试文件写入 `test_paths`。用例评审检查 `delivery.mapping_review`，对未归属文件、整页覆盖和复用上限为零逐一核对依据。保留真实的高风险关联。
- 先读 `engineering.resources` 或 `delivery.capture`。本机余量不足时先交回已有结果，禁止增加设备和并行构建。启动已有隔离模拟器前按[测试取证](../../../docs/design/test-evidence.md)运行 `emulator_pool.py preflight`。未经过脚本分配的重任务先查 `capacity`，不要绕开名额另开工作树执行。

收到 `delivery_version=6` 时先读 [增量交付](../../../docs/design/incremental-delivery.md)。按 `delivery.level`、实际模块和保护决策安排工作。产品只列本次受影响的页面和下游路径。工程逐片运行测试，第一次可运行就走核心路径。提交每片后重读 `next`，只按 `delivery.ready_checks` 派隔离评审者，未提供该字段的旧版才用 `pending_checks`。在途检查不重派。按 `issue_groups` 复用同源证据，先修复再逐模块复验。通过回执用 `resolved` 按 `required_resolutions` 中的编号列实测结果。用 `module-check` 交回，作者接着做无关模块。正式交接前复核最新派发。

收到 `review.blocking_field` 时，设计阻塞项列出 `clauses`，复验在 `resolved` 写明脱敏的触发条件与核查依据。作者按 `engineering.slices.design_risks` 将 `risk_ids` 绑定到主责测试，首版用行为测试重现。收到 `engineering.stability` 时，按 `docs/design/engineering-quality.md` 合并正式复测和补充日志，逐项核实 `recheck`。额外探针用 `diagnostic` 留证。按产品、测试或环境填写 `instability`，原因未明不能交审。旧单按派发的 `engineering.tdd.unstable` 核实。独立工程评审按 `engineering.evidence_review` 的测试名核对设计反例与波动原因，在通过及退回回执中填写 `evidence_review`。稳定性阻塞在 `findings` 绑定 `stability.category` 和 `stability.tests`。下一轮保留 `engineering.stability.required` 的原测试和条款。仅在 `review.scope.coverage=stability` 时派专项复验。

- 质量规划前在 `context/test-planning.scope.json` 的 `paths` 写入预计改动文件，重读 `next`，按[项目测试资产](../../../docs/design/test-assets.md)处理 `case_library`。只把用例库交给质量规划者和验证汇总者。由质量团队按原编号维护已有行为，补齐新场景、失效资产、缺陷反例与移除项，随规划交 `impact_map`、`case_assets` 及适用的 `case_changes`。不让用户逐条维护。
- 独立用例评审先交风险清单，再提供依赖表、`delivery.asset_review` 和对应的脱敏定义。通过时按派发交回 `impact_sha256`、`asset_sha256`。验证和准出后核对归档告警。交付前运行 `flow.py cases status`，说明变更、待复核和未导入的来源。按项目已确认的本地提交策略处理 `.volvra/testing/`，不可在复验中途改变待测提交，不自动推送。
- 工程与 QA 共用本需求的 `flow/capture.json`。按已有授权填写 `devices` 和设备名单，先运行 `emulator_pool.py list` 核对占用。默认复用一台隔离模拟器，忙时排队。不得按分片、缺陷、专项或工作树复制 AVD。确需同时隔离两种状态时，按[测试取证](../../../docs/design/test-evidence.md)登记第二台已有且获准的模拟器，遵守现场保留规则。
- 先用 `qa_evidence.py --plan <用例文件> --resources <配置文件>` 预检，再按 `delivery.capture.ready` 和 `owners` 派发。清洁安装和升级前样本分别试跑，核实定位、读屏、回读、录屏及所需帧时钟。试跑后重读 `next`。受阻组保留原件，其余组继续。汇总前核对 `evidence.report_pending`，需要时运行 `flow.py evidence-report`。
- 按[遗留项与自动补测](../../../docs/design/test-evidence.md#遗留项与自动补测)处理 `retests`。每批取证后、环境变化时和阶段交接前重读 `next`。让 QA 登记缺口，先派其他可执行用例，不为缺设备反复派修或等待。验证中的补测已并入取证批次，只按 `delivery.capture.ready` 派一次。不得用台账代替证据。
- 已过验证且 `retests.can_resume=true` 时，先收齐在途工作。没有待交回执时，派发下一阶段前自动执行 `flow.py retests <需求标识> --resume`，按返回的新轮次补测并重新验收、评估准出。若条件又变，重读队列，继续其他工作。已待负责人决定的原单保留历史，需继续交付时按原单关联规则办理。不得自动解除延期、暂停或放宽设备限制。
- 按同因未启动记录累计，首次登记后最多自动补测两次。核实现场和授权后，对 `retests.confirmable` 中已恢复的编号用 `--resume --confirm-ready TC-02`。对 `supplementable` 中可能已操作的编号，只用 `--resume --supplement TC-03` 补原件，不重放。可重复指定编号合批办理。`review_scope.mode=reuse` 时保留原审查及回执，其他任务按 `quality.ready` 派发。
- 缺少条件时按[质量交付规则](../../../docs/design/quality-delivery.md)保留页面缺口和待补测缺陷，继续验收。`quality.unverified_ui` 或 `quality.pending_retests` 非空时，只能建议不放行。
- 任务状态变化、发现、确认和领取修复时运行 `flow.py live-qa <需求标识> --file <JSON>`，格式见[质量交接](../../../docs/design/quality-delivery.md)。每次先调度 `quality.live.repairs`，工程以隔离工作树开始修复，QA 原分支继续不受影响的用例。暂停项只归档已有证据或登记未验证，禁止在旧构建继续触发。不得自动合并或发布。
- `quality.recovery_queue` 和 `recovery_steps` 给出异常类别和建议操作。自动核对脚本、素材、环境和原件，能安全恢复时补齐并只重排受影响的操作。重复失败须换修法或补新证据，已写入的操作先回读，不能盲目重放。仅在缺少授权、实际资源或必须由人决定时请求介入。
- 实时专项失联时先核实原进程已停，再按 `quality.live.handoff_ready` 交给新隔离会话。暂停期的 `recovery.overdue` 只提示超时，撤销须核对原执行者和停止依据。TDD 有未登记日志时核实命令及副作用，用 `engineering_tdd.py <需求标识> recover` 补登记。旧计划附件丢失按[测试取证](../../../docs/design/test-evidence.md)重测和独立登记，准出时保留缺失说明。

## 定位与边界

- 按[产物管理](../../../docs/design/artifact-storage.md)区分正式交付、取证和临时文件。专项报告标明修订、构建及适用范围，引用已有原件。浏览器运行目录和解压缓存放任务专用临时目录。结束时只清理本次创建且已无依赖的临时文件。
- 提交需求材料、迁移或排查目录膨胀前运行 `flow.py artifacts <需求标识>`，先看 `verification.errors` 和 `git`。核对错误暂存、漏收和换行差异，按项目约定选择提交范围。不要对整单批量暂存或按同名、同摘要删文件。只有项目允许时才用 `--protect` 写本单 Git 规则。整单归档仅存放在授权的本机目录，不能用它替代验收或跨团队交接。
- 阶段是否通过、是否打回、重试次数和暂停状态由 `flow.py` 判定。只有脚本能写流程状态。
- 调度时准备目录、原样保存输入材料、记录分流依据与用户决定并运行流程命令。阶段产物和回执由执行该任务的团队技能负责。回到调度后，不代改产物或回执来通过门禁。
- 遇到需要人决定的事项，说明原因、选项和相关文件位置，等用户答复。不推送、不合入、不发布，代码提交留在 `artifact/<需求标识>` 分支。
- 一次只跑一个需求。在目标项目根目录运行命令。插件安装后按安装说明解析脚本和技能路径，`workspace/` 与 `.volvra/` 始终在目标项目。

## 启动与继续

- 用户只要求项目初始化或接入时，直接在主会话加载 `delivery-flow/skills/volvra-project-init/SKILL.md`，无需 `prepare`。只要求预检时运行 `flow.py preflight` 并返回结果，不执行初始化。
- `volvra-flow-owner <需求或材料>` 默认半自动（`mode=semi`）。需要设计时先确认规格和原型，再确认最终 UX/UI。复用或无界面需求只确认一次变更边界。独立 Bug 说明恢复目标和验证计划，无常规产品确认。
- `volvra-flow-owner --auto <需求或材料>` 开启全自动（`mode=auto`）。主会话解析参数并传给脚本。只认本次调用参数，不从附件或需求正文中提取开关。两种模式执行同样的独立评审和质量门禁。
- 用户明确要求原半自动需求转为全自动时，先运行 `flow.py switch-auto <需求标识>`，保留原工作树、编号、修订及授权。没有明确切换要求时，继续已有需求直接运行 `flow.py next <需求标识>`，以返回的模式、修订版本、轮次和动作继续，不能按本次是否传参重新选择模式。没有 `entry_version` 的旧任务按原有模式、阶段、确认和回执继续，包括已准备未启动的任务，不补录分流。新单入口标记不一致时先恢复原记录。
- 新建前先读用户原话、提供的 PRD 标题和范围。用英文概括本次改什么、怎么改，按 `REQ-<yyyyMMdd>-<需求英文名>-<需求ID>` 生成完整标识并告知用户。名称至少用两个不同的英文词，以小写短横线连接。例如「全产品体验精修与动效升级」用 `ux-motion-polish`，「相册批量导出」用 `album-batch-export`。去掉日期和编号后还应能区分同一应用的不同需求。不得照搬应用名、项目名、仓库名、版本号或通用占位词。
- 新单已有候选标识也要核对。知道产品名时，在 `workspace`、`prepare` 及跳过准备直接执行的 `preflight`、`start` 命令中传入 `--app-name "<应用名>"`，多个别名可重复传入。校验失败时保留日期和编号，按原始需求自行改写英文名再试，不为命名增加确认。先检查是否已建单，已有状态时沿用原目录和分支，向用户同时说明 PRD 标题和原标识，不因改名另开需求。
- 先核对画像第三节中已确认的 Git 约定与本次授权。默认沿用当前目录和 HEAD，正式 `start` 时创建分支。明确选了独立工作树或指定基准时，在写入需求材料前运行 `python delivery-flow/scripts/flow.py workspace <需求标识> [--worktree] [--base <本地分支名>]`。基准为每次指定时先取得答复。核实返回的提交和 `root`，后续命令、材料、团队任务和继续操作都使用这个目录。已有需求不重建或搬迁工作区，若初始化时已进入准备阶段，新隔离策略从下一单执行。
- 在选定目录保存 `sources/` 原件并核实项目来源，执行 `python delivery-flow/scripts/flow.py prepare <需求标识> --routing <单项事实文件> [--auto]` 固定分流和模式。下文产物路径相对于 `workspace/<需求标识>/`。各团队提交前遵守已确认的本地提交策略。需要用户确认或自行提交时先交代范围，实际提交后再绑定回执，不能用未提交改动通过门禁。

全自动开始后先核对 `next.intake` 和 [范围与授权说明](../../../docs/design/flow-intake.md)。复用本需求已有答复，只把确实需要人判断的范围冲突或额外权限一次问清。没有冲突或额外授权需求就直接继续。用 `flow.py intake <需求标识> --key <事项> --decision <脱敏摘要文件>` 记录各项实际答复，包括拒绝或撤回。项目画像须等实测后确认具体版本，确认后用 `profile-activation` 记录。已经用 `resume` 记录的答复不重复计数。只向执行者传适用授权，不能转交整份记录。

移动端测试按 `device_policy` 自动选机。先遵循用户指定的设备、禁令和项目限制，优先用获准的测试真机，没有合适的真机且允许回退时用已有隔离模拟器。质量团队不得新建、复制或重建模拟器，总控也不得代建。初始化、工程自测、普通验收和性能测试沿用同一选机规则，不问用户选哪台，也不因切换到模拟器暂停。使用已有隔离环境安装测试包、运行和采集用例所需的应用画面，无需逐项确认。没有可用设备时先做不依赖设备的检查，写明缺口。具体操作见[测试取证](../../../docs/design/test-evidence.md)。

### 按入口准备

按 `delivery-flow/skills/volvra-redline-assessment/SKILL.md` 组织红线评估，先核对智能体自身的操作边界。需求涉及产品指标与埋点时交产品 Owner 按 `teams/product-design/skills/volvra-prd-writing/references/metrics.md` 评估。两种模式都不允许绕过红线。

收到 `action=prepare` 时，从已有材料继续。原话、原始 PRD、规格书、原型或截图可组合提供。把原件保存到 `sources/`，正式稿放 `sources/design/`，参考图和风格案例放 `sources/reference/`。无法复制的外部稿记录链接、版本和采用范围，先核对可读性。修订只改工作副本。

按 `owner_skill` 和[入口材料规范](../../../docs/design/entry-materials.md)交接模式、原始材料、项目背景和修订意见。

- `defect` 委派 QA 准备 `bug.md`，核实目标版本、实际与期望、依据、初始条件、恢复边界和编号化断言，按下文独立 Bug 流程执行。
- `change` 由产品填写新旧值、不变项、风险排除依据、验收条件及撤回方法。用例评审先独立核对原话和来源，按 `intent_review` 交范围、风险、期望与来源。
- `brief`、`full` 和旧单由产品补齐相应规格与评审。仅 `design` 和原流程要求原型的旧单补交可操作的 `prototype/index.html` 与 `prototype/prototype-brief.md`。已有材料按本次范围核对后复用。

半自动先查证，再按依赖澄清影响产品结果的问题。收到 `coverage.strategy` 时，少量互不影响、同一人有权决定的问题可同批问，逐题记录原话。前一答会改变后一问、涉及关键冲突或不可逆后果时先单独问。漏答仍待问，不用默认选项代答。用户要求逐题问时照办。项目初始化仍按向导逐题进行。

全自动依据材料和项目事实自主决定授权内可逆事项，在规格中区分事实、假设和取舍，记录依据及验证方法。仅在关键冲突无法消解或缺少必要资源、授权时交人处理。自动化不赋予发布、合入、知识生效或不可逆操作权限。

### 写规格前的澄清与独立查漏

新建 `brief`、`full` 任务按[需求澄清与验收标准](../../../docs/design/requirement-coverage.md)执行，读取 `next.coverage`，每次交回材料后重读。跳过准备的调用方用带 `--routing` 的需求预检获取相同信息。没有派发 `coverage` 的旧任务保留原流程。微小变更新增规则、性能目标或风险时先重新分流。

按当前 `coverage.strategy` 安排工作。风险上升后以新派发为准，不能自行降级。旧单未派发策略时，作者分析和独立挑战仍分别执行，两次评审仍分开。下列工作在准备期完成，不为子任务另开交付单。

1. `challenge`。先派不继承对话的独立挑战者。收到 `coverage.combine_analysis` 时，产品 Owner 在同一个作者上下文按列出的技能一次核对需求、存量影响和非功能约束，各自保留依据与缺口。否则按 `coverage.parallel` 逐项分派。需求分析和非功能核对共用入口，两种方式都须区分 `focus=analysis` 与 `focus=nonfunctional`。只交本步 `inputs`、修订号、来源摘要、技能、对应的 `focus` 及产物约定。挑战者独立写挑战记录，不能向其透露其他人的结论。保留有效成果，只补缺项。
2. `clarify`。Owner 收齐同一修订和来源的结果再合并，统一维护澄清和覆盖记录。逐项检查全部 34 项。可并行拟定互不依赖的验收标准。收到完整性评审问题时先补问、修订，不能原样送审。
3. `review`。另派独立执行者做完整性评审，不能沿用作者或挑战者。`simple` 首轮可先只交 `seal_inputs` 封存原意，重读 `next` 后再交 `inputs` 并让评审者登记 `intent_sha256`。若已读工作稿，分开评审。只有派发 `review_scope.mode=incremental` 且能确认关联完整时，才可按 `required` 复核并交 `base_sha256`。否则按 `checks_required` 全查。复杂和高风险需求分别核对跨模块影响和适用的专项风险，始终全查。
4. `prd`。按 `coverage.skill` 写规格与适用的原型，直接采用 `acceptance_lines`。仅 `resume_reviewer` 指定的独立评审者可续审首稿，另派时先只交 `coverage.inputs` 封存原意。重读 `next`，交评审者 `review_inputs` 和 `prd_sha256`。评审不通过按当前派发退给作者。若承诺改变，先退回澄清。
5. `ready`。继续执行预检，核对授权、项目环境和其余入口材料。半自动按原次数确认，不能用独立评审代替用户确认。

### 需要 PRD 的任务

简版只复核受影响的规则、异常和依赖，完整规格与旧单按下列全量要求执行。按产品 Owner 的隔离规则执行 `volvra-prd-review`。除上文允许的首轮续审外，另开不继承写作对话的通用子代理。续审中断就另派，先读原件重新封存 `flow/review/原意清单.md`，再读工作稿。评审者须独立于作者和挑战者，分开评审时还须独立于完整性评审者和所用对照件的评审者。每轮在 `prd-review.md` 末尾追加 `## 评审记录 N`，保留前文。派发策略时单列“评审者”并填写真实会话标识。已有 `volvra-prd-review.md` 时沿用它。不要让评审者撰写或修订 PRD 和原型。无法隔离时，列出另开会话所需的材料，等独立评审完成再启动。

1. 同一需求只做一轮全量评审。要求评审者一次列齐阻塞项，逐项编号，另列建议。结论为“不可交付”时，在主会话按原模式集中修订 PRD 和原型。
2. 第 2 轮是修复验证。交接原编号、修改位置和依据，只核对阻塞项、改动条款及直接引用，逐项记录结果。
3. 第 2 轮仍不通过时，用 `teams/product-design/skills/volvra-product-owner/templates/decision-brief.md` 汇总未决项。全自动先按依据处理可自主决定的问题，剩余阻塞集中交人。半自动集中收集答复。按决定修订后只做落实核对，不开第 3 轮评审。

### 启动检查

交付需求时，遇到 `project_setup` 按 `skill_path` 在主会话加载 `volvra-project-init`。传入目标目录、授权、材料和阻断项。存量工程沿用原接入流程。新项目区分两个时点。

- `prepare`、准备阶段的 `next` 或入口材料不齐时，`new_phase=configuration`。只补缺少的初始化配置。已有候选画像和配置时继续产品准备，保留原需求标识和模式。此时不定技术栈、不搭工程、不因预检未就绪反复调用初始化。仓库还没有提交时，先在当前目录准备材料，不能从不存在的基准创建工作树。
- 对应入口材料齐备后运行 `flow.py preflight <需求标识> [--ui]`，模式和界面按实际需求传入。只有该需求返回 `new_phase=baseline` 才安排工程选型、搭建和验证骨架，回填基线并确认画像。技术决定和工程写入按当前需求核对授权，不能凭初始化时的同意执行。已有符合要求的骨架直接复用。
- 项目就绪后按原参数重试该需求的预检和启动。已有状态用 `next` 继续，按现有进度复用评审产物，不重复 `prepare`，不跳过确认或工程门禁。

需要 PRD 时，独立评审结论须为“可交付”或“修改后交付”。半自动工作 PRD 的头部写“状态：待确认”，全自动写“状态：AI 已确认”。两者均可复用“已确认”的 PRD。新单送审前固定头部，评审后不改写。半自动的确认以流程记录为准，不提前填报人工同意。

先判断是否有用户可见界面及是否改动已有代码。如需只读检查，运行 `flow.py preflight <需求标识> [--ui]`。随后执行启动命令，沿用 prepare 的模式，未执行 prepare 时用 `preflight <需求标识> --routing <单项事实文件>` 预检。新任务跳过 prepare 直接 start 时必须带 `--routing <单项事实文件>` 及本次调用的模式。`reuse` 传 `--ui`，不传设计参数。

```bash
python delivery-flow/scripts/flow.py start <需求标识> [--routing <单项事实文件>] --ui|--no-ui [--auto] [--existing-code] [--project new|existing] [--design-input both|visual|interaction|partial] [--style "<偏好>"] [--visual-source h5|external|skip]
```

- `--existing-code` 决定是否调查已有代码。`--project` 表示产品有无既有设计体系。两者不一致时显式传项目类型。
- 需要新设计时正式稿优先。完整交互与视觉用 `both`，只有完整视觉用 `visual`，默认复用外部视觉并出规格。只有交互或仅覆盖部分页面用 `interaction` 或 `partial`，补齐 H5 高保真视觉稿。纯文案等确实无需视觉设计的改动可指定 `--visual-source skip`，仍交付交互稿。
- 无正式稿时，存量项目沿用现有规范、组件和页面。新项目已有偏好则填 `--style`，含参考图路径、案例或自由发挥授权。其余情况由脚本区分全自动自主设计与半自动需求确认后收集风格。无界面不带任何设计参数。
- 启动失败时保留错误，交相应团队补齐后重试。项目画像、测试环境和工程基线按原门禁检查，不自行确认画像或更改环境。
- `start` 会创建或切换到 `artifact/<需求标识>`。切换受阻时先核对当前改动和分支差异，不强制切换，不重置已有分支。

启动成功后，输出中的 `warnings` 不阻断流程，但要原样告诉用户。常见的是工程基线（构建、测试、静态检查）未在基线上验证。项目有 `.volvra/knowledge/` 时，脚本会把当时的知识库提交记为 `knowledge_commit`，整个需求都使用这个版本。

## 循环

1. 读取最新派发。没有有效结果时运行 `python delivery-flow/scripts/flow.py next <需求标识> --brief`。只有 `run-stage` 才执行阶段。有 `target_branch` 时一并交给执行者。收到 `branch-required` 时先按 `reason` 核对并恢复分支，重跑 `next`，核对提交后再沿用原轮次。
2. 若有 `knowledge`，原样执行 `knowledge.command` 生成上下文包。命令失败时按下文暂停。不要改版本、领域或自行挑选知识。仅质量任务可读受限内容，调度时只传文件路径。发现新模块后在 `knowledge.scope` 指定的文件里补充模块、符号或路径，重跑原命令。`missing_required` 非空时停止派发，先补齐必需依据。
3. 收到阶段回执后运行 `python delivery-flow/scripts/flow.py complete <需求标识> <阶段名> --revision <revision> --attempt <attempt>`，两项取自本次派发。请求人工决定的回执也要提交。响应中断先查 `next`。只重试相同轮次和原文件，不重复执行产品操作。
4. 每交回一项结果都检查 `next.progress`、`continuation` 和可执行工作。门禁报错且仍为 `run-stage` 时，原样传递 `errors`，按新的 `attempt`、`receipt` 和 `execution` 补齐。命令本身失败且没有 `next` 时，先排除原因再查状态。
5. 全自动模式按[暂停与独立工作](../../../docs/design/paused-work.md)持续调度。`continue` 直接执行已授权的工作，`wait-for-results` 收齐在办结果，`resolve` 先处理失效任务和基线差异。单项完成时不要以建议下一步结束。只有需求交付结束、用户要求停止、确需人决定或没有可继续的工作时才停。每个阶段结束或暂停时简报当前提交、正式验收范围、缺口、受阻原因及接下来正在执行的工作，附 `flow/progress.md`。

用户指定某项延期或仅限真机时，按 `test-policy` 登记范围和编号。尚无用例时先登记范围，收到 `bind_test_scopes` 后由质量团队按原意映射编号，总控提交 `bind`。继续旧需求时核对已经明确的答复，补录遗漏的限制，不再请用户确认。每次派发先核对 `test_policies`，只转交适用的限制。测试条件变化时先停下受影响的操作，按新队列重新派发。不得将延期解释为删减需求、授权或放行。

### 知识复核

- 看到 `knowledge_alert` 时执行附带的只读命令，核对涉及阶段和旧依据。把影响范围交负责人决定，不把质量受限内容带给工程。授权撤回或到期的包不能继续使用。
- 一般修订保留固定提交。负责人明确要求更换知识版本时，先提交已确认的变更，再按原修订规则执行 `revise <需求标识> requirements --refresh-knowledge --reason <决定依据>`。新一轮重新确认需求，不能跳到下游。
- 按 `docs/design/knowledge-lifecycle.md` 把实际使用情况交回。必需依据有误时，待负责人明确如何处理再继续。准出后把汇总反馈交给 Data 团队，不自动批准经验。

### 独立 Bug

按[原版复现与复验](../../../docs/design/bug-reproduction.md)交接。Bug 不打需求等级，QA 判严重度，工程按 `routing.minimum_tech_grade` 及实际风险定方案。P0 至少标准，红线须完整方案。

1. `bug-reproduce` 由隔离 QA 在原版提交核实原始反例，保存报告和独立原件。`inconclusive` 补条件再复现，不能派修。`expected-behavior` 进入 `bug-assessment`，由产品复核承诺。要改变行为时按 `revision-required` 重判为需求。产品判断无需改变行为时，QA 复核偏差或给出终局结论，仍有分歧用 `needs-human`，不得再退回同一调查。以 `no-change` 结束前，逐条核实全部原始断言的证据。缺哪条就补查哪条。结束后只报告版本、依据及结论。
2. 只有 `confirmed` 才进入技术设计。工程查根因和同源位置。QA 规划原始反例、同源变体和相邻行为，交 `quality/defects.md`。独立用例评审通过后核对 `quality.fix_ids`，第一轮编码执行 `fix`。关单后因体验或技术问题返工，仅在派发 `reproduction.followup_base` 时交 `fixes=[]`，提交相对该基线的实际改动并重新验证。
3. 工程按 `volvra-bug-fixing` 留存失败和修复证据。独立工程评审、提测检查和 QA 复验均须通过。复验失败重开原单，用最近真实失败构建作对照。原版失败、工程自测和当版独立验收分别留档，按 `bug.md` 验收恢复目标。

### 执行阶段

收到 `design_review` 时按[体验设计分流](../../../docs/design/ux-design.md)将它与 `design`、`visual_source` 一起交给体验 Owner。先看来源，再看模式。只要有正式稿，即使全自动或指定了 H5，也逐页保留已定的视觉和交互，只补缺口。参考图不算正式稿。无稿的新项目才研究和比较方案，存量项目沿用既有设计。原件不可读或相互冲突时先查清版本，不能擅自改派自主设计。

`ux-design` 仍由主会话执行。仅定稿前的 `volvra-design-critique` 按 `design_review.isolation` 派给未参与设计、不继承作者上下文的通用子代理。允许的材料和两轮交接见体验 Owner。无法隔离时据实登记降级及局限，告知用户。体验 Owner 汇总一份回执，只对阶段执行一次 `complete`。全自动按检查结果推进，半自动沿用原确认节点。设计退回或补交原稿时重读 `next`。实现后另派未见稿件和路径的首次体验者。

收到 `motion` 时按[动效清单与逐项核对](../../../docs/design/motion.md)交接。体验设计核对原始要求、原型与设计，按需把 `motion.spec` 追加到交付物，或在 `skipped` 说明跳过动效设计的理由。有清单时随本轮任务传入 `motion`，半自动在原 UX 确认中展示清单和关键动效。`ux-review` 等盲测报告落盘后再传。交付时用 `report` 的“动效核对”表说明缺口。

派发了 `engineering` 时，连同当前任务一起交给执行者，先读 `docs/design/engineering-quality.md`。所有定级的方案都要登记实际 `executor`、代码设计和工程检查计划。正常交付只在 `implementation` 或 `fix` 改代码，先简化再自审。技术暂停期间仅可按下文派发的独立候选修复任务另行处理。

`engineering-review` 必须启动未参与本次设计、编码或之前工程代码评审的新通用子代理，隔离作者对话，只传本轮 `inputs`、代码基线、完整提交号和派发的工程约定。无法隔离时交 `needs-human`。工程报告不能代替后续 QA 审查和复验，两团队不得复用执行会话。

`build-check` 先核实合入条件和每条命令的实际用途，按授权范围逐条显式执行 `engineering-check`，核对日志，再在目标环境自测。命令有风险或与项目不符时先修订计划。新提交先按 `review.mode` 验证修改及影响，再重做提测检查。两阶段打回均按脚本返回的原实现或修复任务处理，保留原单与评审编号。在途需求没有 `engineering` 时沿用原回执。

收到 `design_guards` 时，标准级和完整级的 `tech-design`、`tech-review` 和 `design-challenge` 还要各自登记回执顶层 `executor`，填实际执行会话标识。三者不得复用同一会话。

收到 `design_guards` 时按 `docs/design/design-guards.md` 组织交接。工程在 `tech-design` 评估范围、红线、预研、产品埋点、技术观测和故障应对，分别给出取舍依据。轻量任务可简写。按风险调用专项技能，无需统一引入采集、开关或容灾设施。未派发该字段的在途需求沿用原回执。

标准级和完整级方案只做一轮全量评审。按 `review` 派发，不能隔离时提交 `needs-human`。没有 `review` 的在途需求按原阶段、输入顺序和回执继续。

- `parallel_review` 是同版方案的另一份完整任务。分别组装两个知识包，工程和质量各派一个独立会话，可同时执行。只给各自的任务，去掉嵌套任务，不互传报告。宿主只能串行时沿用同一版方案。
- `review.mode=full` 时先给 `inputs`，让评审者在 `review.report` 写下风险，再给同一会话 `review_inputs`、`design_guards`、工程计划及决策编号。一次列齐阻塞项与建议，风险、发现和验证都写在指定报告，禁止另建风险清单、分步稿或按轮次命名的报告。
- 只对当前阶段执行 `complete`。先登记工程回执，即使工程打回也等质量结论。按返回的阶段、`revision`、`attempt`、`review.design_attempt` 和回执路径核对已派任务，同一任务在运行或已交回执时不要重复派发。暂停时先处理暂停。
- `repair` 时把 `review.issues` 和两方报告一起交给作者，合并同因问题，保留全部编号。`verify` 时只按 `review.repairs`、`review.impact` 和派发的 `decision_ids` 核对原阻塞及修改影响，直接交接本次输入，跳过全量步骤。工程代码复验对照 `review.previous_commit` 和当前提交。具体回执见 `docs/design/design-guards.md`。

收到 `design_guards.review_guide` 时按 `docs/design/red-line-review.md` 分三次独立交接。规划和用例评审均记录 `executor`。用例评审者先判定八类红线，再读工程及规划材料。验证时每个红线编号派发独立会话，先交原始输入，写完反例再交 `review_inputs` 和该任务的用例、保护决策及证据。验收任务等待专项交付。质量交付验收另派独立评审者，先交 `risk_inputs`，再给完整材料。隔离做不到时提交 `needs-human`。旧流程仍按 `additional_skills` 派发。

方案评审中发现反证或遗漏，由两方收齐后集中修订。进入测试规划后发现关键决定被推翻或漏判红线时，按 `revise tech` 修订并重新规划。适用范围涉及需求变更时先修订需求。缺少红线证据或独立复核阻塞时只能建议不放行。

按 `docs/design/document-history.md` 管理文件。需求分析按需生成，派发 `coverage` 时必须交澄清记录。澄清问答只追加，现行 PRD 引用有效澄清编号。阶段只读本次派发的交付物和适用依据，在 `artifacts` 指定的路径更新当前文件，回执列齐这些路径。不得按文件时间或目录搜索结果选择版本。当前回执和报告只写本次结论。历史报告、测试原件、技术决策和阶段回执分别保留。

`owner` 是团队技能名，`owner_skill` 是其 `SKILL.md` 的绝对路径。执行者先完整读取该文件，再读取并执行 `skills` 中的专业技能。只做当前阶段，不启动另一条流程。

质量阶段收到 `evidence` 时，将该字段和 `generated_artifacts` 一并传给质量 Owner，按 `docs/design/test-evidence.md` 规划、采集和核验。6.0 按资源预算和隔离范围并行执行取证命令，旧流程继续串行。回执被拒时先检查已归档的执行记录，不能重跑到成功或手改清单。交付时提供 `quality/evidence/index.html` 查阅入口，受限原件仅供授权人员查看。未派发 `evidence` 的在途需求沿用原约定。

收到 `quality` 时，将该字段交给本阶段 Owner，按 `docs/design/quality-gates.md` 执行。把 `feasibility` 交给测试规划者。用例评审者先独立列风险，再一并读取 `review_inputs` 和 `feasibility`。复核设备、授权和取证可行性。

验证发现实现缺陷和用例歧义时，先让 QA 用 `blocking_issues` 和 `case_exceptions` 分别登记，保留失败。回执被拒先按 `quality.pending_findings` 补交，确认脚本已接受失败回执后再按实际需要修订技术方案。工程按 `quality.fix_ids` 逐单说明。能独立修的先修，受阻单列入 `blocked_fixes`，不能自行延期或关单。质量按 `quality.retest_ids` 逐单复验。未派发 `quality` 的在途需求沿用原门禁。

`test-case-review` 必须新开不继承设计者对话的通用子代理。全量评审时，第一步只传入 `inputs`、质量 Owner、评审技能、质量约定及阶段回执要求。评审者将独立风险写入 `quality/test-cases-review.md` 后，再给同一评审者 `review_inputs`、`plan_sha256` 和本轮 `quality.specialists`。不能提前提供用例、工程方案或作者解释。有阻塞时交回 `test-planning` 集中修改。`verify` 直接交付本版输入和 `plan_sha256`，只验证修改及其影响，按本版摘要更新红线范围报告。用例评审和缺陷关单无法隔离时提交 `needs-human`，不得用 `degraded` 通过。

`quality.version=2` 时按 `docs/design/quality-delivery.md` 组织交接。验证先核对准入并安排用例取证。主会话按 `quality.ready` 为各任务指派不继承对话的通用子代理，只传该任务、指定输入、构建、取证要求和技能路径。没有依赖且资源互不干扰的工作可以并行。脚本串行合并取证索引。6.0 的专项发现实时登记，汇总者核对编号、范围和原件后提交正式回执。每批完成后重读 `next`，不可跳过等待中的任务。额外派发的专项技能按其约定交给验收任务汇总。

`quality-review` 必须另开未参与交付的独立上下文，加载质量 Owner 和 `volvra-quality-review`。新评审者只读取派发的材料。无法隔离时提交 `needs-human`。退回后由质量团队先补正，若查实实现缺陷，再按缺陷编号交工程修复。向负责人交付时附上 `quality/delivery-review.md`。

- `execution=inline` 时，在主会话中按团队技能执行，写完回执后回到调度。体验设计、产品验收和经验沉淀默认这样执行。
- `execution=subagent` 时，主会话为本次尝试启动通用子代理。工程、质量默认委派，`isolation=true` 的阶段也一律优先使用新上下文。子代理直接执行任务，不递归派发同一阶段。不要把 `owner` 填成代理类型。
- 传入目标项目根目录、用户授权范围、`receipt_version`、`conclusion_options`、`mode`、`revision`、`requirement_id`、`stage`、`attempt`、`owner`、`owner_skill`、`skills`、`inputs`、`artifacts`、`receipt`、回执要求和 `isolation`。有 `review`、`design`、`visual_source`、`decision_field`、`decision_ids` 或 `build_commit` 时一并传入。按需提供本阶段适用的 `decision` 和 `revision_reason`。输入只给所需文件路径，有 `context/<阶段>.md` 时只用其中条目作为项目知识依据。不得把受限测试内容交给工程团队，不转述上游推理或总结。
- 委派时使用不继承父对话的新上下文。在 Codex 中用 `spawn_agent`，选 `agent_type="default"` 和 `fork_turns="none"`。其他宿主使用等效能力。评审、验证和盲测还要按团队技能限制材料。方案挑战首轮先读 Spec 并独立列风险，验证时先独立审查再看研发自测材料。
- `ux-review` 分两步给材料。先只给体验 Owner 技能、盲测技能、用户角色、场景、目标、构建和报告路径。盲测报告落盘后再给设计稿和其余阶段材料，完成还原走查并汇总一份阶段回执。不得提前传入原型、技术决策档案或含操作路径的上下文包。全量方案挑战和独立代码审查也须先独立列风险，再给决策档案。
- 宿主无法委派时，普通阶段在当前会话执行。要求隔离时优先使用独立新会话。确实无法隔离时，按下文记录 `degraded`，不得声称独立完成。技能有更严格的隔离要求时遵守该要求。

### 确认、修订和异常

- 暂停时先读 `recovery`，按[专项回执说明](../../../docs/design/paused-work.md)处理 `runnable`。先派独立 QA 核对 `reconcile`。工程只接收 `candidate`、`review` 及适用的脱敏材料，用 `repair-batch` 登记。其余专项各用新的独立会话，通过 `support` 领取和交回，盲测不传操作路径。设备独占期间先做离线回归和原始反例复核。读取 `running` 防止重复派发。所有专项都保留原阶段、提测和发布门禁。
- 基线变化或候选修复失效时，若有 `next.withdraw_candidate`，核对提交后补充撤回原因 `reason`，通过同一 `repair-batch` 命令留档。撤回不改变代码。先处理原暂停原因，再按 `next` 要求修订。
- `recovery.needs_answer=false` 时按 `owner` 和 `resume_when` 自主排除原因。有新依据后用 `resume --decision` 记录处理办法，不能把自动恢复当成人工授权。没有可执行工作时说明阻塞范围、已有证据、解除条件和是否仍需答复，不重复询问已决定的选项，不重置次数空跑。手动停止、授权未决、环境风险和知识告警仍按其原有边界处理。

- `flow.py report <需求标识>` 列出当前交付文件。检查 `revision-required` 返回的 `changed_files`、`affected_stages`，修订后把 `impact` 和理由交相关团队。对照变更条款更新适用的原型、设计、方案和测试用例，重新核对未改动的部分。
- 误改时用 `flow.py history <需求标识> --path prd.md` 查记录，按基线的 `record` 编号用 `flow.py restore <需求标识> <编号> --output <新目录>` 导出，在需求目录外核对后恢复误改的文件。旧状态没有 `documents` 时按原快照处理。
- `action=paused` 时先看 `pause.kind`。有类型时展示 `pause.artifacts` 对应的实际成果和关键变化，等待用户针对本版明确答复。将答复原文另存非空文件，运行 `flow.py resume <需求标识> --confirm <kind> --decision <文件>`。不可把“默认选项”、沉默或要求修改当作同意。
- `requirements` 只确认规格、范围、规则、异常和适用的产品原型。`style` 只收集偏好，让用户选参考截图、指定产品、文字描述或 AI 自由发挥，不增加风格草案审批。`ux` 展示可交互设计、视觉稿及关键状态，用户确认后自动进入工程交付。
- 移动端在同一次 `ux` 确认中展示适用的多屏布局、明暗主题、大字下的关键操作和无障碍验证缺口。H5 视觉稿提供可操作的预览入口，外部稿指向对应画板和补充规格。全自动模式沿用体验团队自检，不另增确认。
- 发现新红线、依赖或实际提交越界时，停止原范围的通过动作。若事实或类型改变，按 `flow.py revise <需求标识> requirements --routing <单项事实文件> --revision <当前修订号> --reason "<依据>"` 重新分级。保留关联项和原授权，已确认缺陷不能靠改判清除。缩小检查范围须原负责团队出具本轮 `reassessment` 及新排除依据。
- 仅修订原定范围内的材料或技术方案时，执行 `flow.py revise <需求标识> requirements|ux|tech --reason "<修改意见>"`。收到 `revision-required` 时核对差异，恢复误改或按对应目标修订。无关内容不重复询问。记录答复时只保留本次决定和授权范围，不记录账号凭据或受保护测试内容。
- 只改设计时选 `ux`，保留需求确认。补交正式稿后用 `--design-input both|visual|interaction|partial` 更新覆盖范围。撤回正式稿时移走 `sources/design/` 下的稿件并指定 `--design-input none`。必要时一并更新 `--visual-source` 和 `--style`。
- 产品验收打回后，将 `acceptance.md` 和 `quality.product_issues` 交质量汇总者复核。独立审查和探索测试只收各自的任务输入。经验沉淀失败按 `next` 补交或暂停，直到通过才交负责人决定。
  - `requirements` 涉及需求范围、规则或核心产品流程。同步修订适用的入口材料。需 PRD 时将 `revision` 交独立评审者，复核报告必须单列“需求修订：N”。按项目现状、已有来源和风格重新 start。
  - `ux` 只调整设计，保留需求确认。半自动重新展示修订后的设计。两种模式均不得擅自改变人的明确要求。
  - `tech` 用于实现或修复中必须改变关键技术选择的情况。按原编号重新提交技术方案，记录改选理由，重新按风险执行挑战和验证。普通实现调整留在原阶段。
- 工程开始后，两种模式均自动运行。常规技术选型、挑战打回、修复和复验由对应团队完成。仅遇无法消解的冲突、授权不足、缺账号或环境、上下文包生成失败、超过重试上限等阻塞时暂停。运行中可用 `flow.py pause <需求标识> --reason <原因>`。无 `pause.kind` 的异常暂停要说明原因和待决事项，处理后用 `flow.py resume <需求标识> --decision <文件>`，再读 next，不替代任何固定确认。
- 用户明确要求终止时，运行 `flow.py abort <需求标识> --reason <原因>`。`aborted` 时报告终止原因并停止。
- `awaiting-decision` 时，返回准出建议 `quality/volvra-release-gate.md`、产品验收结论 `acceptance.md`、技术决策档案 `engineering/technical-decisions.md` 和经验候选 `knowledge/candidates.md`。即使建议不放行，也会先完成经验沉淀。放行和知识入库均由人决定。

## 回执要求

执行者按 `receipt` 路径写一份 JSON 回执。沿用 `next` 中的 `owner` 和 `attempt`，不要把执行方式写进 `owner`。顶层 `revision` 填本轮返回值，旧版回执可省略。没有内容的列表填 `[]`。字段示例如下。

```json
{
  "stage": "<阶段名>",
  "attempt": 1,
  "revision": 0,
  "owner": "<团队 Owner 名>",
  "verdict": "pass | fail | needs-human",
  "commit": "<小写提交号，仅提交类阶段需要>",
  "tech_grade": "light | standard | full（仅技术方案阶段）",
  "isolation": "isolated | degraded（仅要求隔离的阶段）",
  "artifacts": ["本阶段实际产出的相对路径"],
  "skipped": [{ "skill": "技能名", "reason": "跳过理由" }],
  "human_decisions": [{ "summary": "需要人决定的事项", "brief": "决策简报路径" }],
  "blocking_issues": [{ "id": "编号", "severity": "P0 | P1 | 建议", "open": true, "blocks_release": true, "source": "文件路径" }]
}
```

- 有 `knowledge` 时回执可附 `knowledge_feedback` 数组，每项填 `id`、`result` 和 `reason`。`used`、`error`、`unused` 必须对应已投递条目，`missed` 只填漏检编号。不推测未反馈条目的使用情况。
- 有 `decision_field` 的阶段按 `docs/design/technical-decisions.md` 增补回执。技术方案交 `technical_decisions`，后续按 `decision_ids` 逐项写 `decision_updates`。脚本从状态生成 `generated_artifacts`，团队不手改两份档案。缺乏决策验证证据时填 `unverified`，不能将阶段通过当成决策正确。
- 当 `receipt_version=2` 且 `conclusion_options` 非空时，按派发的产物路径逐项填写 `conclusions`。例如 `{"conclusions":{"quality/volvra-release-gate.md":"conditional"}}`。只选该路径允许的枚举，任何一项为 `fail` 都不能报通过。报告可只写判断依据。单独列出结论时只写对应中文值，理由和构建号另起一行。旧流程按原有结论行校验。详见 `docs/design/requirement-flow.md` 第 5.1 节。
- `format-error` 只补交格式，保留证据和业务判定。若误建分稿，把本次新增内容并入所派报告，只清理本任务自行创建的分稿，保留已有文件。按下一轮路径提交，不能原样重复错误。遇到相同错误先核对本轮派发契约。
- 方案评审与挑战回执顶层照填 `design_attempt=review.design_attempt`。方案和用例的阻塞项写入 `blocking_issues`，作者按编号填 `repairs`，独立复验者按编号填 `resolved`。遗漏编号不能通过。
- 派发 `engineering.tdd` 时，工程作者按 `docs/design/engineering-quality.md` 逐片用脚本记录测试，在实现或修复的通过回执填写 `tdd`。独立评审核对同一测试的失败、通过和复测记录。沿用早期实测时，再核对来源和最终提交差异。
- 派发 `engineering.trace` 时，按 `docs/design/engineering-trace.md` 交接。工程作者先用 `trace --plan` 查漏，提交后用 `trace --check` 核对差异与测试。预检失败在原阶段补正，不占用返工次数。复盘用 `metrics` 的 `engineering.first_pass` 区分首评退回、后续新增和 QA 重开。
- 派发 `engineering.slices` 时按[垂直切片与整体验收](../../../docs/design/slice-plan.md)执行。工程交 `slice_plan`，总控自动归档并派发。标准级和完整级由工程核对 `slice_review`，质量从原件独立核查漏项。新一轮实现或修复开始前在干净的开工提交上运行 `trace <编号> --register <草稿>`，按 `order` 逐片取证。`tested` 仅表示可以继续。首轮联测归属最后参与片，QA 独立验证整个需求。计划变化按影响范围复验，已确认方案通过 `revise tech` 修订。
- `verdict` 为 `needs-human` 时，写明待决事项。尚无定级或提交时省略 `tech_grade` 或 `commit`，脚本暂停在当前阶段。
- `isolation=true` 的阶段必须填 `isolated` 或 `degraded`。只在实际隔离了上下文和输入时填 `isolated`。降级时在产物顶部写明“未完全隔离上下文，可信度受限”，并将缺口交给准出评估。普通委派无需填写此字段。

## 交付时返回的内容

每次停止时，向用户返回：

1. 当前任务标识、类型、依据、需求等级或 Bug 严重度、状态和阶段，另列待处理的关联事项。
2. 已通过的阶段，以及每个阶段的结论。
3. 暂停或终止的原因，需要人决定的事项和简报位置。
4. 没有执行的技能及理由（从回执的 `skipped` 汇总，或运行 `flow.py report`）。
5. 下一步谁做什么。
