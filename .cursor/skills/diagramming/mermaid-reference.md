# Mermaid 速查

**配色与 init 块**：所有图表必须遵循 [mermaid-style-guide.md](mermaid-style-guide.md)（Material Design，自 Verity 规范复制）。

| 意图 | 关键字 | 备注 |
| --- | --- | --- |
| 流程 / 分支 | `flowchart TD` 或 `LR` | 子图 `subgraph id [标题]` |
| 调用顺序 | `sequenceDiagram` | `participant` 别名宜短 |
| 类型关系 | `classDiagram` | `<<interface>>` 等 stereotype |
| 状态机 | `stateDiagram-v2` | 避免与旧 `stateDiagram` 混用 |
| 表关系 | `erDiagram` | Cardinality：`||--o{` 等 |
| 旅程 / 甘特 | `journey` / `gantt` | 少用，优先 flowchart |

## 流程图示例

```mermaid
flowchart TD
  A[开始] --> B{条件?}
  B -->|是| C[处理]
  B -->|否| D[结束]
  C --> D
```

## 时序图示例

```mermaid
sequenceDiagram
  participant U as 用户
  participant A as App
  U->>A: 请求
  A-->>U: 响应
```

## 类图示例

```mermaid
classDiagram
  class Repository {
    +load()
  }
  class DataSource
  Repository --> DataSource
```

## 写作注意

- 第一行必须是图类型声明；注释用 `%%`。
- 特殊字符出现在标签内时用引号：`A["步骤 (1)"]`。
- 单文件超过 ~80 行考虑拆图或改 draw.io / Archify。