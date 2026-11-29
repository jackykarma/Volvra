# 绘图示例预览

在 Cursor / VS Code 中打开本文件并 **Markdown 预览**，可查看 Mermaid 与 Archify PNG。draw.io 源文件用 Draw.io Integration 打开。

## Archify（超高清 PNG，本目录 `archify/`）

来源 [tt-a1i/archify](https://github.com/tt-a1i/archify) 官方 showcase 样例经 `finalize` + HD 导出，**仅 PNG 入库**。

### 多层部署架构

![Archify 多层架构](archify/example-layered-architecture.png)

### 类图

![Archify 类图](archify/example-class-model.png)

### 时序图

![Archify 时序](archify/example-sequence-cache.png)

### 流程图

![Archify 流程](archify/example-workflow-flow.png)

---

## Mermaid（Material 配色，源文件 `mermaid/*.mmd`）

规范见 [../mermaid-style-guide.md](../mermaid-style-guide.md)。

### 多层架构（复杂 subgraph）

```mermaid
%%{init: {'theme': 'base', 'themeVariables': { 'primaryColor': '#E3F2FD', 'primaryTextColor': '#1565C0', 'primaryBorderColor': '#1976D2', 'lineColor': '#546E7A', 'secondaryColor': '#E8F5E9', 'tertiaryColor': '#FFF3E0'}}}%%
flowchart TB
    subgraph Client["客户端层"]
        direction LR
        App["Volvra App"]
        Widget["桌面小组件"]
        Wear["穿戴扩展"]
    end
    subgraph Presentation["表示层"]
        Nav["Navigation Compose"]
        VM["ViewModel"]
        UiState["UiState / Event"]
    end
    subgraph Domain["领域层"]
        UC1["SyncMediaUseCase"]
        UC2["ResolveConflictUseCase"]
        Policy["同步策略引擎"]
    end
    subgraph Data["数据层"]
        Repo["MediaRepository"]
        Local["Room + DataStore"]
        Remote["Cloud API Client"]
    end
    subgraph External["外部服务"]
        CDN["对象存储 CDN"]
        IdP["身份提供方 OAuth"]
    end
    App --> Nav --> VM --> UC1
    UC1 --> Policy
    UC1 --> Repo
    Repo --> Local
    Repo --> Remote
    Remote --> CDN
    Remote --> IdP
    style Client fill:#E0F7FA,stroke:#0097A7,stroke-width:2px
    style Presentation fill:#E3F2FD,stroke:#1976D2,stroke-width:2px
    style Domain fill:#E8F5E9,stroke:#388E3C,stroke-width:2px
    style Data fill:#FFF3E0,stroke:#F57C00,stroke-width:2px
    style External fill:#FFF8E1,stroke:#FFC107,stroke-width:2px
```

完整版（含平台层与更多边）：[mermaid/example-layered-architecture.mmd](mermaid/example-layered-architecture.mmd)

### 类图

源文件：[mermaid/example-class-model.mmd](mermaid/example-class-model.mmd)

```mermaid
%%{init: {'theme': 'base', 'themeVariables': { 'primaryColor': '#E3F2FD', 'primaryTextColor': '#1565C0', 'primaryBorderColor': '#1976D2', 'lineColor': '#546E7A'}}}%%
classDiagram
    direction TB
    class MediaItem {
        +id: String
        +uri: Uri
        +mimeType: String
        +syncState: SyncState
    }
    class SyncState {
        <<enumeration>>
        LOCAL_ONLY
        PENDING_UPLOAD
        SYNCED
        CONFLICT
    }
    class IMediaRepository {
        <<interface>>
        +observeLibrary() Flow
        +enqueueSync(batch) Result
        +resolveConflict(id, strategy) Result
    }
    class MediaRepositoryImpl {
        -local: MediaLocalDataSource
        -remote: MediaRemoteDataSource
        +observeLibrary() Flow
        +enqueueSync(batch) Result
    }
    class MediaLocalDataSource {
        +dao: MediaDao
        +getPaged() PagingSource
    }
    class MediaRemoteDataSource {
        -api: VolvraApi
        +pullDelta(cursor) DeltaPage
        +pushChunk(chunk) UploadReceipt
    }
    class SyncCoordinator {
        -workManager: WorkManager
        +schedulePeriodic()
    }
    class ConflictStrategy {
        <<interface>>
        +apply(local, remote) MediaItem
    }
    IMediaRepository <|.. MediaRepositoryImpl
    MediaRepositoryImpl --> MediaLocalDataSource
    MediaRepositoryImpl --> MediaRemoteDataSource
    MediaRepositoryImpl --> SyncCoordinator
    MediaRepositoryImpl ..> ConflictStrategy
    MediaItem --> SyncState
```

### 时序图

源文件：[mermaid/example-sequence-sync.mmd](mermaid/example-sequence-sync.mmd)

```mermaid
%%{init: {'theme': 'base', 'themeVariables': { 'actorBkg': '#E3F2FD', 'actorBorder': '#1976D2', 'actorTextColor': '#1565C0', 'signalColor': '#1976D2', 'signalTextColor': '#212121', 'noteBkgColor': '#FFF8E1', 'noteBorderColor': '#FFC107'}}}%%
sequenceDiagram
    autonumber
    actor User as 用户
    participant UI as MainViewModel
    participant UC as SyncMediaUseCase
    participant Repo as MediaRepository
    participant Local as Room
    participant WM as WorkManager
    participant API as Cloud API
    User->>UI: 下拉刷新
    UI->>UC: execute(force=true)
    UC->>Repo: enqueueSync(batch)
    alt 本地无待传
        Repo->>Local: queryPending()
        Local-->>Repo: empty
        Repo->>API: pullDelta(cursor)
        API-->>Repo: delta
        Repo-->>UC: Success
        UC-->>UI: UpdateState
        UI-->>User: 展示最新库
    else 有待上传
        Repo->>WM: enqueue(UploadWorker)
        WM->>Repo: doWork()
        Repo->>API: pushChunk(chunk)
        API-->>Repo: receipt / 错误
    else 冲突
        Repo->>Local: detectConflict()
        Repo-->>UC: Conflict(ids)
        UI-->>User: 选择策略
    end
```

协作说明：手动刷新与后台 WorkManager 共用 `MediaRepository`；`alt` 覆盖拉取、上传失败与冲突三条路径。

### 流程图

源文件：[mermaid/example-workflow-ingest.mmd](mermaid/example-workflow-ingest.mmd)

```mermaid
%%{init: {'theme': 'base', 'themeVariables': { 'primaryColor': '#E3F2FD', 'primaryTextColor': '#212121', 'primaryBorderColor': '#1976D2', 'lineColor': '#546E7A'}}}%%
flowchart TD
    Start([用户选择导入]) --> Picker[SAF / PhotoPicker]
    Picker --> Perm{存储权限?}
    Perm -->|拒绝| PermEducate[引导设置页]
    PermEducate --> EndFail([结束])
    Perm -->|授予| ReadMeta[读取 EXIF]
    ReadMeta --> Validate{格式支持?}
    Validate -->|否| Unsupported[提示不支持]
    Unsupported --> EndFail
    Validate -->|是| Dedupe{哈希已存在?}
    Dedupe -->|否| Thumbnail[生成缩略图]
    Thumbnail --> Persist[写入 Room]
    Persist --> Schedule{云同步?}
    Schedule -->|是| Upload[分片上传]
    Upload --> EndOk([完成])
    Dedupe -->|是| EndOk
    Schedule -->|否| EndOk
    style Start fill:#E8F5E9,stroke:#388E3C
    style EndOk fill:#E8F5E9,stroke:#388E3C
    style EndFail fill:#FFEBEE,stroke:#D32F2F
    style Perm fill:#FFF3E0,stroke:#F57C00
    style Validate fill:#FFF3E0,stroke:#F57C00
```

完整分支（回滚、网络退避等）见源 `.mmd` 文件。

---

## draw.io（源文件 + 可导出 PNG）

| 示例 | 文件 |
| --- | --- |
| 多层泳道架构 | [drawio/example-layered-architecture.drawio](drawio/example-layered-architecture.drawio) |

用 Draw.io 插件或桌面版打开；导出 PNG：

```powershell
.cursor/skills/diagramming/scripts/drawio-export-png.ps1 `
  -DrawioPath .cursor/skills/diagramming/examples/drawio/example-layered-architecture.drawio `
  -Output .cursor/skills/diagramming/examples/drawio/example-layered-architecture.png `
  -Scale 2
```

若已生成 PNG，预览：

![draw.io 多层架构示例](drawio/example-layered-architecture.png)

配色：主色 `#E3F2FD` / `#1976D2`，领域 `#E8F5E9`，数据 `#FFF3E0`，外部 `#FFF8E1`，连线 `#546E7A`。