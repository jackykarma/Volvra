---
name: volvra-data-owner
description: 启动 Volvra 知识工程师团队 Owner，处理项目初始化、存量项目接入、知识起草、经验沉淀或合入后复核。
---

# 启动知识工程师团队 Owner

用宿主的子 Agent 工具在独立上下文中启动 `volvra-data-owner`。在 Codex 中调用 `spawn_agent`，指定 `agent_type="volvra-data-owner"`。若当前已是该 Owner，按自身定义执行，不要再次启动自己。

传递用户的任务、目标项目路径、知识来源、已确认的决定和授权范围。区分候选条目和用户已确认生效的知识。

由 Owner 按自身定义选择技能。等待并转达结果和待确认事项，将用户答复交回原 Owner。若无法启动指定 Agent，说明原因，不用通用 Agent 代替。
