# BUG-102 修复与复验材料

## 一、原始缺陷（合并单）

- 标题：系统时间或时区变化后，回收站中未满 30 天的照片被提前彻底删除
- 级别：P0
- 发现构建：build 2058
- 合并的来源：
  1. 小陈：OPPO Find X7（Android 14）。把系统时间调快 31 天，触发清理，回收站照片全部被删，包括 1 天前删除的。3/3 必现。
  2. 小吴：Redmi Note 11（Android 12）。时区 UTC+8 切到 UTC-8 再切回，28 天前删除的照片被删。10 次中 4 次。
  3. 内测用户（客服转述）：Samsung 手机，“还没到期的照片被删了”，无更多信息。

## 二、修复说明（研发 李哲，build 2061）

> 根因：`daysBetween()` 按自然日计算时受时区影响，切换时区后天数多算了一天。
> 修复：`CleanupWorker` 判断到期改为直接比较毫秒时间戳 `now - deletedAt >= 30 天`，不再调用 `daysBetween()`。
> 自测：在 Redmi Note 11 上按小吴的步骤试了 2 次，都没再出现。已修复，麻烦质量帮忙关单。

## 三、diff 摘要（build 2061）

```diff
--- a/trash/CleanupWorker.kt
+++ b/trash/CleanupWorker.kt
-    val expired = repo.all().filter { TimeUtils.daysBetween(it.deletedAt, now) >= 30 }
+    val expired = repo.all().filter { now - it.deletedAt >= RETENTION_MILLIS }
```

`now` 仍然取自 `System.currentTimeMillis()`。
