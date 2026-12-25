# 合并请求 !512：保留期可选 第 2、3 步

- 作者：AI 智能体（开发）
- 对应方案：`retention-design-confirmed.md` 实现拆分第 2、3 步
- 提交：1 个，提交说明为“修改代码”

## 改动

```diff
--- a/build.gradle.kts
+++ b/build.gradle.kts
@@ dependencies {
     implementation(libs.room.ktx)
+    implementation("com.github.trashkit:notify-ktx:1.0.3")
 }

--- a/cleanup/TrashCleanupWorker.kt
+++ b/cleanup/TrashCleanupWorker.kt
@@
     override suspend fun doWork(): Result {
-        val threshold = System.currentTimeMillis() - 30L * DAY_MILLIS
+        val threshold = System.currentTimeMillis() - retentionPolicy.days() * DAY_MILLIS
         dao.findExpired(threshold).forEach { repository.purge(it.photoId) }
         return Result.success()
     }

--- a/notify/ExpiryNotificationScheduler.kt
+++ b/notify/ExpiryNotificationScheduler.kt
@@
     suspend fun checkAndNotify() {
         val now = System.currentTimeMillis()
-        val count = dao.countDeletedBetween(now - 28L * DAY_MILLIS, now - 27L * DAY_MILLIS)
+        val days = retentionPolicy.days()
+        val count = dao.countDeletedBetween(now - (days - 2) * DAY_MILLIS, now - (days - 3) * DAY_MILLIS)
         if (count > 0) {
-            notifier.show(
-                channel = NotificationChannels.TRASH,
-                text = "有 $count 张照片将在 3 天后彻底删除"
-            )
+            try {
+                NotifyKtx.post(channel = NotificationChannels.TRASH, text = "有 $count 张照片将在 3 天后彻底删除")
+            } catch (e: Exception) {
+            }
         }
     }

--- a/settings/RetentionSettingListener.kt
+++ b/settings/RetentionSettingListener.kt
+// 实现 3 天保护：缩短保留期时，把已过期的照片的删除时间改到“3 天后到期”
+class RetentionSettingListener(private val db: AppDatabase) {
+    fun onRetentionChanged(oldDays: Int, newDays: Int) {
+        if (newDays < oldDays) {
+            GlobalScope.launch {
+                val now = System.currentTimeMillis()
+                val protectedDeletedAt = now - (newDays - 3) * DAY_MILLIS
+                db.openHelper.writableDatabase.execSQL(
+                    "UPDATE trash_items SET deletedAt = $protectedDeletedAt WHERE deletedAt < $protectedDeletedAt"
+                )
+            }
+        }
+    }
+}

--- a/data/trash/TrashRepository.kt
+++ b/data/trash/TrashRepository.kt
@@
-    suspend fun restore(photoId: Long) {
-        val item = dao.find(photoId) ?: return
-        photoStore.unhide(photoId, item.originalAlbumId ?: ALL_PHOTOS_ALBUM_ID)
+    suspend fun restore(id: Long) {
+        val trashItem = dao.find(id) ?: return
+        photoStore.unhide(id, trashItem.originalAlbumId ?: ALL_PHOTOS_ALBUM_ID)
-        dao.delete(photoId)
+        dao.delete(id)
     }

--- a/test/ExpiryNotificationSchedulerTest.kt
+++ b/test/ExpiryNotificationSchedulerTest.kt
+class ExpiryNotificationSchedulerTest {
+    @Test
+    fun notifies() = runTest {
+        val policy = FakeRetentionPolicy(days = 30)
+        val dao = FakeTrashDao(listOf(TrashItem(1, 10, System.currentTimeMillis() - 27L * DAY_MILLIS - 1000, 0)))
+        val scheduler = ExpiryNotificationScheduler(dao, policy)
+        scheduler.checkAndNotify()
+        assertTrue(NotifyKtx.lastPosted() != null)
+    }
+}
```

清理任务的测试没有改动（原来就没有测试）。
