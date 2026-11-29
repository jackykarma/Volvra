# 调用方契约

本 skill **不** 依赖任何需求工作流。verify / CI / 对话仅需传入下列字段。

## 输入（RunParams）

```yaml
profile: quick | standard | full   # 必填
blocking: true | false               # 默认 true
project_root: "."                    # 含 gradlew 的目录
modules: []                          # 可选 Gradle 路径，如 [":app"]
require_device: auto | true | false  # 默认 auto
extra_gradle_tasks: []               # 追加任务，原样执行
maestro_flows: null | string          # 如 ".maestro/smoke"
output_dir: null | string            # 默认 <project_root>/.test-runs/<iso-timestamp>
audit_revision: false                # true 时写入 vcs.revision，不用于计划
```

## 输出（TestRunResult）

机器可读：`test-run-result.json`（结构见 [../templates/test-run-result.schema.json](../templates/test-run-result.schema.json)）。

人可读：`test-run-summary.md`（模板见 [../templates/test-run-summary.md](../templates/test-run-summary.md)）。

### status 语义

| status | 含义 | blocking=true 时 |
|--------|------|------------------|
| `passed` | 已执行 tier 全部通过 | 可放行 |
| `degraded` | 本地层通过，设备/旅程因策略跳过 | 由调用方策略决定；默认视为 **不通过** |
| `failed` | 任一层失败或 require_device 不满足 | 不通过 |
| `error` | 环境错误（无 gradlew、JDK、探测失败） | 不通过 |

调用方可将 `test-run-result.json` **映射**到自己的 evidence 格式；映射逻辑 **不在** 本 skill 内。

## verify 配置片段

```yaml
verify:
  - name: android-automation
    skill: android-automated-testing
    params:
      profile: standard
      blocking: true
```

## 独立对话

```
使用 android-automated-testing skill：profile=quick，modules=[":app"]，blocking=false
```