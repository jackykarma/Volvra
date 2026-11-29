---
name: diagramming
description: 为架构、流程、时序、类图、ER 等需求选型并产出图表。Archify 基于 https://github.com/tt-a1i/archify，仓库内只交付超高清 PNG；另支持 draw.io（.drawio）、Mermaid（.mmd/内嵌）。在用户提到画图、架构图、流程图、时序图、类图、diagram、drawio、mermaid、archify，或需要把设计可视化时使用。
---

# 绘图（三引擎）

在动手画之前先对齐：**图要表达什么**、**谁来看**、**产物长什么样**（仓库里的文件 vs 仅聊天里展示）。

## 1. 选定引擎

用户已指定引擎则直接采用；否则按下表推荐一种，并用一句话说明理由。若两种都合理且后果不同（例如是否要入库、是否要手调），用 AskQuestion 让用户选。

| 引擎 | 适合 | 典型产物 | 不适合 |
| --- | --- | --- | --- |
| **archify** | 正式、高保真架构/流程/时序/类图/ERD；要像素级清晰度 | **仅** `docs/diagrams/<stem>.png`（超高清） | 未装 Archify、须在 draw.io 里改图 |
| **drawio** | 团队惯用 diagrams.net、会后要在 GUI 里改线型/图标 | `docs/diagrams/<stem>.drawio`；文档预览用同级 **`.png`**（桌面版 CLI 或脚本导出） | 未装 draw.io 且不能手动画图、纯 CI 无头环境未配 xvfb |
| **mermaid** | 设计说明写在 `.md` 里、diff 友好、结构简单 | `docs/diagrams/<stem>.mmd` 或文档内 ` ```mermaid ` 块 | 复杂版式、像素级排版 |

**默认倾向（未说明时）**：文档/README 用 **mermaid**；要与非研发共改图用 **drawio**；对外演示或高保真架构图用 **archify**。

## 2. 共通步骤

1. 确认图类型（架构 / 流程 / 时序 / 类 / ER / 状态机 / 其它）与范围（模块、边界、主路径）。
2. 约定输出路径与 stem（默认 `docs/diagrams/<主题>-<类型>`；用户或项目已有 `diagrams/` 目录则遵循项目）。
3. 产出后：在相关 `README` 或设计文档用相对路径引用；说明如何打开/预览。
4. 不要混用同一 stem 的多种格式冒充同一「正式图」；换引擎则新 stem 或在文档中写明主源文件。

## 3. Archify 路径（PNG-only）

**源仓库**：[tt-a1i/archify](https://github.com/tt-a1i/archify)。流程细节见 [archify-png-only.md](archify-png-only.md)。

1. 读 **`.agents/skills/archify/SKILL.md`** 或 **`.cursor/skills/archify/SKILL.md`** 做 schema / `finalize` / 修复；**本仓交付合同**以本节为准，不把 HTML/JSON 提交进 Git。
2. 未安装时：

```bash
npx -y skills@latest add https://github.com/tt-a1i/archify --skill archify --agent cursor --copy --yes
```

3. **唯一入库产物**：`docs/diagrams/<stem>.png`（经 [scripts/archify-export-hd-png.mjs](scripts/archify-export-hd-png.mjs) 导出，默认 `--scale 3`，超清用 `4`）。
4. **禁止入库**：`.html`、`.json`、`.svg`、`candidate.json`、delivery/finalize/browser-check 侧车、`.archify/` 工作目录及一切临时截图。
5. `candidate` 与 `finalize` 只在 **OS 临时目录** 完成；PNG 落盘后立即 **删除整个临时目录**。

## 4. draw.io 路径

1. 编写合法 **mxGraphModel** 的 `.drawio`（优先未压缩便于 diff）。模板见 [drawio-reference.md](drawio-reference.md)。
2. 节点命名与代码/文档术语一致；关键边标注协议或条件。
3. **可输出 PNG**：draw.io 不是只能交源文件。推荐 **源文件 + PNG 同 stem**（如 `foo.drawio` + `foo.png`），Markdown 用 `![说明](diagrams/foo.png)`，并保留 `.drawio` 供手改。
4. **自动导出（本机已装 draw.io Desktop）**：

```powershell
.cursor/skills/diagramming/scripts/drawio-export-png.ps1 -DrawioPath docs/diagrams/<stem>.drawio -Scale 2
```

未安装：`winget install JGraph.Draw`，或等价安装 [drawio-desktop](https://github.com/jgraph/drawio-desktop/releases)。导出后 **必须检查 PNG 存在且非空**（Electron 偶发先退出、文件未写完）。
5. **等价 CLI**（路径因安装位置而异）：

```text
draw.io --export --format png --scale 2 --border 20 --output docs/diagrams/<stem>.png docs/diagrams/<stem>.drawio
```

6. **无桌面版时**：用 VS Code Draw.io / [diagrams.net](https://app.diagrams.net) 打开源文件 → **File → Export as → PNG**（可设缩放 200%）；或由 Agent 说明步骤，**禁止伪造 PNG 二进制**。
7. Linux CI 需 `xvfb-run` + `--no-sandbox`（见 drawio-reference）；Windows 开发机一般直接运行即可。

## 5. Mermaid 路径

1. **配色**：严格遵循 [mermaid-style-guide.md](mermaid-style-guide.md)（`%%{init}%%` + `style` 表）；禁止省略 init。
2. 图种见 [mermaid-reference.md](mermaid-reference.md)；复杂样例见 [examples/PREVIEW.md](examples/PREVIEW.md) 与 `examples/mermaid/*.mmd`。
3. 优先独立 `.mmd` 文件，再在 Markdown 中嵌入或链接；流程图覆盖异常分支，时序图使用 `alt/else` 并附文字说明。
4. 节点 ID 英文，显示文案中文；避免过深嵌套导致渲染失败。

## 6. 输出清单（回复用户时）

简要列出：

- 选用的引擎及原因（若未让用户选）
- 新增/更新的文件路径
- 如何预览或编辑（浏览器路径、draw.io、mermaid 预览）

## 延伸阅读

- **示例预览**：[examples/PREVIEW.md](examples/PREVIEW.md)（Archify PNG / Mermaid / draw.io）
- Mermaid 配色规范：[mermaid-style-guide.md](mermaid-style-guide.md)
- Archify 仅 PNG：[archify-png-only.md](archify-png-only.md)
- draw.io 文件骨架：[drawio-reference.md](drawio-reference.md)
- Mermaid 图种速查：[mermaid-reference.md](mermaid-reference.md)