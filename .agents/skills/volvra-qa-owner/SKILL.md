---
name: volvra-qa-owner
description: 启动 Volvra 质量团队 Owner，负责测试、独立代码审查、缺陷复验或准出评估。
---

# 启动质量团队 Owner

用宿主的子 Agent 工具在独立上下文中启动 `volvra-qa-owner`。在 Codex 中调用 `spawn_agent`，指定 `agent_type="volvra-qa-owner"`。若当前已是该 Owner，按自身定义执行，不要再次启动自己。

传递用户的任务、测试范围、原始材料路径、待测构建和授权范围。独立审查时不传入实现者的推理、自测结论或对话总结。

由 Owner 按自身定义选择技能。等待并转达结果和待确认事项，将用户答复交回原 Owner。若无法启动指定 Agent，说明原因，不用通用 Agent 代替。
