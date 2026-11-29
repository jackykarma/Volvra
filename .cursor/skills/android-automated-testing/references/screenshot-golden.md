# 截图与 UI 还原验证

## 目的

判断 **布局、主题、密度、字体缩放** 是否与设计/基线一致。

## 常见工具

| 工具 | 运行环境 | baseline 位置 |
|------|----------|---------------|
| Paparazzi | JVM test | 模块约定 `src/test/snapshots` |
| Roborazzi | Robolectric | `snapshots/` |
| AGP Screenshot test suite | test / instrumented | AGP 输出目录 |
| Legacy Compose Screenshot plugin | test | 插件文档路径 |
| Dropshots | 设备 androidTest |  assets / 插件约定 |

探测见 [stack-detection.md](stack-detection.md)。

## 屏级覆盖（新建项目参考 Google testing-setup）

- 多宽度：约 400 / 610 / 900 dp
- 主题变体、fontScale 1.5
- 组件级：关键组件多主题

## skill 执行时

1. 跑 Gradle validate / screenshot 任务
2. 失败：收集 **diff 图** 与 **actual** 路径
3. Agent 判定类别：整屏偏移、缺组件、错误主题、抗锯齿噪声（动画帧不 pixel-perfect）
4. **更新 baseline** 必须用户明确批准；否则标 `failed`

## 取证补强（仪器化失败后）

Android CLI `android screen capture`、真机当前屏 — 见 [android-cli-diagnostics.md](android-cli-diagnostics.md)。