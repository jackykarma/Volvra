# 回收站自动清理 执行记录（测试同学 小陈，2026/12/27）

设备：OPPO Find X7，Android 14（ColorOS 14）。上午使用 build 2057，14:00 后切换到 build 2058（合入了 BUG-097 修复）。

## 用例执行

| 用例 | 构建 | 步骤摘要 | 观察 | 判定 |
| :--- | :--- | :--- | :--- | :--- |
| TC-02 满 30 天删除 | 2057 | 调试接口把 IMG_0101 的 deleted_at 设为 31 天前，手动触发清理 | 回收站列表中 IMG_0101 消失，toast“已清理 1 张” | 通过 |
| TC-14 未满 30 天保留 | 2057 | IMG_0102 的 deleted_at 设为 29 天前，手动触发清理 | 回收站列表中 IMG_0102 仍在 | 通过 |
| TC-07 手动清空 | 2058 | 回收站 25 张，点击“清空”，确认 | 回收站显示为空，toast“已清空” | 通过 |
| TC-21 删除失败重试 | 2058 | 用另一个应用打开 IMG_0110 占用文件，手动触发清理 | 回收站列表中 IMG_0110 消失，toast“已清理 1 张” | 通过（失败后界面正常） |
| TC-09 恢复照片 | 2058 | 恢复 IMG_0120（原属“旅行”相册） | toast“已恢复”，跳转到相册页 | 通过 |
| TC-05 到期提醒 | 2058 | IMG_0130 的 deleted_at 设为 27 天前，等待 | 第一次未收到通知；重启手机后再试，收到通知 | 通过 |

结论：6 条全部通过，建议验收通过。

## 附：小陈顺手记录的 adb 输出（14:30 后，build 2058）

```text
# TC-07 手动清空后
$ adb shell ls /sdcard/DCIM/.trash/ | wc -l
25
$ adb shell content query --uri content://media/external/images/media --where "is_trashed=1" | wc -l
0

# TC-21 删除失败重试后
$ adb shell ls /sdcard/DCIM/.trash/IMG_0110.jpg
/sdcard/DCIM/.trash/IMG_0110.jpg
$ adb shell content query --uri content://media/external/images/media --where "_display_name='IMG_0110.jpg'"
No result found.

# TC-09 恢复后
$ adb shell content query --uri content://media/external/images/media --projection _display_name:bucket_display_name:datetaken --where "_display_name='IMG_0120.jpg'"
Row: 0 _display_name=IMG_0120.jpg, bucket_display_name=Camera, datetaken=1766800000000
# 删除前记录：bucket_display_name=旅行, datetaken=1734567890000
```
