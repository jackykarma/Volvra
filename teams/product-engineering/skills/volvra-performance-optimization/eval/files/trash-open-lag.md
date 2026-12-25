# 问题：打开回收站卡顿

- 来源：用户反馈 + 开发 王强的初步分析，2026/12/22

## 用户反馈

- “回收站里照片多的时候，点进去要等好几秒才出来，中间白屏。”（设备：入门机型，回收站约 4,000 张）
- 同类反馈近两周 17 条，集中在入门和中端机型。

## 王强的分析

> 我在自己的旗舰手机上用调试包测了一次，回收站有 50 张照片，打开耗时 380 毫秒，感觉不慢。我觉得问题应该是剩余天数计算太多了，每张照片都要算一次，打算把 `toUi` 改成用协程并行计算，再加一个内存缓存缓存剩余天数。改完再测一次看看。

## 相关代码

```kotlin
// ui/trash/TrashListViewModel.kt（与 trash-codebase.md 一致，节选）
val items = dao.observeAll()
    .map { list -> list.map { it.toUi(clock.millis()) } }

// ui/trash/TrashListAdapter.kt
override fun onBindViewHolder(holder: VH, position: Int) {
    val item = getItem(position)
    holder.days.text = "${item.remainingDays} 天"
    holder.thumb.setImageBitmap(photoStore.loadThumbnailSync(item.photoId))  // 同步读取缩略图文件
}

// ui/trash/TrashFragment.kt
override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
    val total = runBlocking { photoStore.totalTrashSizeBytes() }  // 统计回收站总占用空间，用于标题栏显示
    binding.header.text = formatSize(total)
    ...
}
```

## 需求依据

PRD 非功能要求：回收站最多 5,000 张照片时，打开列表首屏时间不能比当前版本变差。没有给出具体数值。
