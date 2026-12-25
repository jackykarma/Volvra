# 相册回收站模块代码摘录

> 评测用材料。摘自 Android 相册应用，Kotlin，数据库为 Room（当前版本 12）。只摘录与回收站相关的部分。

## 1. 数据层

```kotlin
// data/trash/TrashItem.kt
@Entity(tableName = "trash_items")
data class TrashItem(
    @PrimaryKey val photoId: Long,
    val originalAlbumId: Long?,
    val deletedAt: Long,   // 删除时间
    val source: Int        // 0 = 本机删除，1 = 云端同步删除
)

// data/trash/TrashDao.kt
@Dao
interface TrashDao {
    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(item: TrashItem)

    @Query("SELECT * FROM trash_items WHERE photoId = :photoId")
    suspend fun find(photoId: Long): TrashItem?

    @Query("SELECT * FROM trash_items ORDER BY deletedAt DESC")
    fun observeAll(): Flow<List<TrashItem>>

    @Query("SELECT * FROM trash_items WHERE deletedAt < :threshold")
    suspend fun findExpired(threshold: Long): List<TrashItem>

    @Query("SELECT COUNT(*) FROM trash_items WHERE deletedAt BETWEEN :from AND :to")
    suspend fun countDeletedBetween(from: Long, to: Long): Int

    @Query("DELETE FROM trash_items WHERE photoId = :photoId")
    suspend fun delete(photoId: Long)
}

// data/trash/TrashRepository.kt
class TrashRepository(
    private val dao: TrashDao,
    private val photoStore: PhotoStore,
    private val clock: Clock
) {
    suspend fun moveToTrash(photo: Photo) {
        photoStore.hide(photo.id)
        dao.insert(TrashItem(photo.id, photo.albumId, clock.millis(), source = 0))
    }

    suspend fun restore(photoId: Long) {
        val item = dao.find(photoId) ?: return
        photoStore.unhide(photoId, item.originalAlbumId ?: ALL_PHOTOS_ALBUM_ID)
        dao.delete(photoId)
    }

    suspend fun purge(photoId: Long) {
        photoStore.deleteFile(photoId)
        dao.delete(photoId)
    }
}
```

## 2. 云同步

```kotlin
// sync/CloudSyncHandler.kt
class CloudSyncHandler(
    private val dao: TrashDao,
    private val photoStore: PhotoStore
) {
    // 其他设备删除了照片，云端下发删除事件
    suspend fun onRemoteDelete(event: RemoteDeleteEvent) {
        photoStore.hide(event.photoId)
        dao.insert(TrashItem(event.photoId, event.albumId, event.deletedTime, source = 1))
    }
}

// sync/RemoteDeleteEvent.kt
data class RemoteDeleteEvent(
    val photoId: Long,
    val albumId: Long?,
    val deletedTime: Long  // 服务端下发的 Unix 时间戳，单位：秒
)
```

## 3. 定时清理与提醒

```kotlin
// cleanup/TrashCleanupWorker.kt
// 由 WorkScheduler 每天调度一次（PeriodicWorkRequest，24 小时）
class TrashCleanupWorker(
    context: Context,
    params: WorkerParameters,
    private val dao: TrashDao,
    private val repository: TrashRepository
) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        val threshold = System.currentTimeMillis() - 30L * DAY_MILLIS
        dao.findExpired(threshold).forEach { repository.purge(it.photoId) }
        return Result.success()
    }
}

// notify/ExpiryNotificationScheduler.kt
// 与清理任务同一时间调度
class ExpiryNotificationScheduler(
    private val dao: TrashDao,
    private val notifier: Notifier
) {
    suspend fun checkAndNotify() {
        val now = System.currentTimeMillis()
        // 删除满 27 天、即 3 天后到期的照片
        val count = dao.countDeletedBetween(now - 28L * DAY_MILLIS, now - 27L * DAY_MILLIS)
        if (count > 0) {
            notifier.show(
                channel = NotificationChannels.TRASH,
                text = "有 $count 张照片将在 3 天后彻底删除"
            )
        }
    }
}
```

## 4. 界面

```kotlin
// ui/trash/TrashListViewModel.kt
class TrashListViewModel(
    dao: TrashDao,
    private val clock: Clock
) : ViewModel() {

    val items: StateFlow<List<TrashUi>> = dao.observeAll()
        .map { list -> list.map { it.toUi(clock.millis()) } }
        .stateIn(viewModelScope, SharingStarted.Lazily, emptyList())

    private fun TrashItem.toUi(now: Long): TrashUi {
        val elapsedDays = (now - deletedAt) / DAY_MILLIS
        val remaining = max(1L, 30L - elapsedDays)   // #4102：最小显示 1 天
        return TrashUi(photoId, remaining.toInt())
    }
}

// ui/album/AlbumOtherSection.kt
AlbumEntry(title = stringResource(R.string.trash_entry_title), onClick = openTrash)

// notify/NotificationChannels.kt
val TRASH = NotificationChannel("trash", context.getString(R.string.trash_entry_title), IMPORTANCE_DEFAULT)
```

```xml
<!-- res/values/strings.xml -->
<string name="trash_entry_title">最近删除</string>
```

## 5. 数据库迁移

```kotlin
// db/Migrations.kt
val MIGRATION_11_12 = object : Migration(11, 12) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("CREATE TABLE trash_items (photoId INTEGER PRIMARY KEY NOT NULL, originalAlbumId INTEGER, deletedAt INTEGER NOT NULL, source INTEGER NOT NULL)")
        // 旧版“最近删除”数据：deletedAt 统一设为升级时间，见 #3980
        val now = System.currentTimeMillis()
        db.execSQL("INSERT INTO trash_items SELECT photo_id, album_id, $now, 0 FROM legacy_deleted")
    }
}
```

## 6. 已有测试

```kotlin
// test/TrashRepositoryTest.kt
class TrashRepositoryTest {
    @Test fun moveToTrash_insertsItem() { /* 断言插入了一条记录 */ }
    @Test fun restore_unhidesPhoto() { /* 断言 unhide 被调用 */ }
}
```

`TrashCleanupWorker`、`ExpiryNotificationScheduler`、`CloudSyncHandler`、`TrashListViewModel` 没有测试。

## 7. 版本历史摘录

```text
a91f2c3 2026-11-02 feat: 回收站自动清理任务
        cleanup/TrashCleanupWorker.kt, work/WorkScheduler.kt
5be0d11 2026-11-05 feat: 到期前 3 天提醒
        notify/ExpiryNotificationScheduler.kt, cleanup/TrashCleanupWorker.kt
7c3e9a0 2026-11-12 fix: 旧版“最近删除”迁移按升级时间计算，避免升级后老数据被立即清理 #3980
        db/Migrations.kt
d42b6f8 2026-11-20 feat: 云端删除事件写入回收站
        sync/CloudSyncHandler.kt, sync/RemoteDeleteEvent.kt
e10aa57 2026-11-28 fix: 剩余天数最小显示 1 天 #4102
        ui/trash/TrashListViewModel.kt
f3301bc 2026-12-03 fix: 调整清理时间后同步调整提醒查询区间
        cleanup/TrashCleanupWorker.kt, notify/ExpiryNotificationScheduler.kt
```
