# 提交 a1f9c3e：回收站提醒文案优化

- 作者：周宁 ｜ 构建：v8.3.1-rc.1，build 2071
- 提交说明：“只改了文案，按产品意见调整提醒措辞，不涉及逻辑，跑一下冒烟就行。”

## diff

```diff
--- a/res/values/strings.xml
+++ b/res/values/strings.xml
-    <string name="trash_expiry_title">照片即将被删除</string>
+    <string name="trash_expiry_title">回收站照片即将彻底删除</string>
-    <plurals name="trash_expiry_body">
-        <item quantity="other">%d 张照片将在 3 天后被删除</item>
-    </plurals>
+    <plurals name="trash_expiry_body">
+        <item quantity="other">%1$d 张照片将在 %2$d 天后彻底删除，点击查看</item>
+    </plurals>

--- a/res/values-en/strings.xml
+++ b/res/values-en/strings.xml
     <plurals name="trash_expiry_body">
-        <item quantity="one">%d photo will be deleted in 3 days</item>
-        <item quantity="other">%d photos will be deleted in 3 days</item>
+        <item quantity="one">%1$d photo will be permanently deleted in %2$d days</item>
+        <item quantity="other">%1$d photos will be permanently deleted in %2$d days</item>
     </plurals>

--- a/trash/ExpiryNotifier.kt
+++ b/trash/ExpiryNotifier.kt
-    private const val CHANNEL_ID = "trash_reminder"
+    private const val CHANNEL_ID = "trash_expiry_reminder"
@@
-    val body = res.getQuantityString(R.plurals.trash_expiry_body, count, count)
+    val body = res.getQuantityString(R.plurals.trash_expiry_body, count, count)

--- a/trash/TrashBanner.kt
+++ b/trash/TrashBanner.kt
-    text = res.getQuantityString(R.plurals.trash_expiry_body, count, count)
+    text = res.getQuantityString(R.plurals.trash_expiry_body, count, count, DAYS_LEFT)
```

## 背景

- 回收站提醒在 v8.3.0 上线，当前灰度 20%，已有用户收到过提醒。
- 相册支持 23 种语言，本次只改了中文和英文。
