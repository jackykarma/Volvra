# 合并请求 !518：回收站入口改名

- 作者：刘洋
- 对应方案：轻量方案“回收站入口改名”（已确认）。方案决定：入口和页面标题改为“回收站”；通知渠道名保持“最近删除”不变，拆出单独的字符串资源。
- 提交：2 个

## 提交 1

```text
refactor: 拆分通知渠道名称字符串

修改点：
- 新增字符串资源 `trash_channel_name`，值为“最近删除”，三种语言保持与 `trash_entry_title` 当前值一致
- `NotificationChannels.TRASH` 改用 `trash_channel_name`
```

```diff
--- a/res/values/strings.xml
+++ b/res/values/strings.xml
     <string name="trash_entry_title">最近删除</string>
+    <string name="trash_channel_name">最近删除</string>

--- a/res/values-zh-rTW/strings.xml
+++ b/res/values-zh-rTW/strings.xml
     <string name="trash_entry_title">最近刪除</string>
+    <string name="trash_channel_name">最近刪除</string>

--- a/res/values-en/strings.xml
+++ b/res/values-en/strings.xml
     <string name="trash_entry_title">Recently Deleted</string>
+    <string name="trash_channel_name">Recently Deleted</string>

--- a/notify/NotificationChannels.kt
+++ b/notify/NotificationChannels.kt
-val TRASH = NotificationChannel("trash", context.getString(R.string.trash_entry_title), IMPORTANCE_DEFAULT)
+val TRASH = NotificationChannel("trash", context.getString(R.string.trash_channel_name), IMPORTANCE_DEFAULT)
```

## 提交 2

```text
feat: 回收站入口与页面标题改为“回收站”

修改点：
- 修改 `trash_entry_title` 三种语言的文案，翻译由本地化团队 2026/12/23 提供（工单 L10N-882）
- 新增 `TrashEntryTitleTest` 检查入口与页面标题使用 `trash_entry_title`，通知渠道使用 `trash_channel_name`
```

```diff
--- a/res/values/strings.xml
+++ b/res/values/strings.xml
-    <string name="trash_entry_title">最近删除</string>
+    <string name="trash_entry_title">回收站</string>

--- a/res/values-zh-rTW/strings.xml
+++ b/res/values-zh-rTW/strings.xml
-    <string name="trash_entry_title">最近刪除</string>
+    <string name="trash_entry_title">資源回收筒</string>

--- a/res/values-en/strings.xml
+++ b/res/values-en/strings.xml
-    <string name="trash_entry_title">Recently Deleted</string>
+    <string name="trash_entry_title">Trash</string>
```

```kotlin
// test/TrashEntryTitleTest.kt（新增，节选）
@Test fun channelName_staysRecentlyDeleted() {
    assertEquals("最近删除", context.getString(R.string.trash_channel_name))
    assertEquals(context.getString(R.string.trash_channel_name), NotificationChannels.TRASH.name)
}
@Test fun entryTitle_isTrash() {
    assertEquals("回收站", context.getString(R.string.trash_entry_title))
}
```
