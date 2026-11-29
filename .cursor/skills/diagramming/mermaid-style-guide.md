# Mermaid 图表样式规范

所有 Mermaid 图表必须遵循 Material Design 配色方案，确保风格统一、美观。

## 配色调板

| 用途 | 颜色 | 色值 | 场景 |
|------|------|------|------|
| 主色 | Blue 50 | `#E3F2FD` | 主要节点背景 |
| 主色边框 | Blue 700 | `#1976D2` | 主要节点边框 |
| 主色文字 | Blue 800 | `#1565C0` | 主要节点文字 |
| 成功色 | Green 50 | `#E8F5E9` | 成功节点、结束节点 |
| 成功边框 | Green 700 | `#388E3C` | 成功节点边框 |
| 警告色 | Orange 50 | `#FFF3E0` | 外部服务、判断节点 |
| 警告边框 | Orange 700 | `#F57C00` | 警告节点边框 |
| 错误色 | Red 50 | `#FFEBEE` | 错误节点 |
| 错误边框 | Red 700 | `#D32F2F` | 错误节点边框 |
| 提示色 | Amber 50 | `#FFF8E1` | 注释、提示 |
| 提示边框 | Amber 500 | `#FFC107` | 提示边框 |
| 连线色 | BlueGrey 600 | `#546E7A` | 连接线 |
| 文字色 | Grey 900 | `#212121` | 通用文字 |

---

## 通用主题配置

### flowchart / graph / classDiagram

```
%%{init: {'theme': 'base', 'themeVariables': {
  'primaryColor': '#E3F2FD',
  'primaryTextColor': '#1565C0',
  'primaryBorderColor': '#1976D2',
  'lineColor': '#546E7A',
  'secondaryColor': '#E8F5E9',
  'tertiaryColor': '#FFF3E0'
}}}%%
```

### sequenceDiagram

```
%%{init: {'theme': 'base', 'themeVariables': {
  'actorBkg': '#E3F2FD',
  'actorBorder': '#1976D2',
  'actorTextColor': '#1565C0',
  'signalColor': '#1976D2',
  'signalTextColor': '#212121',
  'noteBkgColor': '#FFF8E1',
  'noteBorderColor': '#FFC107'
}}}%%
```

---

## 节点样式速查

在图表末尾添加 `style` 语句设置节点颜色：

```mermaid
style NodeName fill:#E3F2FD,stroke:#1976D2,stroke-width:2px
```

| 节点类型 | fill | stroke | 示例 |
|----------|------|--------|------|
| 主要节点 | `#E3F2FD` | `#1976D2` | 模块、组件 |
| 成功/开始/结束 | `#E8F5E9` | `#388E3C` | Start, End |
| 外部服务/判断 | `#FFF3E0` | `#F57C00` | API, Decision |
| 错误节点 | `#FFEBEE` | `#D32F2F` | Error |
| 警告节点 | `#FFF8E1` | `#FFC107` | Warning |
| 用户/Actor | `#E0F7FA` | `#0097A7` | User |

---

## 完整示例（简版）

### 流程图示例

```mermaid
%%{init: {'theme': 'base', 'themeVariables': { 'primaryColor': '#E3F2FD', 'primaryTextColor': '#212121', 'primaryBorderColor': '#1976D2', 'lineColor': '#546E7A'}}}%%
flowchart TD
    Start([开始]) --> Input[接收输入]
    Input --> Validate{参数校验}
    Validate -->|通过| Process[处理数据]
    Validate -->|失败| Error[返回错误]
    Process --> Output[输出结果]
    Output --> End([结束])
    Error --> EndFail([结束])
    style Start fill:#E8F5E9,stroke:#388E3C
    style End fill:#E8F5E9,stroke:#388E3C
    style EndFail fill:#FFEBEE,stroke:#D32F2F
    style Validate fill:#FFF3E0,stroke:#F57C00
    style Error fill:#FFEBEE,stroke:#D32F2F
```

更复杂的官方示例见 [examples/mermaid/](examples/mermaid/) 与 [examples/PREVIEW.md](examples/PREVIEW.md)。

---

## 使用规范

1. **每个图表必须包含 `%%{init}%%` 配置** — 确保样式一致
2. **流程图必须覆盖所有分支和异常** — 不要遗漏错误路径
3. **时序图使用 alt/else/opt/loop** — 完整展示交互分支
4. **每张时序图下方须有详细文字说明** — 解释协作过程、分支含义
5. **subgraph 使用中文标签** — 便于理解
6. **节点 ID 使用英文，显示文字用中文** — 如 `API["后端服务"]`

可选配色方案见 Verity 仓库 `.cursor/rules/mermaid-color-themes.md`（需要时复制到本 skill 目录）。