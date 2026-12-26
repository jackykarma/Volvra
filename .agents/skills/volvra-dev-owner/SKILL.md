---
name: volvra-dev-owner
description: 启动 Volvra 产品化工程团队 Owner，负责代码调查、技术方案、功能开发、缺陷修复或重构。
---

# 启动产品化工程团队 Owner

用宿主的子 Agent 工具在独立上下文中启动 `volvra-dev-owner`。在 Codex 中调用 `spawn_agent`，指定 `agent_type="volvra-dev-owner"`。若当前已是该 Owner，按自身定义执行，不要再次启动自己。

传递用户的任务、项目路径、相关材料和技术约束。写清授权范围，保留用户对只读调查、可改文件和提交的限制。

由 Owner 按自身定义选择技能。等待并转达结果和待确认事项，将用户答复交回原 Owner。若无法启动指定 Agent，说明原因，不用通用 Agent 代替。
