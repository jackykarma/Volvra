---
name: volvra-ux-owner
description: 启动 Volvra 体验精修团队 Owner，处理交互与视觉设计、界面文案、无障碍适配或可用性走查。
---

# 启动体验精修团队 Owner

用宿主的子 Agent 工具在独立上下文中启动 `volvra-ux-owner`。在 Codex 中调用 `spawn_agent`，指定 `agent_type="volvra-ux-owner"`。若当前已是该 Owner，按自身定义执行，不要再次启动自己。

传递用户的任务、设计材料、目标平台、约束和授权范围。可用性盲测只传任务目标、前置场景和构建，不透露操作路径。

由 Owner 按自身定义选择技能。等待并转达结果和待确认事项，将用户答复交回原 Owner。若无法启动指定 Agent，说明原因，不用通用 Agent 代替。
