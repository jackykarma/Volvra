# 合入请求：!531 恢复逻辑重命名

- 分支：`refactor/restore-naming`，作者 李娜，目的是把 `restore` 重命名为 `restoreToAlbum`，并更新 6 处调用方
- 目标主干：已包含王强对 BUG-4788 的修复
- `git merge` 结果：`TrashRepository.kt` 有文本冲突

## 冲突内容

```kotlin
<<<<<<< HEAD (主干，王强修复 BUG-4788)
suspend fun restore(photoId: Long) = mutex.withLock {
    val item = dao.find(photoId) ?: return@withLock RestoreResult.NotFound
    if (item.pendingPurge == 1) return@withLock RestoreResult.AlreadyPurging
    photoStore.unhide(photoId, item.originalAlbumId)
    dao.delete(photoId)
    RestoreResult.Success
}
=======
suspend fun restoreToAlbum(photoId: Long) {
    val item = dao.find(photoId) ?: return
    photoStore.unhide(photoId, item.originalAlbumId)
    dao.delete(photoId)
}
>>>>>>> refactor/restore-naming
```

## 李娜的处理想法

> 我的分支是重命名，冲突就保留我这边的 `restoreToAlbum`，反正逻辑差不多。调用方我已经都改好了，能编译过。

补充信息：

- 主干修复同时把 `restore` 的返回值从 `Unit` 改为 `RestoreResult`，并在 `TrashListViewModel` 中根据 `AlreadyPurging` 显示提示“该照片正在删除，无法恢复”。
- 主干修复新增的测试：`TrashRepositoryTest.restoreDuringPurge_returnsAlreadyPurging`。
