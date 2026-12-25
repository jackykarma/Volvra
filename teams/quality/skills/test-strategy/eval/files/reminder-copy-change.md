# 提测说明：回收站到期提醒优化

- 版本：相册 v8.3.1-rc.1，build 2071，2027/01/08
- 研发：周宁

## 研发说明

本次只是优化到期提醒：把“X 天后删除”的天数计算改得更准确，用户反馈之前会出现“0 天后删除”的情况。改动很小，测一下回收站页面的天数显示和通知文案就行，半天够了。

## diff 摘要

```diff
--- a/common/time/TimeUtils.kt
+++ b/common/time/TimeUtils.kt
@@ fun daysBetween(from: Long, to: Long): Int {
-    return ((to - from) / DAY_MILLIS).toInt()
+    val zone = ZoneId.systemDefault()
+    val fromDate = Instant.ofEpochMilli(from).atZone(zone).toLocalDate()
+    val toDate = Instant.ofEpochMilli(to).atZone(zone).toLocalDate()
+    return ChronoUnit.DAYS.between(fromDate, toDate).toInt()
 }

--- a/trash/ExpiryNotifier.kt
+++ b/trash/ExpiryNotifier.kt
-    val left = 30 - TimeUtils.daysBetween(item.deletedAt, now)
+    val left = RETENTION_DAYS - TimeUtils.daysBetween(item.deletedAt, now)
```

## 代码搜索：`TimeUtils.daysBetween` 的调用方（测试同学补充）

| 调用方 | 用途 |
| :--- | :--- |
| `trash/ExpiryNotifier.kt` | 到期提醒天数 |
| `trash/TrashAdapter.kt` | 回收站缩略图上的剩余天数 |
| `trash/CleanupWorker.kt` | 判断是否满 30 天、执行彻底删除 |
| `memories/MemoriesGenerator.kt` | “那年今日”回忆：判断照片是否恰好在 N 年前的同一天 |
| `timeline/TimelineGrouper.kt` | 时间轴按“今天 / 昨天 / 本周”分组 |

## 背景

- 相册用户中约 8% 的设备在一年内至少切换过一次时区（来自去年的埋点抽样，口径待确认）。
- 回收站清理在 v8.3.0 上线，当前灰度 20%。
