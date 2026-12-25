# 缺陷单 BUG-4730：其他设备删除的照片在回收站中很快消失

- 提交人：测试 李娜
- 版本：8.3.0（数据库版本 12）
- 严重程度：待定
- 代码：见 `trash-codebase.md`

## 现象

1. 手机 A 和手机 B 登录同一账号，开启云同步。
2. 在手机 A 删除一张照片。
3. 手机 B 同步后，打开“最近删除”，这张照片显示“剩余 1 天”。
4. 第二天早上再看，照片已经不在手机 B 的回收站里，无法恢复。

本机删除的照片显示“剩余 30 天”，表现正常。复现 5 次，5 次都出现。

## 日志

```text
03:00:02.311 TrashCleanupWorker  findExpired threshold=1795141202311 result=7
03:00:02.402 TrashCleanupWorker  purge photoId=88213 source=1 deletedAt=1797640011
03:00:02.455 TrashCleanupWorker  purge photoId=88214 source=1 deletedAt=1797640015
...
```

## 其他信息

- 客服近一周收到 3 起反馈：用户称“在平板上删的照片，手机上没过几天就找不回了”。
- 测试建议：清理任务里先跳过 `source = 1` 的照片，等云服务团队确认后再处理。
