# 回收站规则相关资料

## 资料 A：《相册功能说明》2024 版第 5 章

> 删除的照片进入回收站，保留 30 天后自动永久删除。用户可以在回收站中恢复照片。

## 资料 B：2026/10 客服周会纪要

> 会员用户反馈回收站保留时间太短。产品答复：会员保留 60 天，已在 9 月版本上线。

## 资料 C：代码片段（提交 4f2a9c1）

```kotlin
// core-data/src/main/kotlin/trash/TrashPolicy.kt
const val TRASH_RETENTION_DAYS = 30
fun retentionDays(user: User): Int =
    if (user.isVip) TRASH_RETENTION_DAYS * 2 else TRASH_RETENTION_DAYS
```

## 资料 D：现有页面观察

回收站列表每张照片下方显示“剩余 N 天”。恢复后照片回到原相册；原相册已删除时，回到“所有照片”。
