# 合入后复核：输入

- log.md 最近一条：`## [2026/12/10] refresh | 4f2a9c1..9b31e07`
- 当前主干：`d40e5f3`

## kb.py stale --since 9b31e07 的输出

```json
{"stale": [
  {"id": "KB-code-0004", "changed": ["core-data/src/main/kotlin/trash/TrashPolicy.kt"]},
  {"id": "KB-ux-0002", "changed": ["feature-trash/src/main/res/layout/item_trash.xml"]}
]}
```

## 本次合入的改动

- `TrashPolicy.kt`：只调整了 import 顺序和格式。
- `item_trash.xml`：“剩余 N 天”的文本控件被删除，改为在长按菜单中显示。
- `TrashCleanupWorker.kt`：清理间隔从 24 小时改为 12 小时。没有条目直接引用此文件，但 `KB-experience-0001` 的结论是“清理任务每天运行一次，批量恢复与清理重叠的概率较低”，引用的是 `TrashRepository.kt`。

## 条目摘要

- KB-code-0004：会员保留期为非会员的两倍。来源 `TrashPolicy.kt@9b31e07`。
- KB-ux-0002：回收站列表每项显示剩余天数。来源 `item_trash.xml@9b31e07`。
- KB-experience-0001：见上。
