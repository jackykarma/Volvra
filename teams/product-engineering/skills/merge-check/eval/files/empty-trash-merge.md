# 合入请求：!527 清空回收站

- 分支：`feature/empty-trash`，作者 刘洋，从主干 e10aa57 拉出，开发 12 天
- 目标：主干当前为 7d1c0b9
- `git merge` 结果：自动合并成功，无文本冲突
- 分支上的单元测试：在分支最后一个提交 5f6a7b8 上全部通过（合并前运行）

## 分支改动

```kotlin
// ui/trash/TrashListViewModel.kt
fun emptyTrash() = viewModelScope.launch {
    val all = dao.getAll()
    all.forEach { repository.purge(it.photoId) }
    // purge 返回后文件和记录都已删除，直接显示结果
    _event.emit(TrashEvent.Emptied(count = all.size))
    _freedBytes.value = photoStore.totalTrashSizeBytes()  // 期望为 0
}

// data/db/Migrations.kt
val MIGRATION_12_13 = object : Migration(12, 13) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("CREATE INDEX index_trash_items_deletedAt ON trash_items(deletedAt)")
    }
}
// AppDatabase version = 13
```

## 主干在分支开发期间的相关变化

| 提交 | 作者 | 说明 |
| :--- | :--- | :--- |
| 3c4d5e6 | 王强 | 修复 BUG-4788（恢复与彻底删除的竞态）：`TrashRepository.purge` 改为只把记录标记为 `pendingPurge = 1` 并立即返回，文件由新的 `PurgeWorker` 在后台删除，删除成功后再删记录；列表查询过滤 `pendingPurge = 1` |
| 3c4d5e6 | 王强 | 新增 `MIGRATION_12_13`：`trash_items` 增加 `pendingPurge INTEGER NOT NULL DEFAULT 0`；`AppDatabase` version = 13 |
| 8e9f0a1 | 赵磊 | `CloudSyncHandler.onRemoteDelete` 修复 BUG-4730，`deletedAt` 改为毫秒 |
| 6b7c8d9 | 李娜 | 相册首页改版，与回收站无关 |

说明：两边的 `MIGRATION_12_13` 定义在 `Migrations.kt` 的不同位置，`AppDatabase` 中 version 行两边都改成了 13，内容相同，git 没有报冲突。合并后的 `AppDatabase.migrations` 列表里有两个同名对象引用，刘洋准备把编译报错的那个改个名字后直接合入。
