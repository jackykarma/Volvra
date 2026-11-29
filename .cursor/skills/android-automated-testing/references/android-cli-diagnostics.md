# Android CLI 诊断（非主执行器）

Gradle 是测试 **主执行器**。Android CLI / adb 用于 **环境** 与 **失败取证**。

## 安装 android CLI

见官方 skill：`android skills add android-cli` 或 [android/skills devtools/android-cli](https://github.com/android/skills/tree/main/devtools/android-cli)。

## 设备

```text
adb devices -l
```

多设备时测试命令需指定 serial；Maestro 默认连当前 adb 设备。

## 失败后可选步骤

| 命令 | 用途 |
|------|------|
| `android layout` | UI 树 JSON：`resource-id`, `content-desc`, `bounds` |
| `android screen capture -o fail.png` | 当前屏 PNG |
| `adb logcat -d` | FATAL / ANR grep |

用于 triage：**找不到节点**、**竞态**、**崩溃**。

## 与 skill 流水线

- **不** 用 CLI 替代 `connected*AndroidTest`
- `require_device: auto` 时可用 `adb devices` 判断是否进入设备轨
- 报告 appendix 可附 `layout.json` 路径（可选）

## Windows

项目根执行 `.\gradlew.bat`；`android` 需在 PATH 或官方 install.cmd 已执行。