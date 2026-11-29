# draw.io 参考

## 最小 mxfile（未压缩，便于 Git diff）

保存为 `docs/diagrams/example-architecture.drawio`：

```xml
<mxfile host="app.diagrams.net" modified="2026-01-01T00:00:00.000Z" agent="Cursor" version="22.1.0">
  <diagram id="page1" name="Page-1">
    <mxGraphModel dx="1200" dy="800" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1169" pageHeight="827" math="0" shadow="0">
      <root>
        <mxCell id="0"/>
        <mxCell id="1" parent="0"/>
        <mxCell id="2" value="Client" style="rounded=1;whiteSpace=wrap;html=1;" vertex="1" parent="1">
          <mxGeometry x="80" y="120" width="120" height="60" as="geometry"/>
        </mxCell>
        <mxCell id="3" value="Service" style="rounded=1;whiteSpace=wrap;html=1;" vertex="1" parent="1">
          <mxGeometry x="320" y="120" width="120" height="60" as="geometry"/>
        </mxCell>
        <mxCell id="4" value="" style="endArrow=classic;html=1;" edge="1" parent="1" source="2" target="3">
          <mxGeometry relative="1" as="geometry"/>
        </mxCell>
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
```

## 约定

- 每个可见实体一个 `mxCell`（`vertex="1"`）；连线 `edge="1"`，`source` / `target` 指向顶点 id。
- `value` 为显示文本；样式字符串保持 diagrams.net 默认可读即可，勿手写过长 style。
- 多页：多个 `<diagram name="...">`；默认单页即可。
- 图标库：可用 `shape=image;html=1;image=...` 或内置 `shape=mxgraph.*`；优先简单矩形+文字，避免依赖外部图片 URL 失效。

## 导出 PNG

| 场景 | 做法 |
| --- | --- |
| Windows（推荐） | `scripts/drawio-export-png.ps1 -DrawioPath ...drawio -Scale 2`（需 draw.io Desktop） |
| 通用 CLI | `draw.io -x -f png --scale 2 --border 20 -o out.png in.drawio` |
| 无 CLI | diagrams.net / VS Code 插件：**Export as PNG**，缩放 200% 接近高清 |
| 文档引用 | `![架构](diagrams/foo.png)`，附链接 `[编辑源文件](diagrams/foo.drawio)` |

超清：PNG 用 `--scale 2` 或 `3`；页面很大时可加 `--crop` 减少白边。导出后核对文件大小，勿信任仅看退出码。

## 与 Markdown 链接

```markdown
![Volvra 架构](diagrams/example-architecture.png)

源文件（可编辑）：[example-architecture.drawio](diagrams/example-architecture.drawio)
```