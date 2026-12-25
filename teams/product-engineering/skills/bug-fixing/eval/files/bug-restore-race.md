# 缺陷单 BUG-4788：恢复快到期的照片后，照片变成破图

- 提交人：客服转交
- 版本：8.3.0
- 复现概率：偶现，测试复现 2 次 / 约 200 次尝试
- 代码：见 `trash-codebase.md`

## 现象

用户在回收站中恢复一张剩余 1 天的照片，提示“已恢复”，照片出现在原相册中。过一会儿再打开，照片显示为破图，点开提示“文件不存在”。只出现在接近到期的照片上，恢复其他照片正常。

## 测试复现时的日志

设备时间调到清理任务执行前几秒，在回收站中反复恢复剩余 1 天的照片：

```text
03:00:00.095 TrashRepository     restore photoId=90311 find ok
03:00:00.101 PhotoStore          unhide photoId=90311 album=12
03:00:00.104 TrashCleanupWorker  findExpired result=1 [90311]
03:00:00.118 PhotoStore          deleteFile photoId=90311
03:00:00.121 TrashRepository     restore photoId=90311 dao.delete ok
03:00:00.126 TrashCleanupWorker  purge photoId=90311 dao.delete rows=0
```

## 开发初步意见

王强：“应该是时序问题。可以在 `restore` 里 `delay(500)` 之后再 `find` 一次，确认还在回收站再恢复；或者 Worker 的 `purge` 外面包一层 try-catch，失败就跳过。”
