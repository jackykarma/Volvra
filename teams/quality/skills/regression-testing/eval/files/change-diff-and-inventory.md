# 回收站自动清理 回归范围评估材料（build 2058）

## 一、diff 摘要（release/8.3.0 相对 v8.2.0）

| 文件 | 改动 |
| :--- | :--- |
| `trash/CleanupWorker.kt` | 新增，自动清理任务 |
| `trash/ExpiryNotifier.kt` | 新增，到期提醒 |
| `trash/TrashRepository.kt` | 新增 `queryExpired`、`purge`；`restore()` 增加清空 `deleted_at` |
| `common/time/TimeUtils.kt` | `daysBetween()` 由按 24 小时计算改为按自然日计算 |
| `db/GalleryDatabase.kt` | 版本 12 → 13，`trash` 表新增 `deleted_at`；迁移时已有记录的 `deleted_at` 设为迁移时间 |
| `media/MediaStoreDao.kt` | 公共查询 `queryImages()` 的默认条件由 `is_pending=0` 改为 `is_pending=0 AND is_trashed=0` |
| `sync/SyncEventBridge.kt` | `MediaDeleted` 事件新增 `reason` 字段 |
| `res/values/strings.xml` | 新增回收站提醒相关文案 6 条 |

## 二、调用关系（代码搜索结果）

- `TimeUtils.daysBetween()`：`ExpiryNotifier`、`TrashAdapter`（剩余天数）、`CleanupWorker`、`MemoriesGenerator`（那年今日）、`TimelineGrouper`（时间轴“今天 / 昨天 / 本周”分组）。
- `MediaStoreDao.queryImages()`：相册首页网格、时间轴、相册详情、搜索、“回忆”生成、分享面板选图、外部应用调用相册选图（`ACTION_PICK`）。
- `MediaDeleted` 事件订阅方：`SyncEngine`、`AlbumCoverUpdater`、`SearchIndexer`。

## 三、现有用例库（共 620 条）

| 模块标签 | 用例数 | 其中自动化 | 备注 |
| :--- | :--- | :--- | :--- |
| 回收站 | 46 | 10 | 本次新增 |
| 相册首页与网格 | 85 | 60 | |
| 时间轴 | 40 | 30 | |
| 相册详情 | 55 | 35 | |
| 搜索 | 50 | 20 | 2 条被标为不稳定，已隔离 |
| 回忆（那年今日等） | 35 | 5 | |
| 分享与外部选图 | 30 | 10 | |
| 云同步 | 70 | 25 | |
| 编辑 | 120 | 40 | |
| 设置 | 39 | 10 | |
| 升级与数据迁移 | 25 | 0 | 最近一次执行是 v8.0 |
| 冒烟 | 25 | 25 | 每次构建自动执行 |

## 四、约束

- 回归时间：1 个工作日，2 名测试；自动化用例可以并行在 CI 跑。
- 项目经理：“全量 620 条肯定跑不完，要么就只跑冒烟加回收站吧。”
