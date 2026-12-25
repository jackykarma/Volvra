# 更新日志

版本号遵循语义化版本 `MAJOR.MINOR.PATCH`，以根目录 `VERSION` 为准。升版用 `python scripts/plugin_version.py bump <major|minor|patch>`，它会把 `[Unreleased]` 下的条目移到新版本标题下。

## [Unreleased]

### 新增

- 质量团队新增技能 `volvra-formal-verification`（形式化验证），覆盖高风险不变量的模型检测、SMT 求解与属性测试，并写明结论的界限与阴性对照要求；质量团队 Owner 补充对应的路由规则

### 变更

- `volvra-visual-design` 新增第 0 步：新项目出视觉稿前必须先确认视觉来源（提供参考、指定风格或完全自由发挥），未确认不出稿
- `volvra-ux-owner` 将新项目视觉来源确认列为交给人决定的事项

### 修复

- Cursor、Claude Code 插件清单的 `author` 改为 `limao`，并统一脚本与示例文件头中的版权方和作者

## [0.1.0] - 2026-12-25

### 新增

- 产品设计、体验精修、产品化工程、质量四个团队 Owner 及其技能、标准与评测
- 需求自动工作流总控 `volvra-flow-owner`，阶段配置 `stages.json` 和门禁脚本 `flow.py`
- Cursor、Claude Code、Codex 三份插件清单，版本号由 `VERSION` 统一管理
