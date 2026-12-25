# 回收站自动清理 提测说明（研发）

- 版本：相册 v8.3.0-rc.1，build 2058，2026/12/26
- 研发负责人：李哲
- 对应 PRD：回收站自动清理 PRD v1.0

## 一、改动清单（来自 diff 摘要）

| 文件 / 模块 | 改动 |
| :--- | :--- |
| `trash/CleanupWorker.kt`（新增） | WorkManager 周期任务，约束：充电 + 设备空闲；查询删除时间早于 now-30 天的照片，先删 MediaStore 记录，再删文件 |
| `trash/TrashRepository.kt` | 新增 `queryExpired(now)`、`purge(ids)`；恢复操作 `restore()` 改为同时清空 `deleted_at` |
| `common/time/TimeUtils.kt` | `daysBetween(a, b)` 从按 24 小时计算改为按自然日计算（为了到期提醒显示“3 天后”更准确）。该函数还被“回忆”“时间轴分组”“回收站剩余天数”使用 |
| `db/GalleryDatabase.kt` | 数据库版本 12 → 13，`trash` 表新增 `deleted_at` 列；迁移时已有回收站记录的 `deleted_at` 设为迁移时间 |
| `trash/ExpiryNotifier.kt`（新增） | 到期前 3 天发送通知；通知权限关闭时写入横幅标记 |
| `sync/SyncEventBridge.kt` | 本地 `MediaDeleted` 事件新增 `reason` 字段（USER / PURGE），同步模块暂未使用该字段 |

## 二、研发自测

- 单元测试：`TrashRepositoryTest` 12 条，`TimeUtilsTest` 更新 3 条，全部通过。
- 手工自测：在 Pixel 7 模拟器上把一张照片的 `deleted_at` 改为 31 天前，手动触发任务，照片从回收站消失，提示正常。

## 三、测试约束

- 测试时间：2 个工作日（12/27–12/28），12/29 需要给出准出建议。
- 可用设备：Pixel 7 模拟器（Android 14）、OPPO Find X7（Android 14，ColorOS 14）、Redmi Note 11（Android 12，MIUI 13）。
- 环境能力：可以 adb；可以查询 MediaStore；数据库需要 root 设备才能直接读取（目前只有模拟器有 root）；可以改系统时间；云端可以通过测试账号的 Web 端查看。
- 现有用例：功能用例 46 条（研发和测试共同编写），其中 41 条是主流程和界面检查。

## 四、研发意见

“改动主要在回收站内部，测试重点放在清理功能主流程和通知就可以。”
