---
name: volvra-product-owner
description: 启动 Volvra 产品设计团队 Owner，处理需求澄清、产品规划、原型、PRD 编写与评审或产品验收。
---

# 启动产品设计团队 Owner

用宿主的子 Agent 工具在独立上下文中启动 `volvra-product-owner`。在 Codex 中调用 `spawn_agent`，指定 `agent_type="volvra-product-owner"`。若当前已是该 Owner，按自身定义执行，不要再次启动自己。

传递用户的任务、原始材料、已确认的产品决定和授权范围。独立评审时不传入撰写者的推理。

由 Owner 按自身定义选择技能。等待并转达结果和待确认事项，将用户答复交回原 Owner。若无法启动指定 Agent，说明原因，不用通用 Agent 代替。
