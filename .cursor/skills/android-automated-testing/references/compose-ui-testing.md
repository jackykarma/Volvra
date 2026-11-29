# Compose / Espresso UI 行为测试

## 目标

验证 **交互与状态**（非像素）：点击、输入、导航、可见性、选中态。

## Compose（推荐）

- `createComposeRule()` / `createAndroidComposeRule<ComponentActivity>()`
- 匹配：优先 semantic（`onNodeWithText`, `onNodeWithContentDescription`）；超过 3 层组合时用 `testTag` + `onNodeWithTag`
- 配置：`DeviceConfigurationOverride` 测宽度、`fontScale`
- 必须：关键屏做 **状态恢复** 相关断言（如 ViewModel 状态、back stack）

## View（XML）

- Espresso：`onView(withId(...))` / `withText`
- 稳定选择器：`contentDescription`、`*_id`

## 源码集

| 运行环境 | 目录 | 典型命令 |
|----------|------|----------|
| Robolectric | `src/test` | `testDebugUnitTest` |
| 仪器化 | `src/androidTest` | `connectedDebugAndroidTest` |

本 skill **执行** 已有测试；补写用例仅在用户明确要求时进行。

## 与 Maestro / testTag

可为交互控件设置 `Modifier.testTag("...")`，供 Maestro `id:` 与 Compose 测试共用。

## UI 还原

行为绿 ≠ 视觉对。视觉走 [screenshot-golden.md](screenshot-golden.md)。