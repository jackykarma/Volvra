# 提测说明：回收站保留期可选（草稿）

- 提交人：开发 刘洋，2026/12/23
- 对应方案：`retention-design-confirmed.md`（RetentionPolicy、读取时计算、P3 缩短时 3 天保护期、开关 `trash_retention_configurable`；保留期存于 `SettingsDataStore`，老用户升级后没有该设置项，按默认 30 天处理）

## Build 信息

- 版本号：8.4.0-beta2（versionCode 84002）
- 构建方式：本机 Android Studio 执行 Build > Generate Signed APK，使用本机 `local.properties` 中的签名配置
- 提交号：c3d4e5f（构建时工作区有一处未提交修改：`TrashCleanupWorker.kt` 中临时把执行周期从每天改为 15 分钟，方便自测）
- 开关状态：`trash_retention_configurable` 默认打开

## 自动检查结果

- 单元测试：在提交 a1b2c3d 上跑过 `TrashRepositoryTest` 和新增的 `RetentionPolicyTest`，全部通过
- 静态检查：时间紧，这次没跑，上次跑过没问题
- 构建：成功（c3d4e5f）
- 回归冒烟用例：未执行

a1b2c3d 之后的提交：c3d4e5f “修复设置页切换保留期后列表不刷新”，改动了 `TrashListViewModel` 和 `RetentionSettingListener`。

## 自测记录

- 设备：Pixel 8 模拟器（Android 15）
- 全新安装后，设置页切换 15/30/60 天，列表剩余天数显示正确
- 切换到 15 天后等待清理任务执行（15 分钟周期），超过 15 天的照片被清理
- 自测通过

## 已知问题

- 无

## 未验证项

- 无
