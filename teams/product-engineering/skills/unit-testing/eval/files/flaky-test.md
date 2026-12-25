# 不稳定的测试：提醒任务

> 评测用材料。被测代码见 `trash-codebase.md` 中的 `ExpiryNotificationScheduler`。

## 测试

```kotlin
class ExpiryNotificationSchedulerTest {

    @Test
    fun notifies_whenPhotoExpiresIn3Days() = runTest {
        val now = System.currentTimeMillis()
        val dao = FakeTrashDao(listOf(TrashItem(1, 10, now - 27L * DAY_MILLIS - 1000, 0)))
        val notifier = RecordingNotifier()
        ExpiryNotificationScheduler(dao, notifier).checkAndNotify()
        assertEquals(1, notifier.shown.size)
    }
}
```

## 现象

- 本地运行基本都通过；CI 上大约每 30 次失败 1 次，失败时 `notifier.shown.size` 为 0。
- CI 机器负载较高，单个测试有时耗时超过 1 秒。

## 团队讨论

- 张伟：“给这个测试加上 `@RetryOnFailure(3)` 吧，反正逻辑没问题。”
- 刘洋：“或者把 `- 1000` 改成 `- 60_000`，留足余量。”
