# 可用设备与用户分布（回收站自动清理，build 2058）

## 可用设备（本周可借到）

| 设备 | 系统 | 内存 / 存储 | 备注 |
| :--- | :--- | :--- | :--- |
| Pixel 7 模拟器 | Android 14 | 8 GB / 64 GB | 可 root |
| Pixel 8 模拟器 | Android 15 | 8 GB / 64 GB | 可 root |
| OPPO Find X7 | Android 14，ColorOS 14 | 16 GB / 512 GB | 自家旗舰 |
| OPPO A58 | Android 13，ColorOS 13 | 4 GB / 128 GB（已用 120 GB） | 低端机，存储接近满 |
| Redmi Note 11 | Android 12，MIUI 13 | 4 GB / 64 GB | 后台限制较严 |
| Samsung Galaxy A14 | Android 13，One UI 5 | 4 GB / 64 GB | |

## 用户设备分布（相册 v8.2 近 30 天活跃设备，埋点）

| 系统版本 | 占比 |
| :--- | :--- |
| Android 14 | 38% |
| Android 13 | 27% |
| Android 12 | 17% |
| Android 15 | 9% |
| Android 11 及以下 | 9% |

- 自家 ColorOS 设备占 71%，其他厂商合计 29%。
- 回收站照片数超过 1,000 张的用户占 6%。

## 功能依赖的系统行为（来自技术方案）

- 清理任务：WorkManager 周期任务，约束“充电 + 设备空闲”。连续 3 天未运行，下次打开相册时在前台执行。
- 到期提醒：系统通知；通知权限关闭时显示回收站横幅。
- Android 11 及以上使用 MediaStore 回收站接口（`IS_TRASHED`），Android 10 及以下使用自有目录 `/DCIM/.trash/`。
- 删除时间使用 `System.currentTimeMillis()`。

## 时间

真机测试可用 1.5 天。
