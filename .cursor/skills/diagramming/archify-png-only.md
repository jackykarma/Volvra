# Archify → 仅超高清 PNG

上游：[tt-a1i/archify](https://github.com/tt-a1i/archify)。本仓 **diagramming** 对 Archify 的交付合同覆盖上游 skill 中「保留 HTML / 侧车 JSON」的默认习惯。

## 仓库里允许留下什么

| 允许 | 禁止入库 |
| --- | --- |
| `docs/diagrams/<stem>.png`（唯一正式产物） | `.html`、`.json`、`.svg`、`.mmd`（Archify 管线产生时） |
| | `candidate.json`、`*.delivery*.json`、`*.finalize*.json`、`browser-check.json` |
| | `.archify/` 工作目录、`visual-check` 截图、contact sheet |

`candidate` 与 `finalize` 仍须在本地跑通以通过 Archify 校验；完成后 **只复制 PNG 到 `docs/diagrams/`，其余一律删除**（含 OS 临时目录下的工件）。

## 安装 Archify 技能

```bash
npx -y skills@latest add https://github.com/tt-a1i/archify --skill archify --agent cursor --copy --yes
```

技能路径：`.agents/skills/archify/` 或 `.cursor/skills/archify/`。绘图时读其 schema / `finalize` / 修复指引，但 **不要** 把 HTML 当作交付物提交。

## 标准流水线

1. **工作区**：仅在临时目录编排，例如 `%TEMP%/archify-<slug>/` 或仓库外路径；勿在 `docs/diagrams/` 写 `candidate.json` / `.html`。
2. **创作**：按 Archify 技能写完整 `candidate.json`，`meta.quality_profile` 默认 `showcase`。
3. **校验交付（临时 HTML）**：

```bash
node .agents/skills/archify/bin/archify.mjs finalize <type> <tmpdir>/candidate.json <tmpdir>/<slug>.html --quality showcase --json
```

4. **导出超高清 PNG**（默认 `deviceScaleFactor=3`，印刷级可用 `--scale 4`）：

```bash
node .cursor/skills/diagramming/scripts/archify-export-hd-png.mjs <tmpdir>/<slug>.html docs/diagrams/<stem>.png --scale 3
```

需本机 Chrome；可设 `CHROME_PATH` 或 `--chrome "C:/.../chrome.exe"`。依赖 `puppeteer`（可与 `@mermaid-js/mermaid-cli` 捆绑安装）。

5. **清理**：删除整个 `<tmpdir>/`（含 html、json、delivery 侧车、visual-check 残留）。确认 `git status` 无上述禁入文件。
6. **文档引用**：`![说明](diagrams/<stem>.png)`。

## 与上游技能的冲突

- 上游建议 `.archify/<type>-<slug>-<timestamp>/` 留档：本仓 **不保留**，会话结束即删。
- 上游 `visual-check` / browser 证据 PNG：**不提交**；仅当 `finalize` 失败时本地诊断，通过后删。
- 需要改图时：在临时区重建 candidate → finalize → 再导出覆盖同名 PNG。