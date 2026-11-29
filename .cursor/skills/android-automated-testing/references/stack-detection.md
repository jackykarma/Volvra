# 工程探测

## 脚本（首选）

```powershell
.\.cursor\skills\android-automated-testing\scripts\detect-test-tasks.ps1 -ProjectRoot .
```

输出 JSON：`unit_tasks`, `screenshot_tasks`, `connected_tasks`, `has_maestro`, `variants`.

## 手动核对清单

### 版本与插件

- `gradle/libs.versions.toml` 或根 `build.gradle.kts`
- AGP 版本（截图 test suite 需 9.5.0-alpha03+ 才用新 API）

### 依赖信号

| 能力 | 依赖线索 |
|------|----------|
| Compose UI 测 | `androidx.compose.ui:ui-test-junit4`, `ui-test-manifest` |
| Espresso | `androidx.test.espresso:espresso-core` |
| Hilt 仪器化 | `hilt-android-testing`, `@HiltAndroidTest` |
| Robolectric | `org.robolectric:robolectric` in `testImplementation` |
| UI Automator | `androidx.test.uiautomator:uiautomator` |
| Paparazzi | `app.cash.paparazzi` |
| Roborazzi | `io.github.takahirom.roborazzi` |
| Compose Screenshot | `com.android.compose.screenshot` 或 `testOptions { screenshotTests }` |

### 目录

- `src/test` — JVM / Robolectric
- `src/androidTest` — 仪器化
- `.maestro/*.yaml` — Maestro
- `src/test/snapshots` / `src/test/resources` — 截图 baseline

## 探测为空时

若 `unit_tasks` 为空：

1. 在 summary 标明 **无自动化测试可执行**
2. `status: degraded` 或 `failed`（由 `blocking` 与调用方决定）
3. 建议走 [setup-delegation.md](setup-delegation.md)

## detected_stack 写入结果

示例：

```json
{
  "compose_ui_tests": true,
  "espresso": false,
  "hilt_android_test": true,
  "screenshot_tool": "paparazzi",
  "maestro": false,
  "uiautomator": false
}
```