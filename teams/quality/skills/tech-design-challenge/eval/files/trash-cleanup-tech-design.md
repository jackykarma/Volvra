# 回收站自动清理 技术方案

> 版本：v0.3 ｜ 作者：李哲 ｜ 日期：2026/12/18 ｜ 对应 PRD：回收站自动清理 PRD v1.0
> 状态：待评审，计划 12/19 开始编码

## 1. 目标

实现 PRD 4.1–4.4：回收站照片满 30 天自动彻底删除，到期前 3 天提醒，手动清空，删除失败重试。

## 2. 现状

- 回收站照片存放在 `/sdcard/DCIM/.trash/`，MediaStore 中对应记录带 `IS_TRASHED` 标记（Android 11+ 使用系统回收站接口，Android 10 及以下使用自有目录）。
- `trash` 表记录照片 ID、原相册 ID、原路径。目前没有删除时间字段。
- 云同步：`SyncEngine` 监听本地 `MediaDeleted` 事件，收到后调用云端 `DELETE /v2/media/{id}`，把云端副本移入云端回收站，云端回收站 7 天后清空。用户在相册里删除照片时，云端随之删除，这是现有行为。

## 3. 方案

### 3.1 数据

- `trash` 表新增 `deleted_at`（Long，毫秒时间戳，取 `System.currentTimeMillis()`）。
- 数据库版本 12 → 13。迁移时，已有回收站记录的 `deleted_at` 取照片文件的 `lastModified()`，这样可以尽量还原真实删除时间，老照片也能按时清理。

### 3.2 清理任务

- 使用 WorkManager `PeriodicWorkRequest`，周期 24 小时，约束 `requiresCharging=true`、`requiresDeviceIdle=true`。
- 执行逻辑：
  1. 查询 `deleted_at < System.currentTimeMillis() - 30 天` 的记录。
  2. 分批处理，每批 200 条，使用固定大小为 4 的线程池并行删除。
  3. 对每条记录：先删除 `trash` 表记录和 MediaStore 记录，再删除文件；发送 `MediaDeleted` 事件，通知其他模块刷新。
  4. 删除文件失败时打印日志，跳过该条，继续处理。
- 连续 3 天未运行的兜底：在 `Application.onCreate()` 检查上次运行时间，超过 72 小时就在主线程同步执行一次清理。

### 3.3 提醒

- 清理任务执行时，顺便查询 27 天前删除的照片，发送通知。
- 通知权限关闭时，在 SharedPreferences 写入横幅标记，回收站页面读取。

### 3.4 手动清空

- 二次确认后，复用清理任务的删除逻辑，对回收站全部记录执行。

### 3.5 恢复

- 恢复时从 `trash` 表删除记录，移回原路径，MediaStore 取消 `IS_TRASHED`。

## 4. 测试

- 单元测试覆盖查询条件和批处理逻辑。
- 手工测试：修改 `deleted_at` 为 31 天前，手动触发任务。

## 5. 风险

- 线程池大小和批大小需要评估，避免清理大量照片时卡顿。
- WorkManager 在部分厂商设备上可能被延迟，已有兜底。

## 6. 排期

编码 3 天，自测 1 天，12/24 提测。
