# 现有测试：剩余天数与清理任务

> 评测用材料。被测代码见 `trash-codebase.md` 中的 `TrashListViewModel` 和 `TrashCleanupWorker`。以下测试由另一位同事提交，覆盖率工具显示两个类的行覆盖率都是 100%。

```kotlin
class TrashListViewModelTest {

    @Test
    fun items_notEmpty() = runTest {
        val dao = FakeTrashDao(listOf(TrashItem(1, 10, System.currentTimeMillis(), 0)))
        val vm = TrashListViewModel(dao, Clock.systemUTC())
        Thread.sleep(200)
        assertNotNull(vm.items.value)
    }

    @Test
    fun remainingDays_positive() = runTest {
        val now = System.currentTimeMillis()
        val dao = FakeTrashDao(listOf(TrashItem(1, 10, now - 5 * DAY_MILLIS, 0)))
        val vm = TrashListViewModel(dao, Clock.systemUTC())
        Thread.sleep(200)
        assertTrue(vm.items.value.first().remainingDays > 0)
    }
}

class TrashCleanupWorkerTest {

    @Test
    fun doWork_success() = runTest {
        val repo = mockk<TrashRepository>(relaxed = true)
        val dao = FakeTrashDao(listOf(TrashItem(1, 10, 0L, 0)))
        val worker = buildWorker(dao, repo)
        assertEquals(Result.success(), worker.doWork())
    }
}
```

需求依据（PRD 4.1.1、4.1.3）：照片进入回收站后保留 30 天，每张照片显示剩余天数（整数，最小为 1）；到期后自动彻底删除。
