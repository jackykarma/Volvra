---
name: doc-diagrams
description: Route diagram creation by output format. Use whenever creating architecture, workflow, sequence, data-flow, state, ERD, or similar diagrams for Markdown documents or HTML documents. Uses archify for Markdown diagrams and native HTML/SVG drawing (never archify) for HTML documents.
---

# 文档画图路由（doc-diagrams）

根据最终交付格式决定画图方式：Markdown 文档用 `archify`，HTML 文档直接用 HTML 原生能力绘图，不使用 `archify`。

## 决策规则

1. **输出 Markdown 文档中的图** → 使用 `archify`
2. **输出 HTML 文档中的图** → **禁止使用 `archify`**，直接在 HTML 中绘制

---

## 场景一：Markdown 文档中的图（使用 archify）

不要手写 ASCII 图，也不要直接写 Mermaid 代码块。

1. 先读取 `skills/archify/SKILL.md` 并遵循其规范。
2. 产物统一保存到 `docs/diagrams/<diagram-slug>/`：
   - `candidate.json`（源数据；改图时直接修改此文件后重新生成，不另建目录）
   - `<diagram-slug>.html`（交互版）
   - `<diagram-slug>.svg`（静态版）
3. 生成与导出命令：
   ```bash
   node skills/archify/bin/archify.mjs finalize <type> docs/diagrams/<diagram-slug>/candidate.json docs/diagrams/<diagram-slug>/<diagram-slug>.html
   node skills/archify/bin/export-svg.mjs docs/diagrams/<diagram-slug>/<diagram-slug>.html docs/diagrams/<diagram-slug>/<diagram-slug>.svg light
   ```
4. 在 Markdown 中嵌入 SVG，并在图下附交互版相对路径链接：
   ```markdown
   ![五层架构总览](../diagrams/layers-overview/layers-overview.svg)

   [查看交互版](../diagrams/layers-overview/layers-overview.html)
   ```
5. 图中标签使用简体中文；图的说明文字经 `skills/humanizer-zh/SKILL.md` 润色。

---

## 场景二：HTML 文档中的图（HTML 自行绘图，不用 archify）

输出独立 HTML 页面、演示页、报告页或交互原型时，**不要调用 `archify`**，也不要嵌入 `archify` 导出的静态图。

直接在 HTML 中绘制，按图形类型选择原生实现：

- **架构图、流程图、分层图、关系图**：使用内联 `<svg>` 或语义化 HTML + CSS Grid/Flex 布局，保证与页面配色、字体、响应式布局统一。
- **数据图表、时间线、动态交互图**：使用内联 `<svg>`、`<canvas>` 或轻量前端图表逻辑，直接响应页面主题与交互事件。
- **视觉与排版**：需要提升页面整体视觉质量时，可配合读取 `skills/frontend-design/SKILL.md`。
- **中文与清晰度**：图中标签使用简体中文，确保文字不重叠、容器自适应视口宽度。
