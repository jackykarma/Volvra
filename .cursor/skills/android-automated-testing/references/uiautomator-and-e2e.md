# UI Automator 与 E2E

## UI Automator 是什么

`androidx.test.uiautomator`：通过 **无障碍树** 跨进程操作 UI，**无需** 在被测 App 内嵌 test API。

### 适用

- 系统 UI：通知抽屉、权限对话框、最近任务
- 跨 App 流程
- edge-to-edge 与系统栏交互

### 不适用

- 替代 Compose 细粒度断言（慢、脆弱）
- 占日常 UI 回归主体（应 < 全流程 ~5%）

放在 `src/androidTest`，随 `connected*AndroidTest` 执行。

## Maestro（可选黑盒）

- 目录：`.maestro/*.yaml`
- 安装：`curl -fsSL https://get.maestro.mobile.dev | bash`
- 执行：`maestro test .maestro/smoke --format junit --output <run-dir>/maestro-report.xml`
- 选择器：优先 `id:`（对齐 `testID` / `testTag`），其次稳定文案
- `launchApp` + `clearState: true` 保证确定性

本 skill 在 `profile=full` 或传入 `maestro_flows` 时执行。

## 与 profile

| Profile | UI Automator（androidTest） | Maestro |
|---------|------------------------------|---------|
| quick | 否 | 否 |
| standard | 仅 Smoke 注解类（若存在） | 否 |
| full | 全量 androidTest | 有流则跑 |