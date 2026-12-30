# Agent 规则

## Skills 目录

- 公共技能放在 `.agents/skills/`。团队技能（含 Owner）放在 `teams/<团队>/skills/<技能名>/SKILL.md`。流程总控放在 `delivery-flow/skills/volvra-flow-owner/SKILL.md`。
- Cursor 和 Codex 通过安装后的插件加载总控和团队 Owner。`.agents/skills/` 只放公共技能。当前仓库已移除 `.workbuddy/skills` 链接。另行配置 WorkBuddy 时只链接公共技能，修改时只改源目录。
- 克隆仍含 WorkBuddy 链接的旧版本时，可用 `git clone -c core.symlinks=true <repo>`（Windows 需开启开发者模式）。

## 流程总控与团队 Owner

- 用户在本仓库明确说“启动 Eval”“跑 Eval”或要求执行 Volvra 对照评测时，按 `teams/quality/skills/volvra-eval/SKILL.md` 的自动评测步骤直接运行 `python eval/bench.py run`。按用户指定的题号等条件传参，默认 P02、P06。等到评测结束后交付报告链接、结果和异常。询问用法、讨论方案、修改评测代码、只建计划或查看报告时不发起模型委托。

- 各团队 Owner 在 `teams/<团队>/skills/volvra-<名称>-owner/SKILL.md` 中定义职责、路由和交付规则。新增 Owner 时只维护所属团队的源文件，不在 `.agents/skills/` 下建链接，也不注册同名子代理。
- 主会话加载 `volvra-flow-owner` 启动或继续需求交付。`delivery-flow/stages.json` 定义各阶段，`delivery-flow/scripts/flow.py` 管理状态和门禁。脚本测试用 `python -m unittest discover -s delivery-flow/scripts`。
- `flow.py next` 返回的 `owner` 是技能名，`owner_skill` 是技能文件路径。`execution` 为 `inline` 时在主会话执行，为 `subagent` 时由通用子代理加载同一技能。完整流程中工程和质量默认委派。要求隔离的阶段或专业技能使用不继承作者对话的独立上下文，按技能要求控制输入。
- `volvra-data-owner` 负责目标项目的 `.volvra/knowledge/` 知识库，设计见 `docs/design/data-layer.md`。知识库脚本是 `teams/knowledge-data/scripts/kb.py`，只用 Python 标准库，脚本测试用 `python -m unittest discover -s teams/knowledge-data/scripts`。`flow.py` 通过 `kb.py pack` 为各阶段组装上下文包，两个脚本互不导入。

## 插件版本

- 本仓以插件对外提供，宿主清单为 `.cursor-plugin/plugin.json` 和 `.codex-plugin/plugin.json`。版本号以根目录 `VERSION` 为唯一来源，遵循语义化版本 `MAJOR.MINOR.PATCH`，不要手改清单里的 `version`。
- 判断升哪一位：`stages.json` 结构、`flow.py` 回执或产物格式、Owner 的 `name` 等不兼容改动升 MAJOR；新增技能、团队或阶段等向后兼容的能力升 MINOR；修缺陷、调整提示词或文档升 PATCH。
- 每次影响插件使用者的改动，在 `CHANGELOG.md` 的 `[Unreleased]` 下记一条。发版时执行 `python scripts/plugin_version.py bump <major|minor|patch>`，同步 `VERSION`、两份清单和 `CHANGELOG.md`。提交后打 tag `v<版本号>`。
- 每次提交并更新插件版本后，执行 `python scripts/install_plugin.py` 同步安装到本机 Cursor 和 Codex，不要手工复制。脚本先检查 Git 跟踪的文件是否包含总控及各阶段的 Owner，再为两个宿主汇总 `skills/`，各安装副本的清单都指向该目录。Codex 另注册本地 marketplace `volvra-local`。升级时，旧版安装器生成的 Owner 子代理会移到 `~/.volvra/legacy-agents/<宿主>/`。安装后 Cursor 执行 Reload Window，Codex 重启。脚本测试用 `python -m unittest discover -s scripts`。
- 新增团队或流程的技能目录时，同步更新 Cursor 清单里的 `skills` 路径。两个宿主的安装副本都按这份清单汇总技能。
- 提交前用 `python scripts/plugin_version.py check` 校验一致性，脚本测试用 `python -m unittest discover -s scripts`。

## 代码与文档同步

- 每次修改代码、配置、流程或 Skill 时，必须在同一次变更中同步更新受影响的文档。新增能力没有对应说明时，补到相关章节。
- 对照实际改动核查 `docs/html/volvra-architecture.html` 和 `docs/design/`。设计或流程变化时，写清要解决的问题、工作原理、交接产物和异常处理，同步更新受影响的跨模块协作全图、模块流程图、Skill 协作图、示例和索引。
- 使用方式变化时，更新 `docs/html/volvra-user-guide.html`。知识库流程变化时，更新 `docs/html/data-knowledge-lifecycle.html`。影响插件使用者的改动仍须按版本规则记录到 `CHANGELOG.md`。
- 交付前对照代码和测试核实文档，检查改动涉及的链接、图中分支和返工路径。交付时说明更新了哪些文档。若核对后确认无需改动文档，说明原因。

## 文档写作

- 语言精炼准确：直接陈述结论和依据，不写空泛铺垫、宣传语和套话。
- 数字、引用、限定和归因与来源一致，不把相关写成因果，不把可能写成确定。
- 新写或修改的中文文档，交付前按 `.agents/skills/humanizer-zh/SKILL.md` 润色。

## 文档画图

画图前先遵循 `.agents/skills/doc-diagrams/SKILL.md` 按输出格式路由：

- **HTML 文档中的图**：不使用 `archify`，直接在 HTML 中用内联 SVG、Canvas 或 HTML/CSS 绘制。
- **Markdown 文档中的图**（架构图、流程图、时序图、状态机、数据流、ERD 等）：统一用 `archify` 绘制，不手写 ASCII 图，也不直接写 Mermaid。

- Skill 位置：`.agents/skills/archify/SKILL.md`，画图前先读取并遵循。
- 产物目录：`docs/diagrams/<diagram-slug>/`，保存 `candidate.json`（源数据）、`<diagram-slug>.html`（交互版）和 `<diagram-slug>.svg`（静态版）。改图时修改 `candidate.json` 后重新生成，不另建目录。
- 生成命令：`node .agents/skills/archify/bin/archify.mjs finalize <type> <candidate.json> <output.html>`。
- 导出 SVG：`node .agents/skills/archify/bin/export-svg.mjs <diagram.html> <image.svg> light`（需要本机 Chrome）。
- Markdown 中嵌入 SVG，并在图下附交互版链接，使用相对路径：

  ```markdown
  ![五层架构总览](../diagrams/layers-overview/layers-overview.svg)

  [查看交互版](../diagrams/layers-overview/layers-overview.html)
  ```

- 图中标签使用简体中文，图的说明文字同样经过 `humanizer-zh` 润色。

## Git 提交规范

每次提交代码（`git commit`）时必须遵守以下 commit message 规范：

### 格式要求

```text
<type>: <简明中文标题>

修改点：
- <具体改动 1>
- <具体改动 2>
```

### 常用 type

- `feat`：新增功能或能力
- `fix`：修复缺陷
- `docs`：仅修改文档或注释
- `refactor`：重构（既不新增功能也不修复缺陷）
- `chore`：构建、配置、依赖、脚本等杂项改动
- `test`：新增或调整测试

### 内容规范

- commit message 必须使用简体中文，标题简洁明确（建议不超过 50 字），不加句号。
- 标题与正文之间保留一个空行。
- 正文必须明确列举本次修改点，每条对应一项具体改动，写清改了哪个文件或模块、做了什么。
- 不能只写"优化代码""修复问题""更新文档"等笼统描述。
- 修改点用无序列表（`- `）逐条列出，只写实际发生的改动，不添加原改动没有的内容。

示例：

```text
fix: 修复订单金额计算精度问题

修改点：
- 调整 `order/PriceCalculator.kt` 中的金额计算，改用 BigDecimal 避免浮点误差
- 新增 `PriceCalculatorTest` 覆盖小数位进位场景
- 更新 `docs/contracts/artifacts.md` 中订单金额字段说明
```
