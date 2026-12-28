# 更新日志

版本号遵循语义化版本 `MAJOR.MINOR.PATCH`，以根目录 `VERSION` 为准。升版用 `python scripts/plugin_version.py bump <major|minor|patch>`，它会把 `[Unreleased]` 下的条目移到新版本标题下。

## [Unreleased]

## [3.5.0] - 2026-12-28

### 新增

- 移动端测试自动优先选用可用真机，否则使用模拟器。初始化和全自动需求跳过常规设备确认。Android 试采、UI 操作和命令回读绑定同一设备，模拟器结果标明为降级证据。

## [3.4.0] - 2026-12-28

### 新增

- 全自动需求支持集中核对范围与授权，按事项记录人的决定和可逆的产品假设。暂停时列明责任方、待答项、可继续的任务和恢复条件。
- 测试规划可预检取证工作量与混合断言，经授权可试采 Android 截图和录屏。独立 QA 可分别登记缺陷和待核实用例，保留原始失败并追踪重验。
- 工程支持分批修复。技术方案返工超限时，可对不依赖受阻方案的缺陷登记候选提交、独立评审或撤回。正式提测与关单仍走原有门禁。

### 修复

- 修正汇总数字、用例说明被误判为相反结论的问题。回执后续校验失败时保留已核对的阻塞单摘要，混合用例的红线风险单独跟踪。
- 一次通过率按修订和阶段的首次结果统计。分开报告人工决定、自动恢复、待确认发现与正式缺陷。

## [3.3.0] - 2026-12-27

### 新增

- Android UI 测试支持 `flow.py evidence --ui-plan`。可选的 Artemis 缺少模型凭据时，在操作前自动选择 UI Automator 或具备等价回读的 ADB。保留工具选择、断言和取证结果，无法自动验证时交人工复核。

## [3.2.1] - 2026-12-27

### 修复

- 项目初始化向导在推荐、自定义和快速模式下每次只问一题，收到答复后再继续。用户主动提供的多项信息会一并保存，恢复进度时跳过已答项。
- 新项目初始化只登记平台、知识库、测试环境和协作约定。分支策略采用默认值，提交单独授权。技术栈、架构、测试框架和骨架验证推迟到首个需求的入口材料通过检查后。已有工程仍按实际基线接入。

## [3.2.0] - 2026-12-27

### 新增

- 项目初始化在知识库配置时引导 code-review-graph，在 Android 测试环境配置时引导 Artemis。支持检测已有安装、按授权安装到独立目录、复用、仅看指南、跳过或稍后配置。已接入的项目可单独配置工具。

### 修复

- 修复 `volvra-project-init` 在知识库配置前要求填写首版功能的问题。新项目确认类型和目标平台后直接配置知识库，按平台验证空工程。已有工程继续核对现状和接入范围。产品需求留给需求流程。

## [3.1.0] - 2026-12-27

### 调整

- 新需求的工程评审和质量挑战可并行检查同一版技术方案。两方意见收齐后集中返工，修复后只核对阻塞项及变更影响。风险清单并入两份正式报告。PRD、用例和工程代码评审也按原问题验证修复。已启动的需求沿用原回执。

### 新增

- 新增 `volvra-project-init`，统一处理空项目初始化和已有工程接入。新项目确认约束后搭建最小可运行工程，再实测基线、确认画像。需求总控遇到项目阻断项时调用同一入口，预检通过后继续原需求。
- 初始化向导支持推荐、自定义和快速模式。先选项目和平台，再按领域选择知识来源、存储方式和文档框架，按平台核对测试环境。可只建库或保存进度。新需求可通过 `flow.py workspace` 指定本地基准分支和独立工作树。
- 存量项目可单独补齐产品、业务、UX 和 UI 知识。新增产品现状还原、交互还原、设计系统提取和应用探索四项技能。调查报告关联源码、截图和录屏，列出待确认与未覆盖项。获准留存的观察可用于起草候选条目。

## [3.0.1] - 2026-12-27

### 修复

- 修复技术方案门禁将 PRD 同行的项目红线引用误判为全局编号的问题。已确认的同类 PRD 无需改写。`preflight` 和 `start` 会在确认前指出“适用红线”中的空值、重复编号和无法识别的内容。

## [3.0.0] - 2026-12-27

### 升级说明

- `stages.json` 的结论规则用 `codes` 取代 `pass`、`fail` 词表。自定义执行器处理新需求时需读取 `next` 返回的 `receipt_version=2` 和 `conclusion_options`，按报告路径填写 `conclusions`。已启动的旧需求沿用原回执协议。详见[回执说明](docs/design/requirement-flow.md)。

### 变更

- 取证报告校验区分正文里的系统版本与条款编号，避免把 Windows 和 Python 版本当成验收结论。
- 格式补交、门禁失败和业务打回分开统计。修正旧协议按结论行前缀误判否定句的问题。
- 新需求的实现和修复按行为切片记录 TDD 命令、退出码和原始日志。独立评审和后续门禁复核记录。纯重构和三类受限例外另有验证要求。
- 拆分 Git 操作、回执协议和流程报告。合并分支检查，复用测试基线的文件快照，各测试仍使用独立仓库。
- 删除仓库内指向 `.agents/skills` 的 `.workbuddy/skills` 符号链接。

### 文档

- 对齐需求日期、知识库接入与交付状态，更新需求分析和价值评估技能的引用。
- [使用指南](docs/html/volvra-user-guide.html#setup)补充新项目初始化、存量项目接入、知识库维护、测试环境验证和启动预检的对话示例与命令。
- 新增[架构设计说明书](docs/html/volvra-architecture.html)，按篇章说明总体结构、模块职责、关键决策和对应解法。

## [2.2.1] - 2026-12-26

### 修复

- 需求条款紧邻中文时仍能识别编号。只有明确标为“已删除”的条款才退出覆盖统计，业务文案中的“已删除”不再导致漏测。
- 体验走查隔离降级时，准出报告须披露缺口，不能建议无条件放行。独立重测后按新一轮结果判断。
- 启动需求时安全切换到需求分支。分支不符时提示恢复，保留当前回执和重试次数。
- 知识库检查、流程预检、启动和上下文打包统一核对生效画像的版本、确认人、日期和基线提交。
- 产品验收发现阻塞项后交质量团队复核，确认缺陷后再修复、复验和重新验收。意见不一致时交负责人裁定。
- 补交、替换或撤回正式稿时，可在 `revise <需求标识> ux` 中更新设计来源。仅改设计时保留原需求确认。
- 产品验收可核对需求基线中的原件、原意清单、澄清记录和已有的人工决定。
- 经验沉淀失败后可补交，连续失败会暂停。通过后才进入等待负责人决定的状态。
- 工程、产品和质量 Owner 的说明补齐四个阶段名，离线路由检查可直接核对阶段与技能的对应关系。

## [2.2.0] - 2026-12-26

### 新增

- 新增手动调用的 [volvra-rsi](delivery-flow/skills/volvra-rsi/SKILL.md)。[递归改进工具](eval/RSI.md)可离线补齐阶段引用，也可根据质量盲测和端到端复测逐轮筛选技能与流程总控补丁。支持检查新增回归、追溯和撤回最佳版本。实验不会自动改动源码或安装。

- 新增 [volvra-eval 技能](teams/quality/skills/volvra-eval/SKILL.md)和[端到端对照评测工具](eval/README.md)，支持在 Codex、Cursor 内分别对照原生执行和 Volvra 全自动流程。技能仅手动调用，单次运行由人在隔离终端确认。控制脚本和题库不随插件安装。

## [2.1.0] - 2026-12-26

### 新增

- [项目知识分层和维护](docs/design/knowledge-lifecycle.md)支持按版本接入来源、生成引用候选、导入经验和复核作废。阶段投递结合需求、模块、符号、中文全文和可选代码图谱排序，记录命中原因与采纳反馈。在途需求可检查依据变更，撤权后停用相关包。更换知识版本需显式发起需求修订。

## [2.0.0] - 2026-12-26

### 升级说明

- 直接调用 `flow.py` 的接入方需更新新需求的回执和交付物。技术方案回执增加 `executor`、`design_guards` 和 `engineering_plan`。实现和修复后依次执行独立工程评审与构建检查，提测说明改由 `build-check` 阶段提交。请按 [`next` 返回的阶段和交付要求](docs/design/requirement-flow.md)派发，按[质量团队交接约定](docs/design/quality-delivery.md)提交专项回执。升级前已准备或启动的需求沿用原流程。

### 新增

- 新需求在开发前逐项判断八类红线，适用项独立派发并绑定构建、保护决策和取证记录。准出前由另一位评审者逐项复核，任一阻塞都不能有条件放行。`metrics` 和 `report` 增加五项红线指标。详见[红线独立审查](docs/design/red-line-review.md)。

- 新需求在方案阶段确定代码设计和工程基线，实现及修复经过简化、自审、独立代码评审和构建检查后才能提测。新增 `engineering-check` 执行并归档检查，`metrics` 和 `report` 可追踪复杂度、返工与技术债。旧需求沿用原流程。详见[工程质量门禁](docs/design/engineering-quality.md)。

- 新需求按专业任务依赖组织验证，产品验收后独立复核质量交付，任一维度阻塞就退回补正。新增[技能盲测与版本对比](teams/quality/eval/README.md)和七项上线反馈指标。准出报告兼容旧模板的“建议”字段。详见[质量团队交接与验收](docs/design/quality-delivery.md)。

- 新需求按新建、存量或混合范围核对方案依据、红线和预研结论，分别评估产品埋点、技术观测与故障应对的成本。标准级和完整级增加独立工程评审。已被推翻的决定阻塞推进，P0 用例或必验决定缺少当前构建证据时不能有条件放行。详见[技术方案与红线门禁](docs/design/design-guards.md)。

- 新需求开发前独立评审测试用例，缺少测试数据、步骤、断言或错误实现对照时退回补齐。验证失败按缺陷编号交给工程，修复提交逐单关联回归测试，质量团队复验后关单或重开。`report` 和 `metrics` 可查覆盖与缺陷进度。详见[用例评审与缺陷追踪](docs/design/quality-gates.md)。

- 新需求按固定路径维护当前文档。澄清问答和 PRD 评审逐轮追加，修订时列出变更文件和受影响阶段。`flow.py report` 列出当前交付物，`history` 查询历史，`restore` 校验并导出旧稿。已提交且内容一致的文件复用 Git，其余按内容去重保存。在途需求沿用原快照。详见[交付文档与历史](docs/design/document-history.md)。

- 新需求在开发前固定用例与取证要求。质量团队可用 `flow.py evidence` 运行测试或导入记录，按构建和执行次数保存日志、截图、录屏和数据回读，生成离线查阅页。验证和准出门禁复查原件、判定表和专项报告。旧需求沿用原门禁。接入方式见[测试取证](docs/design/test-evidence.md)。

- 移动端 H5 预览新增阔直板、阔折叠内外屏和大阔折叠内外屏五个预设。可在同一视口展开和折回，按形态检查首屏布局、单手操作和跨屏任务接续。
- 移动端 H5 视觉稿支持多屏并排预览、自定义尺寸、安全区与软键盘模拟、明暗主题、字号、增强对比度和减少动态效果。体验与质量团队按适用组合检查重排、焦点和读屏，分别记录预览与真机证据。完整外部视觉稿继续复用。

## [1.0.0] - 2026-12-26

### 新增

- `volvra-flow-owner` 默认半自动，依次确认需求规格与产品原型、最终 UX/UI。传 `--auto` 则自动完成两步。支持组合输入、正式稿补缺、存量规范复用、新项目自主设计或收集风格偏好。无界面需求跳过体验步骤。
- `flow.py` 新增 `prepare`、`revise` 和分类型的确认恢复。状态保存模式、修订轮次和交付版本。新流程在技术方案回执中记录关键决策及理由，后续阶段追加证据，脚本生成 JSON 和 Markdown 档案。旧版在途需求沿用原回执和门禁。

### 移除

- 停止支持 Claude Code，移除仓库中的 `.claude/`、`.claude-plugin/` 和 `CLAUDE.md`。版本脚本只校验和同步 Cursor、Codex 两份插件清单。

### 变更

- 新流程不再仅因技术方案定级为完整而暂停。独立挑战照常执行，涉及不可逆操作时逐项核对授权。直接调用脚本的接入方请按[交付流程](docs/design/requirement-flow.md)和[技术决策回执](docs/design/technical-decisions.md)更新参数与字段。

- 总控和五个团队 Owner 改为直接执行的技能，保留 `volvra-*-owner` 技能名，移除同名子代理注册。原先按代理类型调用的脚本需改用技能。重新安装时，安装器将带本插件安装标记的旧入口备份到 `~/.volvra/legacy-agents/<宿主>/`。
- 五个团队 Owner 迁入各自的 `teams/<团队>/skills/`。总控技能、阶段配置和门禁脚本移到根目录 `delivery-flow/`。直接调用脚本时请将 `teams/delivery-flow/scripts/flow.py` 改为 `delivery-flow/scripts/flow.py`。移除 `.agents/skills/` 下的六个 Owner 链接。安装脚本统一将技能汇总到 Cursor 和 Codex 各自的 `skills/`，覆盖旧版前检查 Owner 是否齐全。
- `flow.py next` 新增 `owner_skill` 和 `execution`。完整流程中工程和质量默认委派给通用子代理，其他团队默认在主会话执行。需要隔离的阶段优先使用新上下文，入口拒绝明确标注未隔离的 PRD 自查。阶段回执仍用原 Owner 技能名。

### 修复

- 工程阶段在定级或提交前请求人工决定时，流程可以暂停并恢复到原阶段。

## [0.5.0] - 2026-12-26

### 新增

- 为流程总控和五个团队 Owner 新增同名入口技能。在 Codex 输入 `$volvra-`，选择对应的 Owner 并写下任务，入口就会启动同名 Agent。各 Owner 的职责和配置保持不变。

## [0.4.4] - 2026-12-25

### 修复

- 修复有界面需求在 `ux-design` 阶段未产出视觉设计稿仍被门禁放行的问题：`flow.py start --ui` 新增 `--visual-source h5|external|skip`（默认 `h5`），`stages.json` 按 `visual_source` 将 `experience/visual-design.html` 和 `experience/visual-spec.md` 纳入 `ux-design` 必需产物校验；同步更新 `volvra-flow-owner`（进入 `ux-design` 前确认视觉来源）与 `volvra-ux-owner`（按 `visual_source` 执行，不得擅自跳过视觉设计）

## [0.4.3] - 2026-12-25

### 修复

- 修复在其他项目（如 AiGallery）中找不到 Volvra 子代理的问题：`scripts/install_plugin.py` 把 Owner 装到 Cursor 用户级子代理目录 `~/.cursor/agents/`，所有项目都能用 `/subagent-volvra-*` 调用；安装副本的 Cursor 清单去掉 `agents`，避免与用户级子代理重复注册

## [0.4.2] - 2026-12-25

### 修复

- 修复安装到 Codex 后找不到技能和 Owner、Cursor 可能识别不了链接形式 Owner 的问题：新增 `scripts/install_plugin.py`，按已提交的文件安装并展开符号链接；Codex 安装副本汇总 `skills/` 并在清单中声明 `skills`，Owner 的 TOML 入口装到 `~/.codex/agents/` 并改用插件目录的绝对路径；安装副本中的技能和 Owner 定义加上相对路径的解析说明

## [0.4.1] - 2026-12-25

### 变更

- 明确产品原型与交互稿分工，消除两份 H5 的职责冲突：产品原型（`volvra-h5-prototype`，收敛阶段）只定义流程、规则对应的页面和状态，低保真，不定视觉方向、不沉淀设计基线；体验精修师的交互稿 H5（`volvra-interaction-design`）与视觉设计稿为正式交付稿，在确认视觉来源后应用正式视觉基线与 Token，补齐时序、全部状态与反馈，作为工程实现与还原走查的依据。同步修改 `volvra-product-owner`、`volvra-ux-owner`、`prototype-standard.md`（D3）与 `interaction-state-standard.md`（D2）

## [0.4.0] - 2026-12-25

### 变更

- 有用户可见界面的需求必须产出可交互 H5 原型：`flow.py start --ui` 与 `preflight --ui` 在入口检查产品原型 `prototype/index.html`、`prototype/prototype-brief.md`（配置项 `stages.json` 的 `entry.ui_artifacts`）；`ux-design` 阶段的必须产出加入 `experience/interaction-prototype.html`。`volvra-product-owner`、`volvra-h5-prototype`、`volvra-prd-writing`、`volvra-ux-owner`、`volvra-interaction-design` 同步写明：原型与 PRD 同步产出和修订，静态设计稿不能代替可交互原型，交互稿以产品原型为底稿
- PRD 独立评审限定最多两轮：`volvra-prd-review` 新增“评审轮次”，第 1 轮全量评审要一次列全阻塞，第 2 轮只做增量复核且只对限定范围判阻塞，仍不通过时附“交负责人一次性确认”清单，拍板后只做落实核对；`volvra-requirement-clarification` 要求写 PRD 前一次问完，并新增“评审后补充澄清”；`volvra-prd-writing` 新增“按评审意见修订”，禁止修订时用〔撰写者决定〕代替产品决定；`volvra-flow-owner` 新增“PRD 评审轮次”调度规则

## [0.3.1] - 2026-12-25

### 变更

- 细化产品化工程团队的垂直切片实现规范：`volvra-tech-design` 与 `tech-design-standard.md` 明确按用户可观察行为切分垂直切片并记录依赖、开关隔离与独立验证方式；`volvra-feature-development` 改为按切片串行推进，支持逐片自审、独立提交及按需分批提测

## [0.3.0] - 2026-12-25

### 变更

- `volvra-flow-owner` 支持直接通过现成 PRD（文件路径或正文）或一句话需求描述启动流程：自动生成需求标识与工作区目录，并在进入 `flow.py start` 前派发 `volvra-product-owner` 完成澄清、写 PRD 与评审，无需用户手动建目录放文件
- Cursor 插件清单 `.cursor-plugin/plugin.json` 的 `agents` 改为指向 `./.agents/agents/` 目录，由目录内的 Owner 链接统一加载，新增 Owner 无需再逐个登记路径

## [0.2.0] - 2026-12-25

### 新增

- 流程入口新增只读命令 `flow.py preflight [需求标识]`，并在 `start` 前检查项目知识库、测试环境和工程基线。知识库缺失、画像未生效、`base_commit` 不存在、知识库未提交、测试工具未实测为阻断项；工程基线未验证为提示项。每条附处理办法，`start` 与 `preflight` 共用同一套检查
- 知识工程师团队 Owner `volvra-data-owner`，以及存量项目接入、新项目知识初始化、知识起草、经验沉淀、合入后复核五个技能和条目标准
- 知识库脚本 `kb.py`（`init`、`check`、`status`、`stale`、`pack`）和 `.volvra/knowledge/` 模板
- 需求工作流接入项目知识：入口固定知识库版本 `knowledge_commit`，存量项目缺少生效画像时给出警告；各阶段按 `knowledge_domains` 投递上下文包，门禁核对包的版本；准出评估后新增经验沉淀阶段 `knowledge-capture`
- `volvra-codebase-investigation` 补充可选的 code-review-graph 用法，各团队 Owner 补充读取项目知识的规则
- 质量团队新增技能 `volvra-formal-verification`（形式化验证），覆盖高风险不变量的模型检测、SMT 求解与属性测试，并写明结论的界限与阴性对照要求；质量团队 Owner 补充对应的路由规则

### 变更

- `volvra-visual-design` 新增第 0 步：新项目出视觉稿前必须先确认视觉来源（提供参考、指定风格或完全自由发挥），未确认不出稿
- `volvra-ux-owner` 将新项目视觉来源确认列为交给人决定的事项
- 项目初始化纳入测试工具与环境：`volvra-project-bootstrap` 登记测试工具要求并在基线上实测，`volvra-project-scaffold` 把测试工具安装与校验纳入骨架，`volvra-project-onboarding` 盘点存量项目的测试环境；`profile.md` 模板新增“测试工具与环境”章节；`volvra-device-testing` 支持使用 Artemis 执行 Android 真机测试并用 `uv run artemis doctor` 校验环境。宿主机变更一律交负责人确认后执行
- 更新 `docs/html/volvra-user-guide.html`，同步知识工程师团队、`knowledge-capture` 阶段、形式化验证、视觉来源确认、测试工具初始化、Artemis 真机测试及 `kb.py` 命令速查

### 修复

- Cursor、Claude Code 插件清单的 `author` 改为 `limao`，并统一脚本与示例文件头中的版权方和作者

## [0.1.0] - 2026-12-25

### 新增

- 产品设计、体验精修、产品化工程、质量四个团队 Owner 及其技能、标准与评测
- 需求自动工作流总控 `volvra-flow-owner`，阶段配置 `stages.json` 和门禁脚本 `flow.py`
- Cursor、Claude Code、Codex 三份插件清单，版本号由 `VERSION` 统一管理
