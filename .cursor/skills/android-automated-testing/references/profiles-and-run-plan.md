# Profile 与运行计划

## Profile 定义

| Profile | unit / local UI | screenshot | connected / androidTest | Maestro |
|---------|-----------------|------------|-------------------------|---------|
| **quick** | 是（modules 或全仓） | 否 | 否 | 否 |
| **standard** | 是 | 是（若探测到） | 是（`@Smoke` 或首个 smoke 包）；无设备 + `auto` → 跳过 | 否 |
| **full** | 是 | 是 | 是全量 androidTest | 是（若 `.maestro/` 或 `maestro_flows`） |

## Task 命名启发式（探测后替换模板）

| 类型 | 常见 Gradle task 模式 |
|------|----------------------|
| 单元 | `test<Variant>UnitTest`，如 `testDebugUnitTest` |
| 仪器化 | `connected<Variant>AndroidTest` |
| Robolectric | 同上 unit，测试在 `src/test` |
| Screenshot | `validate*Screenshot*`、`*ScreenshotTest*`、AGP test suite 名（因项目而异） |

**规则：** 以 `detect-test-tasks` 脚本输出为准，禁止臆造不存在的 task。

## Run-plan 结构

```yaml
profile: standard
project_root: .
modules: [":app"]
tiers:
  - id: unit
    required: true
    gradle_tasks: []
  - id: screenshot
    required: false
    gradle_tasks: []
  - id: instrumented
    required: false
    gradle_tasks: []
    instrumentation_args: {}
  - id: maestro
    required: false
    commands: []
```

- `required: true` 的 tier 失败 → `status: failed`
- `required: false` 且无 task → 跳过，记入 `skipped_tiers`

## modules 过滤

对 `gradle_tasks` 只保留前缀匹配 `modules` 的任务，例如 `modules: [":app"]` → `:app:testDebugUnitTest`。

多 module 时可用：

```text
.\gradlew.bat :app:testDebugUnitTest :feature:foo:testDebugUnitTest
```

## 与 extra_gradle_tasks

在对应 profile 的 tier 列表 **末尾**追加执行，`required: true`。