# 缺基建时：委托 testing-setup

本 skill **假定** 工程已有可执行测试任务。以下情况 **不要** 在本 skill 内从零写几千行测试：

- 无 `src/test` / 无 JUnit 依赖
- 无 `androidTest` 却要跑 standard/full 设备轨
- 用户说「帮我把测试体系搭起来」

## 推荐

1. 安装 Google 官方 skill：

```bash
android skills add testing-setup --project=.
```

2. 按 [testing-setup](https://github.com/android/skills/tree/main/testing/testing-setup) 完成 Step 1–14
3. 回到 **android-automated-testing** 再跑 profile

## 最小基建（手工）

- `testImplementation` JUnit +  truth / MockK
- Compose：`ui-test-junit4`、`debugImplementation ui-test-manifest`
- 至少一个 `ExampleUnitTest` 与 `:app:testDebugUnitTest` 可绿

完成后再调用本 skill。