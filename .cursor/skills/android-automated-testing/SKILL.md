---
name: android-automated-testing
description: >-
  Discovers and runs Android automated tests—unit, Robolectric, Compose/Espresso
  behavior, screenshot golden, connected instrumented, optional Maestro/UI
  Automator smoke. Produces neutral TestRunResult JSON and a human summary.
  Use when verifying an Android app after development, in CI, in an AI-native
  verify phase (invoke by skill name), or when the user asks for regression,
  UI tests, instrumentation, or screenshot validation. Callers pass profile and
  optional module scope; does not read PRD, feature folders, or git history unless
  explicitly requested for audit metadata only.
---

# Android 自动化测试（基础能力）

与工作流解耦的 **测试执行套件**。调用方（AI Native verify、CI、本地对话）只传 **profile / modules / blocking**；本 skill 负责探测工程、分层跑测、裁决、输出证据。

## 何时使用

- verify 阶段写明：`使用 android-automated-testing，profile=standard，blocking=true`
- 用户说：全面自动化测试、跑回归、验证 UI、仪器化测试、截图对比
- 开发完成后需要 **机器可读的 TestRunResult**

## 何时不用

- 仅问概念、不写代码、不跑命令 → 直接回答，不必加载全文
- 工程尚无任何测试依赖且用户只要「从零搭建」→ 先读 [references/setup-delegation.md](references/setup-delegation.md)，可安装 Google `testing-setup`

## 输入契约（调用方 → skill）

详见 [references/caller-contract.md](references/caller-contract.md)。摘要：

| 参数 | 必填 | 说明 |
|------|------|------|
| `profile` | 是 | `quick` \| `standard` \| `full` |
| `blocking` | 建议 | `true` 时 `failed` 不得宣称通过 |
| `project_root` | 否 | 默认含 `gradlew` 的 Android 根目录 |
| `modules` | 否 | 如 `[":app",":feature:x"]`；省略则按 profile 探测全仓 |
| `require_device` | 否 | `auto`（默认）\| `true` \| `false` |
| `extra_gradle_tasks` | 否 | 额外 Gradle 任务列表 |
| `maestro_flows` | 否 | 如 `".maestro/smoke"`；仅 `full` 或显式传入时跑 |

**禁止**用 git log / commit 覆盖 `modules`。可选：仅在结果中写入 `vcs.revision`（`git rev-parse HEAD`）作审计。

## 执行流水线（必须按序）

```
0 准入 → 1 探测 → 2 计划 → 3 快轨 → 4 视觉轨 → 5 设备轨 → 6 旅程轨 → 7 裁决与输出
```

### 0. 准入

1. 确认 `project_root` 存在 `gradlew` / `gradlew.bat`（Windows 用 `.\gradlew.bat`）。
2. 确认 JDK（通常 17+）；`java -version` 失败则中止并报告。
3. `require_device`：
   - `true`：无可用 `adb devices` 则 **failed**（不降级）。
   - `auto`：无设备则跳过 5/6，标 `degraded`，在 summary 中列出跳过原因。
   - `false`：只跑 3/4（本地层）。

### 1. 探测

运行探测（优先脚本，失败则 Gradle 回退）：

```powershell
.cursor/skills/android-automated-testing/scripts/detect-test-tasks.ps1 -ProjectRoot <path>
```

或 Linux/macOS：`scripts/detect-test-tasks.sh <project_root>`

阅读 [references/stack-detection.md](references/stack-detection.md)，核对：`libs.versions.toml`、Compose test、Hilt androidTest、截图插件、`.maestro/`。

产出 **stack 摘要**（写入最终 `test-run-result.json` 的 `detected_stack`）。

### 2. 计划

按 [references/profiles-and-run-plan.md](references/profiles-and-run-plan.md) 与模板 [templates/run-plan.yaml](templates/run-plan.yaml) 生成 **run-plan**：

- 用探测到的真实 task 名替换占位（如 `:app:testDebugUnitTest`）。
- `modules` 非空时，任务限定在这些模块。

将 plan 写入本次运行的输出目录（默认 `<project_root>/.test-runs/<timestamp>/run-plan.yaml`）。

### 3. 快轨（单元 + Robolectric UI）

- 执行计划中 `tier: unit` 的全部 Gradle 任务。
- 超时：单模块建议 agent 设置合理 `block_until_ms`（大型仓可 10min+）。
- 收集 `build/test-results/**/TEST-*.xml`。

**不写**新测试除非调用方明确要求「补测」；本 skill 默认 **执行已有测试**。

### 4. 视觉轨（截图 / UI 还原）

若 plan 含 screenshot tier：

- 执行对应 Gradle screenshot / validate 任务。
- 失败时收集 diff 路径；Agent **读取 diff/当前图** 判断：布局错位、主题、裁切、字体缩放（见 [references/screenshot-golden.md](references/screenshot-golden.md)）。
- 行为测试不能替代截图 golden。

### 5. 设备轨（仪器化）

若有 `connected*` / `*AndroidTest*` 任务且设备可用：

- 优先跑带 `@Smoke` 的过滤（`standard`）；`full` 跑模块内全部 androidTest。
- Hilt：`@HiltAndroidTest` + `HiltAndroidRule`；runner 须在 `defaultConfig.testInstrumentationRunner` 配置。
- Compose / Espresso 见 [references/compose-ui-testing.md](references/compose-ui-testing.md)。

仪器化命令示例：

```text
.\gradlew.bat :app:connectedDebugAndroidTest -Pandroid.testInstrumentationRunnerArguments.annotation=Smoke
```

（注解类名以工程为准；无 Smoke 则去掉 `-P` 过滤。）

### 6. 旅程轨（可选）

- 存在 `.maestro/` 且 profile=`full` 或传入 `maestro_flows`：`maestro test <path> --format junit --output ...`
- UI Automator 类 E2E 在 androidTest 内，随设备轨执行（见 [references/uiautomator-and-e2e.md](references/uiautomator-and-e2e.md)）。

### 7. 裁决与输出

1. 聚合退出码与 JUnit（脚本）：

```powershell
.cursor/skills/android-automated-testing/scripts/aggregate-results.ps1 -ProjectRoot <path> -RunDir <run-dir>
```

2. 填写 [templates/test-run-result.schema.json](templates/test-run-result.schema.json) 实例 → `test-run-result.json`
3. 按 [templates/test-run-summary.md](templates/test-run-summary.md) 写 `test-run-summary.md`
4. **blocking=true** 时：`status` 为 `failed` 或 `degraded`（若策略不允许 degraded 放行）→ 不得声称 verify 通过
5. 向用户返回：摘要 + 两文件路径 + 首个失败用例的栈

## 失败诊断（按需）

仪器化 / Maestro 失败且需定位节点时，读 [references/android-cli-diagnostics.md](references/android-cli-diagnostics.md)：`android layout`、`android screen capture`、`adb logcat`。

分类树：[references/failure-triage.md](references/failure-triage.md)。

## 禁止事项

- 为通过而删断言、改期望、盲目更新全部 screenshot baseline（须用户明确「批准更新 golden」）
- 关闭测试源集、`-x test` 逃避
- 绑定特定需求仓目录、`evidence.yaml` 格式或任意 test Agent 名称
- 在已有 `modules` 入参时用 git diff 重写计划

## 能力分层（速查）

| 层级 | 验证什么 | 典型技术 |
|------|----------|----------|
| 单元 | 业务逻辑 | JUnit, MockK |
| UI 行为 | 交互与状态 | Compose Test, Espresso, Robolectric |
| 视觉 | UI 还原 | Paparazzi, Roborazzi, AGP screenshot suite, Compose Preview Screenshot |
| 仪器化 | 真机/模拟器 UI | androidTest + Compose/Espresso |
| 系统边界 E2E | 通知、权限、跨 App | UI Automator |
| 黑盒旅程 | 用户路径 YAML | Maestro |

## AI Native verify 调用示例

```yaml
verify:
  - skill: android-automated-testing
    params:
      profile: standard
      blocking: true
      modules: [":app"]
```

对话：`使用 android-automated-testing，profile=full，blocking=true。`

## 延伸阅读

| 主题 | 文件 |
|------|------|
| 调用方契约与 JSON schema | [references/caller-contract.md](references/caller-contract.md) |
| profile 与 task 映射 | [references/profiles-and-run-plan.md](references/profiles-and-run-plan.md) |
| Gradle 探测 | [references/stack-detection.md](references/stack-detection.md) |
| Compose / Espresso | [references/compose-ui-testing.md](references/compose-ui-testing.md) |
| 截图与 UI 还原 | [references/screenshot-golden.md](references/screenshot-golden.md) |
| UI Automator / Maestro | [references/uiautomator-and-e2e.md](references/uiautomator-and-e2e.md) |
| Android CLI | [references/android-cli-diagnostics.md](references/android-cli-diagnostics.md) |
| 失败分类 | [references/failure-triage.md](references/failure-triage.md) |
| 缺基建时 | [references/setup-delegation.md](references/setup-delegation.md) |