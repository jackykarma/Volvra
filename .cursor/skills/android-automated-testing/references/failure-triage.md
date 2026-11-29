# 失败分类

Agent 在首个失败上标注 `failure_category`，便于 verify 展示。

## 决策树

```
Gradle 退出码非 0
├─ 编译 / 配置错误 → build_or_config
├─ 单元断言失败 → unit_assertion
├─ Compose/Espresso 未找到节点 → ui_selector
│   ├─ 无 testTag → missing_test_tag
│   └─ 时序 → ui_flaky
├─ 截图 diff → screenshot_regression
│   ├─ 有意 UI 变更待批准 → screenshot_needs_approval
│   └─ 真回归 → screenshot_regression
├─ 仪器化
│   ├─ Hilt / runner → hilt_instrumentation
│   ├─ 超时 → instrumented_timeout
│   └─ 崩溃 → instrumented_crash
├─ Maestro → maestro_flow
└─ 无设备但 require_device=true → no_device
```

## 建议动作（摘要）

| 类别 | 动作 |
|------|------|
| `ui_selector` | `android layout`；查 testTag |
| `screenshot_regression` | 展示 diff；用户批准后再 record |
| `hilt_instrumentation` | 查 runner、`@HiltAndroidTest` |
| `instrumented_crash` | logcat 栈 |
| `ui_flaky` | 单独重跑；仍失败再查 idling |

## 禁止

- 未获批准 bulk 更新 golden
- 删除失败用例