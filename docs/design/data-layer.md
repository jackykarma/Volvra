# Data 层设计：项目知识库

> 2026/12/29 更新。按 L0 至 L4 区分通用规范、项目约束、业务场景、模块约定和实现事实。命令与回执见[项目知识分层与维护](knowledge-lifecycle.md)。检索能否减少实际项目中的返工，仍需对照验证。

## 1. 目标与边界

产品、体验、工程和质量团队把本次需求的调查结果保存在 `workspace/<需求标识>/`。其中值得后续需求复用的结论，经负责人确认后进入项目知识库。

Data 层负责三件事：

- **接入**：新项目初始化或存量项目接入时，建立一份经负责人确认的项目知识库。业务方已有知识库的，登记并引用；没有的，帮业务方起草产品、UX、UI、业务规则等领域的知识。
- **投递**：为声明了检索领域的阶段整理上下文包，把生效画像和适用的知识条目交给对应团队。
- **维护**：准出评估后整理经验候选，代码合入后核查哪些知识可能已过时。

本设计参考了 Paraverse 技术方案中的“Data 工艺与知识适配”和 Karpathy 的 [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)。前者面向平台，依赖服务端、关系数据库、连接器和权限服务；后者面向个人知识库，由 LLM 维护一组 Markdown 页面。Volvra 以插件形式运行在宿主 Agent 中，取两者之长：

| 原则 | 来源 | Volvra 的做法 |
| :--- | :--- | :--- |
| 知识按归属分为通用、业务、项目三类 | Paraverse | 通用知识就是插件内各团队的标准；业务知识按领域选择接入模式；项目知识存在目标项目仓库中 |
| 知识整理后持续维护 | LLM Wiki | 区分原始资料、整理层和依据层，另用规约说明目录、条目格式和维护流程 |
| AI 只产候选，有权方确认后才能作为依据 | Paraverse | LLM 可以维护整理层；依据层的条目经人确认才生效，只有依据层会被投递 |
| 版本固定 | Paraverse | 版本就是 git 提交号，需求启动时记录知识库的提交号 |
| 按作业投递最小完整依据 | Paraverse | 按阶段和领域筛选条目，必要条目放不下时报告缺口，不截断 |
| 冲突不靠新旧裁决 | Paraverse | 并列保留，交负责人 |

本设计不做以下事情：

- 不做权限系统。知识库的读写权限沿用目标项目仓库的权限。
- 不做向量索引。检索结合结构化字段、中文双字词、可选 SQLite FTS5 和代码图谱。参考方案也主张首版不引入专用引擎，实测证明有收益后再加。
- 不往业务方的知识库写入，不复制业务方已有文档的正文。
- 不做跨项目、跨业务的经验晋升。项目经验只在本项目内使用。

## 2. 总体结构

![Data 层知识流转](../diagrams/data-layer/data-layer.svg)

[查看交互版](../diagrams/data-layer/data-layer.html)

知识来自目标项目代码、业务与设计资料、需求产物。知识团队起草候选，运行 `kb.py check` 检查格式与引用，交有权人确认。总控按阶段为产品、体验、工程和质量团队组装上下文包。合入后先用 `kb.py stale --since <提交号>` 预览影响范围，确认后加 `--mark` 才会把直接受影响的条目标为待核。

系统由五部分组成：

| 部分 | 形态 | 职责 | 位置 |
| :--- | :--- | :--- | :--- |
| Data 团队 Owner | 技能 | 按任务选择本团队技能，维护知识库的一致性，需要人确认的事项交人 | `teams/knowledge-data/skills/volvra-data-owner/SKILL.md` |
| 团队技能 | Markdown | 接入、初始化、知识起草、经验沉淀、合入后复核 | `teams/knowledge-data/skills/` |
| 知识库脚本 | Python 3.10+，只用标准库 | 初始化、格式与引用检查、过时检查、上下文组装 | `teams/knowledge-data/scripts/kb.py` |
| 项目知识库 | Markdown 与 JSON | 原始资料、整理层、依据层、来源登记 | 目标项目仓库的 `.volvra/knowledge/` |
| 代码图谱（可选） | code-review-graph | 查调用方、依赖方、关联测试和改动影响 | 仓库外的数据目录，见第 8 节 |

脚本检查格式、筛选投递内容并指出哪些证据可能过时。知识团队回到原始来源核实结论，条目生效、替代或作废由有权人决定。

## 3. 知识的归属与接入模式

### 3.1 三类归属

| 类别 | 由谁决定内容 | 存放位置 | Data 层能做什么 | 典型内容 |
| :--- | :--- | :--- | :--- | :--- |
| 通用知识 | Volvra 维护者 | 插件内各团队的 `standards/`、`deepthinking/` | 不管理，由各团队技能直接引用 | 技术方案标准、交互状态标准、测试策略标准 |
| 业务知识 | 业务方 | 业务方自己的知识库，或共建时暂存于 `.volvra/knowledge/` | 登记、聚合、起草，交业务方确认 | 产品定位、业务规则、术语、合规红线、品牌规范、设计系统 |
| 项目知识 | 项目负责人 | `.volvra/knowledge/` | 读写，生效前交负责人确认 | 项目画像、代码地图、架构决定、踩坑记录、缺陷模式 |

### 3.2 按领域选择接入模式

不同业务的知识现状不同，同一个项目内各领域也常常不同。比如 UI 有现成的 Figma 设计系统，业务规则却只存在于几个人的记忆里。因此接入模式按领域登记在 `sources.md` 中，不按项目整体决定。

| 模式 | 适用情况 | Volvra 做什么 | 什么时候可以作为依据 |
| :--- | :--- | :--- | :--- |
| 链接 | 已有版本化的知识库，如 Git 文档、飞书、Confluence、Figma | 登记位置、责任人、读取方式和修订。按授权试读，只保留定位和获准的逐字引文 | 核实版本和定位后起草引用候选，经确认生效并提交才可投递。仅登记来源不会投递原文 |
| 聚合 | 文档、工单、口头约定并存，可能互相矛盾 | 以同一个用户动作为单位聚合各处原文位置，把相反结果和各自依据并列 | 业务负责人裁定生效范围后 |
| 共建 | 没有成文知识 | 从现有代码、页面、PRD、设计稿和访谈中反推，起草知识页，引文、观察和推断分开写，缺口写成问题 | 对应领域的负责人确认后 |

产品、业务、UX 和 UI 的共建条目默认归属 `business`，由对应领域负责人确认。代码观察另列为项目知识。共建内容先放在 `.volvra/knowledge/` 中，需要跨项目共享时，由业务方迁到自己的知识库，再把模式改为链接。尚未选定接入模式时可登记“待定”。

各领域在共建时的起草重点：

| 领域 | 从哪里反推 | 起草什么 | 谁确认 |
| :--- | :--- | :--- | :--- |
| 产品 | 已确认的 PRD、现有功能入口、版本说明 | 功能树、目标用户与场景、已对外的承诺 | 产品负责人 |
| 业务 | 代码中的状态与校验、接口约束、客服案例 | 术语表、对象生命周期、规则决策表、例外 | 业务负责人 |
| UX | 现有页面与导航、交互代码 | 主要用户旅程、导航结构、交互状态与异常恢复 | 体验负责人 |
| UI | 主题与样式代码、资源文件、设计稿 | 组件清单、Token 清单与取值、品牌用语 | 体验负责人 |

起草每条规则时，各给一个应当成立和一个必须拒绝的例子。只追问会改变范围、承诺或关键动作的差别，其余写成待确认问题，不阻塞后续工作。

## 4. 知识库格式

### 4.1 三层结构

沿用 LLM Wiki 的三层结构，并把 Wiki 层拆成整理层和依据层：

| 层 | 内容 | 谁写 | 能否作为依据 |
| :--- | :--- | :--- | :--- |
| 原始资料 | 访谈记录、导出的文档、截图等共建时收集的材料。代码和链接模式的来源不复制进来 | 人放入，之后不修改 | 是被引用的对象 |
| 整理层 | 项目综述、各领域概览、实体页、对比页 | LLM 维护，无需逐页确认 | 否，只用于阅读和导航，不投递 |
| 依据层 | 项目画像、代码地图、知识条目 | LLM 起草候选，人确认后生效 | 是，只投递状态为生效的条目 |
| 规约 | 目录结构、条目格式、维护流程 | Volvra 提供模板，项目可补充 | — |

整理层可以引用依据层的条目。条目的 `sources` 不能指向 `wiki/`，应追到原始资料、代码、需求产物或已登记的来源。组包时脚本从固定提交读取 `profile.md`、`sources.md` 和 `entries/` 下的 Markdown 文件。代码地图用于定位，脚本不会整份投递。L0 规范由各专业技能直接读取。

### 4.2 目录

```text
.volvra/knowledge/
  SCHEMA.md           规约：本项目知识库的结构、约定和维护流程
  index.md            目录：每个页面和条目一行，带链接和一句话摘要
  log.md              日志：记录导入、确认、复核等维护操作
  sources.md          来源登记：按领域写明接入模式、位置、责任人、修订方式
  raw/                原始资料，放入后不修改
  wiki/               整理层
  profile.md          项目画像（依据层）
  code-map.md         代码地图（依据层）
  entries/            知识条目（依据层），按领域分目录
    product/  domain/  ux/  ui/  architecture/  code/  quality/  experience/
  index.json          通用索引，由 kb.py check 生成，不手改
```

`log.md` 每条以固定格式开头，例如 `## [2026-12-25] ingest | 回收站规则访谈`。单独执行 `check` 通过后会重建 `index.json`，不会追加维护日志。直接引用项目用例库规定数据文件的条目须标为 `restricted: quality`，也不会写入通用索引。阶段检索从固定提交重建可见条目的内存索引。

八个领域沿用参考方案的划分。归属、领域和表达方式分开记录：同一个按钮，品牌规范归业务方、领域是 UI；项目里的按钮实现归项目、领域是代码。

### 4.3 项目画像

`profile.md` 是需求启动时最先读的文件，内容包括：

- 基线：`base_commit`（画像依据的提交号）、`profile_version`（每次确认后加一）、确认人和确认日期。
- 技术栈、模块划分与模块间依赖，依据是构建脚本。
- 构建、单元测试、静态检查的命令，以及在 `base_commit` 上实际运行一次的结果。
- 目录与命名约定、分支与提交约定。
- 项目红线：合规、隐私、平台限制，以及负责人明确禁止的做法。
- 各模块的负责人，和已知的外部依赖方。
- 各领域的接入模式摘要，详情见 `sources.md`。

### 4.4 代码地图

`code-map.md` 记录在 `base_commit` 上查到的以下内容：页面与入口、路由、关键状态的写入点、模块依赖、测试覆盖的分布、近期修改最频繁的文件。存量项目不要求一次覆盖全部代码。接入时先覆盖负责人指定的模块，后续需求涉及新模块时再补。

每条结论按存量代码调查的规则标注“已验证、推断、未知”三类之一，并附文件位置。用 code-review-graph 查到的关系，回源码核实后才能标为“已验证”。

### 4.5 知识条目

每个条目一个 Markdown 文件，开头是元数据块。为了让 `kb.py` 只用标准库解析，元数据只允许 `键: 值` 和单层列表：

```markdown
---
id: KB-code-0007
domain: code
ownership: project
status: active
confidence: verified
sources:
  - app/src/main/java/com/demo/trash/TrashRepository.kt#L40-L88@3f2a9c1
  - workspace/REQ-20261225-trash-auto-cleanup-1024/quality/defects.md#D-003
applies_when: 回收站条目被恢复或彻底删除时
restricted: none
confirmed_by: 张三
confirmed_at: 2026-12-25
supersedes: none
---

## 结论
回收站条目的删除时间有两个写入点：……

## 例外与反例
……

## 怎样核实
……
```

字段说明：

- `ownership`：`project` 或 `business`。业务条目必须在 `sources` 中引用 `raw/` 下的资料或 `sources.md` 登记过的来源。
- `status`：`candidate`（候选）、`active`（生效）、`stale`（待核）、`superseded`（已替代）、`retired`（已作废）。只有 `active` 会被投递。
- `confidence`：`verified`、`inferred`、`unknown`，含义与存量代码调查一致。
- `sources`：每条引用写成“路径#定位@修订”。代码引用的修订是提交号。不能引用 `wiki/` 下的页面。
- `restricted`：`none` 或 `quality`。标为 `quality` 的条目只投递给质量团队的阶段，用于保存不能让实现者看到的测试方法和样本。
- `supersedes`：被本条替代的条目编号。旧条目改为 `superseded`，不删除。

两个生效条目结论相反时，两条都保留，并在各自的“例外与反例”中写明对方编号，交负责人裁定。脚本和 Agent 都不按新旧或数量自动选择。

## 5. 团队与技能

### 5.1 Owner 的定位

`volvra-data-owner`（知识工程师）对知识库的一致性负责：条目有依据、格式合格、生效的条目经过确认、过时的条目被标出。

- **不替其他团队做领域决定。** 共建模式下可以起草产品、UX、UI 的知识，但设计系统的取值、技术决定、测试方法由对应团队和负责人确认。
- **不发布业务规则。** 业务知识的候选必须经业务方确认后才能生效。
- **不改代码。**
- 以下事项交人决定：候选条目生效、冲突条目的裁定、替代或作废已生效的条目、某个领域的接入模式、新增来源或扩大读取范围、项目红线的增删。

### 5.2 技能

| 技能 | 中文名 | 使用场景 | 要解决的核心问题 |
| :--- | :--- | :--- | :--- |
| `volvra-project-onboarding` | 存量项目接入 | 已有代码的项目第一次接入 Volvra | 防止每个需求都从零调查，按领域判断接入模式，从指定提交建立经负责人确认的画像和代码地图 |
| `volvra-project-bootstrap` | 新项目知识初始化 | 新项目配置与首个需求的工程基线 | 先登记平台、环境和已知约束，保留候选画像。工程团队验证骨架后再补实测结果和架构条目 |
| `volvra-knowledge-intake` | 知识起草 | 聚合或共建模式的领域，或新增一份原始资料时 | 防止把推断当规则，按领域起草候选，引文、观察和推断分开写，缺口写成问题交有权方 |
| `volvra-knowledge-capture` | 经验沉淀 | 准出评估通过门禁后，等待放行决定前 | 防止踩过的坑下次再踩，从缺陷根因、方案取舍、验收结论中提炼带适用条件和反例的候选 |
| `volvra-knowledge-refresh` | 合入后复核 | 代码合入主干后，或链接来源改版后 | 防止过时知识继续被使用，找出受影响的条目并重新核实 |

单独查阅时，从 `index.md` 定位条目，无需调用专业技能。值得保留的结论先记为候选。需求执行期间，各团队按本轮上下文包取用已确认知识，发现矛盾就提交反馈。准出建议之后再由 `volvra-knowledge-capture` 汇总经验。

### 5.3 与其他团队的交接

| 方向 | 内容 |
| :--- | :--- |
| 交给各团队 | 按派发生成的上下文包 `workspace/<需求标识>/context/<阶段>.md` 和同名 JSON 清单 |
| 从工程团队接收 | 技术方案中的架构决定、存量代码调查报告、缺陷根因 |
| 从体验团队接收 | 设计系统与 Token 的位置和版本；共建的 UX、UI 知识由体验负责人确认 |
| 从质量团队接收 | 缺陷模式、测试方法。可能泄露验收答案的内容标为 `restricted: quality` |
| 从产品团队接收 | 本轮确认的变更单、需求规格或缺陷恢复条款。共建的产品知识由产品负责人确认 |
| 交给人 | 待确认的候选清单、冲突条目、待核条目、需要决定接入模式的领域 |

## 6. 两个初始化场景

首次接入或继续未完成的初始化时，在主会话调用 [`volvra-project-init`](../../delivery-flow/skills/volvra-project-init/SKILL.md)。它根据代码、画像和提交记录判断进度。项目预检通过后，后续需求沿用已提交的知识库。

[接入问题表](../../delivery-flow/skills/volvra-project-init/references/questions.md)区分两类选择。产品、业务、UX、UI 各自选择链接、聚合、共建或待定。团队再决定在哪维护内容，可用项目内 Markdown、独立仓库、外部平台、文档站或混合方式。项目内始终保留画像、索引和来源记录。只建库时可以暂不配置工程和测试环境。

### 6.1 存量项目接入

1. 负责人指定基线提交和首批覆盖的模块。
2. 首次建库运行 `kb.py init` 建立目录骨架。已有知识库先运行 `status` 和 `check`，保留现有编号和确认记录，按需补模板。
3. 执行 `volvra-project-onboarding`：
   - 逐个领域判断现状，提出接入模式建议，交负责人确定后写入 `sources.md`。
   - 读取构建脚本，整理模块和依赖。
   - 在基线提交上实际运行构建、测试和静态检查，记录命令和结果。运行不了的写明原因，相关结论标为“推断”。
   - 对首批模块整理代码地图。热点文件从 `git log` 的修改频率取得。装了 code-review-graph 时，用它辅助查调用方和依赖，见第 8 节。
   - 请负责人补充红线和模块负责人。从现有文档中找到的红线写成候选，不直接生效。
4. 按[存量调查流程](../../delivery-flow/skills/volvra-project-init/references/survey.md)补齐所选领域。产品团队整理功能地图、现状规格和业务规则。体验团队核对流程、界面状态、组件和设计变量。选择运行走查后，质量团队在隔离环境采集证据。可改用用户提供的材料、只查代码和文档或随需求补齐。
5. 对聚合或共建模式的领域，执行 `volvra-knowledge-intake` 起草候选。链接模式只记录定位和获准引文，可生成引用候选。调查批次、报告和样本在 `workspace/project-init/`。只有获准保存的脱敏文字观察和取值才导出到 `raw/`。
6. 运行 `kb.py check`，修正格式和引用问题。
7. 负责人确认画像，首次生效时 `profile_version` 记为 1。各领域负责人分别确认候选，已确认的条目才改为 `active`。

接入完成的标准：负责人确认了画像和各领域的接入模式；首批模块的代码地图中，每条结论都标注了类别并附有位置；未知项和待确认问题已列出。共建领域的知识不要求在接入时完成，可以随需求逐步补齐。

### 6.2 新项目初始化

新项目确认类型和目标平台后直接选择知识来源、维护方式和初始内容。没有产品文档或设计稿时可先建模板，随需求积累。初始化不收集首版功能。

独立初始化只做第一步。数据团队在首个需求验证工程骨架后继续第二步。

1. **初始化配置。** 登记目标平台、测试环境、已知红线和协作约定。按领域确定资料接入方式。还没有代码时，画像保留 `candidate`，`base_commit` 记为 `none`。通过 `kb.py check` 后可进入需求准备，技术栈、架构和测试框架留给首个需求。
2. **首个需求。** 带需求标识的预检确认入口材料通过后，工程团队结合需求选型，用 `volvra-project-scaffold` 搭建并验证工程骨架。数据团队实测后以骨架提交为 `base_commit` 补齐画像，把已确定的分层和状态归属规则起草成架构条目，交负责人确认。

共建领域的产品、业务、UX、UI 知识，从首批需求的 PRD 和设计规格起草，随需求逐步积累。

## 7. 知识库脚本

| 命令 | 作用 |
| :--- | :--- |
| `kb.py [--root <项目根目录>] init` | 建立 `.volvra/knowledge/` 目录骨架和模板，已存在时不覆盖 |
| `kb.py check` | 检查画像与条目格式、编号、关联、引用、目录和本地链接。业务条目至少引用一份 `raw/` 资料或已登记来源。产品、业务、UX、UI 需登记接入模式。通过后重建 `index.json`。候选画像也可通过此项检查 |
| `kb.py check-profile` | 只读检查画像是否生效、版本和确认记录是否有效、基线提交是否可查。测试环境另由总控检查 |
| `kb.py stale --since <提交号>` | 检查文件改动、来源修订、日期和错误反馈。加 `--mark` 后将直接受影响的生效条目标为 `stale`，图谱推断的间接影响只供复核 |
| `kb.py pack <需求标识> <阶段> --commit <提交号> --domains <领域列表>` | 从固定版本按权限、必需依据和需求相关性生成上下文包和投递清单 |
| `source-sync`、`source-read`、`intake` | [登记来源、按定位试读和导入候选](../../teams/knowledge-data/standards/intake.md) |
| `kb.py facts --commit <知识提交> [--code-commit <工程提交>]` | 将固定画像与指定工程提交对照，列出目录、入口、版本和变动路径的样本。工程提交默认为 HEAD |
| `review`、`impact`、`evaluate` | [记录决定、核对在途影响和评测检索](knowledge-lifecycle.md) |
| `kb.py status` | 输出各状态、各领域的条目数，各领域的接入模式，以及待确认的候选和待核条目 |

脚本在项目内维护 `.volvra/knowledge/` 和需求上下文，读取 PRD、阶段范围、反馈及获准资料。宿主负责外部连接。可选图谱保存在仓库外。运行 `python -m unittest discover -s teams/knowledge-data/scripts` 可验证知识库脚本。

## 8. 代码图谱

代码图谱使用 [code-review-graph](https://github.com/tirth8205/code-review-graph)，作为可选依赖。它用 Tree-sitter 解析代码，把函数、类、导入、调用和测试关系存进一个本地 SQLite 文件，支持 Kotlin 和 Java，可以按 git 改动增量更新。Paraverse 方案的本地工厂也用它做结构图。

使用约定：

- **独立安装和授权。** [可选工具引导](../../delivery-flow/skills/volvra-project-init/references/tools.md)由数据团队负责图谱部分。经批准可以把指定版本的包安装到仓库外的虚拟环境。启用前单独确认当前仓库的授权，不执行会改写 MCP 和 Git 钩子的 `code-review-graph install`。
- **图谱放在仓库外。** 代码图谱是知识库的可选检索索引，构建时用 `--data-dir` 指定目录。索引可以重建，不提交到目标仓库。经过源码核实的结论才写入代码地图或知识条目。
- **按版本构建。** 按[图谱说明](../../teams/knowledge-data/standards/graph.md)启用后，启动、打包和合入复核时检查图谱。指定的工程提交须与当前 HEAD 一致，若检查范围内还有未提交的改动，也会退回源码检索。已核实的同版图谱可以复用。此前的建图提交是当前提交的祖先时可增量更新，版本关系不符或旧图不完整就重建。
- **结果只算候选。** Tree-sitter 只看语法，无法确认重载、动态分派、依赖注入、反射和带插值的路由。图谱查到的路径回源码核实后，才能写进代码地图或条目并标为“已验证”。图谱查不到的调用不能当作不存在。
- **没装时照常工作。** 技能退回 `rg` 加 `git log` 的做法，在报告中写明未使用图谱。

首版不做参考方案中的编译器解析层（javac 符号表和 Kotlin 编译器绑定），动态调用在调查报告中标为“未知”。

## 9. 接入需求自动工作流

### 9.1 版本固定

首次执行 `flow.py start` 时，脚本把最近一次修改 `.volvra/knowledge/` 的提交号写入 `flow/state.json` 的 `knowledge_commit`。重新启动同一需求时沿用原值。换版需要负责人明确决定，并且流程仍允许修订需求。操作条件见[回流和复核](knowledge-lifecycle.md#回流和复核)。

另外两个提交号用来回答工程问题。`base_commit` 是画像核实过的基线，`code_commit` 是这次组包对照的工程版本。有候选构建时，除 `implementation` 和 `fix` 外，组包命令指定该构建的提交号。其余情况默认取工程 HEAD。工程版本变化不会改写已确认的画像和授权。

### 9.2 入口门禁

正式启动前，`flow.py` 检查工作区画像与最近一次知识库提交中的画像是否一致，核对生效记录及基线提交。画像第八节“测试工具与环境”必须有记录，每项须为“已验证”或“不适用”。第二节“构建与检查”缺项或未验证会提示。启动检查不会代跑测试，也不会逐条检查所有知识文件。维护者应先执行 `kb.py check` 并提交本轮知识变动。

### 9.3 上下文投递

需求已固定知识版本且阶段声明了 `knowledge_domains` 时，`flow.py next` 在 `inputs` 中列出 `context/<阶段>.md`。主会话在派发前原样执行 `knowledge.command`，调用 `kb.py pack` 生成上下文包。下表列出 [stages.json](../../delivery-flow/stages.json) 中普通条目的检索领域。必需依据可跨领域，仍受可见范围限制。

| 阶段 | 投递的领域 |
| :--- | :--- |
| `bug-reproduce` | product、domain、quality |
| `bug-assessment` | product、domain |
| `ux-design` | product、domain、ux、ui |
| `tech-design` | architecture、code、domain、experience |
| `tech-review`、`engineering-review` | architecture、code、domain |
| `design-challenge` | architecture、domain、quality |
| `test-planning` | domain、quality、experience |
| `test-case-review`、`verification`、`quality-review` | domain、quality |
| `implementation`、`fix`、`build-check` | architecture、code、experience |
| `ux-review` | ux、ui |
| `product-acceptance` | product、domain |
| `release-gate` | quality |
| `knowledge-capture` | 不另组包。已有投递记录时接收 `knowledge/feedback.json` |

组装规则：

1. **核对可见范围。** 从固定提交读取生效画像与 `active` 条目。只有质量团队负责的阶段可启用 `--include-restricted`。外部来源须在固定版本和当前登记表中都存在，任一处标为 `denied` 或 `revoked` 就排除对应条目。已到失效日的条目也不投递。
2. **区分提醒和失效。** 来源修订变化、已到复核日、带提交号的仓库引用在所选工程版本中有变动，都会标为“可能过时”。执行人要回源核对。链接条目只保留出处与获准引文，脚本不会用最新原文替换原引用。
3. **检索并补全。** 查询文本来自可选的 `prd.md`、本阶段 `context/<阶段>.scope.json` 和命令行查询。脚本不会自动检索 `change.md` 或 `bug.md`。可把关键编号填到阶段范围文件的 `query`。L1、`required: true` 和显式指定的编号列为必需。普通关联扩展一跳，依赖和冲突则递归补齐，连同相关条目一起列为必需。
4. **按预算交付。** 成功的包包含画像。当前包和历史副本都按换算链接后的长度检查，默认各限 60000 字符。可选条目装不下时整条跳过，编号记入清单的 `omitted`。缺少必需依据或预算不足时，脚本写入缺口说明，清空 `delivered`，在 `missing_required` 列出缺口并返回失败。先解决缺口再重新组包。
5. **核对回执。** `flow.py complete` 核对清单的需求、阶段、领域、可见范围、版本与正文摘要。已投递条目时还用 `impact` 复查。当前阶段的来源被撤权、移除登记或条目到期时，门禁拒收，需重新组包。清单能证明送出了什么，实际采用情况看回执的 `knowledge_feedback`。

画像和条目来自不同目录。[kb_links.py](../../teams/knowledge-data/scripts/kb_links.py) 按各自的原文位置换算 Markdown 相对链接和图片路径。以画像中的 `code-map.md` 为例，当前包从 `context/` 返回项目根目录要上溯三层，历史副本从 `context/history/<阶段>/<摘要>/` 要上溯六层。两者都指向 `.volvra/knowledge/code-map.md`。脚本保留查询参数和锚点，跳过外链、绝对路径与代码示例，不复制链接目标。链接打开的是工作区文件，核对历史内容时按清单中的提交号查原文。

当前包用同名 JSON 清单，历史副本用同目录的 `manifest.json`。`chars` 和 `sha256` 分别对应各自的正文。归档目录名仍取当前清单去掉 `archive` 后的摘要。重跑时复用相同归档，不改写旧包。若同名归档内容不符，脚本保留原件并报错，先核对该目录的清单和正文。来源撤权时仍按各自清单核验，只有未被改动的相关正文会换成撤权提示。

检索、权限和预算逻辑见 [kb_delivery.py](../../teams/knowledge-data/scripts/kb_delivery.py)，查询输入和排序见 [kb_search.py](../../teams/knowledge-data/scripts/kb_search.py)，回执校验与反馈汇总见 [knowledge_flow.py](../../delivery-flow/scripts/knowledge_flow.py)。

### 9.4 经验沉淀阶段

`release-gate` 配置了 `fail_continues: true`。准出回执通过校验后，即使结论为 `fail`（建议不放行），也会进入 `knowledge-capture`。主会话默认加载 `volvra-data-owner`，执行 `volvra-knowledge-capture`，在 `knowledge/candidates.md` 中列出候选。没有新增候选时也要写明原因。

沉淀阶段首次返回 `fail` 后可补交一次，连续两次返回 `fail` 则暂停。沉淀通过后，流程才进入 `awaiting-decision`，等待负责人决定是否放行。沉淀不改变准出建议。

负责人同意收录后，在流程外按[来源与候选导入规则](../../teams/knowledge-data/standards/intake.md)运行 `kb.py intake --candidates`。该入口只接收架构、代码、质量和经验四个领域的候选。条目仍需确认生效并提交，才可投递给后续需求。

### 9.5 合入后复核

合入主干由人执行。首次复核从画像的 `base_commit` 开始，以后从上次复核提交开始。外部来源改版先同步修订。预览 `stale` 后按确认范围标记，再由 `volvra-knowledge-refresh` 逐项查原文、当前实现和调用方。图谱推断的间接影响只给线索。

确认仍成立的条目可用 `review … refresh` 更新来源。结论改变时，新建候选并用 `supersedes` 指明旧编号，批准新条目时一并替代旧条目。无法确认的保持待核。旧需求继续使用固定提交，受影响的阶段可用 `kb.py impact` 查询。见[复核操作与换版条件](knowledge-lifecycle.md#回流和复核)。

## 10. 已确认的决定

| 编号 | 问题 | 决定 |
| :--- | :--- | :--- |
| 1 | 知识库放在哪里 | 目标项目仓库的 `.volvra/knowledge/`，与代码分开提交，以 Git 提交号标识版本 |
| 2 | Data 层的形态 | 第五个团队，设 Owner `volvra-data-owner`，有技能和脚本 |
| 3 | 业务知识怎样接入 | 按领域登记链接、聚合、共建三种模式，接入和初始化按模式走不同流程 |
| 4 | 知识库的组织方式 | LLM Wiki 结构，分整理层和依据层，只投递依据层 |
| 5 | 代码图谱 | code-review-graph 作为可选依赖，不安装 git 钩子和 MCP 配置，由技能按需构建 |

## 11. 版本影响

[0.2.0 版](../../CHANGELOG.md)引入知识团队、技能和经验沉淀阶段，按 `AGENTS.md` 的规则升 MINOR。`stages.json` 中的 `knowledge_domains` 可选，`state.json` 中的 `knowledge_commit` 固定知识版本。2.1.0 版增加来源接入、检索排序和[投递反馈](knowledge-lifecycle.md)，阶段回执可用 `knowledge_feedback` 记录条目的使用情况。

安装脚本按 Cursor 清单从 `teams/knowledge-data/skills/` 收录知识团队技能，供 Cursor 和 Codex 调用。流程按 `stages.json` 的 `owner` 加载[知识团队 Owner](../../teams/knowledge-data/skills/volvra-data-owner/SKILL.md)。修改接入规则时，同步核对 `volvra-codebase-investigation` 的图谱用法、`AGENTS.md` 的团队和测试说明，并在 `CHANGELOG.md` 的 `[Unreleased]` 下记录影响。

## 12. 执行规则与项目决定

| 事项 | 现行规则 | 项目仍需核实或决定的内容 |
| :--- | :--- | :--- |
| 上下文包长度 | [kb.py](../../teams/knowledge-data/scripts/kb.py) 的 `pack` 默认上限为 60000 字符，可用 `--max-chars` 调整 | 结合实际投递清单中的遗漏和必需依据缺口，评估默认值是否合适 |
| 候选确认人 | 按[条目标准](../../teams/knowledge-data/standards/knowledge-entry-standard.md)分工。项目知识交项目负责人，业务知识交业务方，共建的产品、UX、UI 知识交对应领域负责人 | 由有权确认的人逐条核对依据，决定是否采纳及适用范围 |
| 知识库提交 | [知识团队 Owner](../../teams/knowledge-data/skills/volvra-data-owner/SKILL.md) 要求单独提交 `.volvra/knowledge/` 的修改，按项目 `AGENTS.md` 写明条目变动 | 提交前核对变更范围和 `kb.py check` 结果 |
| 外部来源 | 宿主通过已授权的连接试读飞书、Confluence 等来源，脚本按[接入规则](../../teams/knowledge-data/standards/intake.md)登记结果。无法识别修订时标为 `unversioned`，不能据此起草新候选 | 由负责人确认来源和读取范围。离线材料也要核实留存许可、定位和版本 |
| 代码图谱 | [code-review-graph](../../teams/knowledge-data/standards/graph.md) 默认关闭。授权按本机仓库路径记录，工具文件或版本变化后需重新授权、重建图谱 | 项目负责人决定是否启用及批准哪个版本。插件不统一指定版本 |

## 13. 待验证的项目场景

1. 在获准接入的存量项目中，选一个链接领域和一个共建领域，记录负责人修改最多的内容。项目负责人同意使用图谱时，在同一代码版本上比较启用和未启用图谱时的代码地图。
2. 用同一小需求、同一代码基线和相同权限做对照，比较使用上下文包和仅提供原始资料时，存量代码调查与技术方案各自的返工次数。正式流程仍按第 9 节执行投递门禁。

## 14. 实施状态

| 已实现的内容 | 仓库依据 |
| :--- | :--- |
| Owner 与条目标准 | `teams/knowledge-data/skills/volvra-data-owner/SKILL.md`、`teams/knowledge-data/standards/knowledge-entry-standard.md` |
| 知识团队技能及评测 | `teams/knowledge-data/skills/` |
| 知识库模板 | `teams/knowledge-data/templates/` |
| 初始化、检查、来源登记、投递与复核 | [知识库脚本和测试](../../teams/knowledge-data/scripts/)，包括 `kb.py`、`kb_*.py` 和 `test_kb*.py` |
| 固定知识版本、校验投递清单、收集反馈和沉淀经验 | [工作流知识测试](../../delivery-flow/scripts/test_knowledge_flow.py)、[命令行集成测试](../../delivery-flow/scripts/test_flow_cli.py)及[流程总控](../../delivery-flow/skills/volvra-flow-owner/SKILL.md) |
| 其他团队的衔接 | 四个团队 Owner 的“调用技能的方式”，`volvra-codebase-investigation` |

`kb.py check` 还核对生效条目的确认人和确认日期、编号格式 `KB-<领域>-<四位序号>` 与所在目录。生效条目的 `supersedes` 须指向已替代条目。链接模式的领域至少登记一个来源。

`flow.py` 与 `kb.py` 通过命令行交接，互不导入。启动时通过子进程检查图谱，在途变更由 `impact` 检查。命令行集成测试在临时 Git 仓库里实际执行打包和门禁，团队产物使用样例。[图谱测试](../../teams/knowledge-data/scripts/test_kb_graph.py)使用模拟工具。第 13 节的真实项目对照仍缺少实测记录。
