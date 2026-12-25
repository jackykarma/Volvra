# Agent 规则

## Skills 目录

- 项目级 skills 统一放在 `.agents/skills/`，Cursor 和 Codex 直接读取该目录。
- `.workbuddy/skills` 和 `.claude/skills` 都是指向 `../.agents/skills` 的符号链接，分别供 WorkBuddy 和 Claude Code 读取。新增或修改 skill 只改 `.agents/skills/`，不要在链接目录下单独放文件。
- `CLAUDE.md` 只通过 `@AGENTS.md` 引用本文件，规则统一写在 `AGENTS.md`。
- 在其他机器上克隆时需开启符号链接支持：`git clone -c core.symlinks=true <repo>`（Windows 需开启开发者模式）。

## Agents 目录

- 各团队 Owner 是 agent，定义只写在 `teams/<团队>/<name>.md`，由 Owner 按路由规则调用本团队 `teams/<团队>/skills/` 下的技能。
- `.agents/agents/<name>.md` 是指向各团队 Owner 定义文件（`teams/<团队>/<name>.md`）的符号链接；`.claude/agents`（Claude Code 和 Cursor 读取）与 `.codebuddy/agents`（WorkBuddy 读取）都是指向 `../.agents/agents` 的符号链接。
- Codex 只支持 TOML 格式，`.codex/agents/<name>.toml` 只放 `name`、`description` 和一条“先读取对应团队 Owner 定义文件”的指令。修改 Owner 定义文件的 `name` 或 `description` 时同步修改这里。
- 新增 Owner 时，在 `.agents/agents/` 下加链接，在 `.codex/agents/` 下加 TOML 入口，不要在链接目录下单独放文件。
- 需求自动工作流总控 `volvra-flow-owner` 定义在 `teams/delivery-flow/volvra-flow-owner.md`，只做调度，不属于任何产出团队。它的阶段配置是 `teams/delivery-flow/stages.json`，门禁脚本是 `teams/delivery-flow/scripts/flow.py`，脚本测试用 `python -m unittest discover -s teams/delivery-flow/scripts`。
- 知识工程师团队 Owner `volvra-data-owner` 定义在 `teams/knowledge-data/volvra-data-owner.md`，负责目标项目的 `.volvra/knowledge/` 知识库，设计见 `docs/design/data-layer.md`。知识库脚本是 `teams/knowledge-data/scripts/kb.py`，只用 Python 标准库，脚本测试用 `python -m unittest discover -s teams/knowledge-data/scripts`。`flow.py` 通过 `kb.py pack` 为各阶段组装上下文包，两个脚本互不导入。

## 插件版本

- 本仓以插件对外提供，宿主清单为 `.cursor-plugin/plugin.json`、`.claude-plugin/plugin.json`、`.codex-plugin/plugin.json`。版本号以根目录 `VERSION` 为唯一来源，遵循语义化版本 `MAJOR.MINOR.PATCH`，不要手改清单里的 `version`。
- 判断升哪一位：`stages.json` 结构、`flow.py` 回执或产物格式、Owner 的 `name` 等不兼容改动升 MAJOR；新增技能、团队或阶段等向后兼容的能力升 MINOR；修缺陷、调整提示词或文档升 PATCH。
- 每次影响插件使用者的改动，在 `CHANGELOG.md` 的 `[Unreleased]` 下记一条。发版时执行 `python scripts/plugin_version.py bump <major|minor|patch>`，它同步 `VERSION`、三份清单和 `CHANGELOG.md`；提交后打 tag `v<版本号>`。
- 每次提交并更新插件版本后，执行 `python scripts/install_plugin.py` 同步安装到本机 Cursor 和 Codex，不要手工复制。脚本只安装已提交的文件，把符号链接展开为实体文件（Cursor 会拒绝指向插件目录外的链接），把 Owner 装到 Cursor 用户级子代理目录 `~/.cursor/agents/`（所有项目可用，安装副本的清单不再声明 `agents`，避免重复注册），为 Codex 汇总 `skills/`、在安装副本的清单中声明 `skills`，把 `.codex/agents/` 的 Owner 入口装到 `~/.codex/agents/` 并改用插件目录的绝对路径，同时注册本地 marketplace `volvra-local`。安装后 Cursor 执行 Reload Window，Codex 重启。脚本测试用 `python -m unittest discover -s scripts`。
- 新增 Owner 或团队技能目录时，同步更新 Cursor 和 Claude Code 清单里的 `agents`、`skills` 路径。
- 提交前用 `python scripts/plugin_version.py check` 校验一致性，脚本测试用 `python -m unittest discover -s scripts`。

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
