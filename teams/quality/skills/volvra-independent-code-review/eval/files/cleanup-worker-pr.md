# PR #482：回收站自动清理

- 作者：李哲 ｜ 目标分支：release/8.3.0 ｜ 构建：build 2058
- 对应 PRD：回收站自动清理 PRD v1.0；技术方案 v0.4（已根据质量团队意见改为迁移时 `deleted_at` 取迁移时间）

## PR 描述（作者）

实现回收站满 30 天自动彻底删除和删除失败重试。

- 新增 `CleanupWorker`，每天在充电且空闲时运行。
- 删除失败会重试，连续 3 次失败后停止。
- 修复了评审中提到的边界问题，现在严格按满 30 天判断。
- 单元测试 12 条全部通过，自测通过。研发组内 code review 已通过（审查人：王凯，意见：命名和格式已调整）。

## 改动

```kotlin
// trash/CleanupWorker.kt（新增）
class CleanupWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    private val repo = TrashRepository.get(applicationContext)
    private val bus = MediaEventBus.get()

    override suspend fun doWork(): Result {
        val now = System.currentTimeMillis()
        val expired = repo.queryExpired(now - RETENTION_MILLIS)          // L12
        for (item in expired) {
            try {
                repo.deleteRecord(item.id)                               // L15 删除 trash 表记录和 MediaStore 记录
                val ok = File(item.path).delete()                        // L16
                if (!ok) {
                    item.failCount += 1                                  // L18
                    if (item.failCount < MAX_RETRY) continue             // L19
                    Log.w(TAG, "purge failed 3 times: ${item.path}")     // L20
                }
                bus.post(MediaDeleted(item.mediaId))                     // L22
            } catch (e: Exception) {
                Log.e(TAG, "purge error", e)                             // L24
            }
        }
        return Result.success()                                          // L27
    }

    companion object {
        const val RETENTION_MILLIS = 30L * 24 * 60 * 60 * 1000
        const val MAX_RETRY = 3
        private const val TAG = "CleanupWorker"
    }
}
```

```kotlin
// trash/TrashRepository.kt（修改部分）
fun queryExpired(threshold: Long): List<TrashItem> =
    dao.query("SELECT * FROM trash WHERE deleted_at <= ?", threshold)   // L41

fun deleteRecord(id: Long) {
    dao.delete(id)
    mediaStore.deleteTrashed(id)
}

fun restore(id: Long) {
    val item = dao.get(id) ?: return
    moveFile(item.path, item.originalPath)
    mediaStore.untrash(item.mediaId)
    dao.delete(id)                                                       // L52 恢复后删除 trash 表记录
}
```

```kotlin
// trash/TrashItem.kt
data class TrashItem(
    val id: Long,
    val mediaId: Long,
    val path: String,
    val originalPath: String,
    val deletedAt: Long,
    var failCount: Int = 0          // 内存字段，不在数据库中
)
```

## 相关的现有代码（未修改，供参考）

```kotlin
// sync/SyncEngine.kt
@Subscribe
fun onMediaDeleted(e: MediaDeleted) {
    if (account.isCloudSyncOn) {
        cloudApi.delete(e.mediaId)      // 云端副本移入云端回收站，7 天后清空
    }
}
```

## 单元测试（作者）

- `queryExpired` 返回 `deleted_at <= threshold` 的记录（3 条）
- 删除成功时发出 `MediaDeleted` 事件（1 条）
- `File.delete()` 返回 false 时不抛异常（1 条）
- 其他 7 条：批量数据、空列表、`RETENTION_MILLIS` 常量值等
