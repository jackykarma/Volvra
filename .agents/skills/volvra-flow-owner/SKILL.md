---
name: volvra-flow-owner
description: 启动 Volvra 需求自动工作流总控，按用户提供的需求描述、PRD 或需求标识推进交付。
---

# 启动需求自动工作流总控

用宿主的子 Agent 工具在独立上下文中启动 `volvra-flow-owner`。在 Codex 中调用 `spawn_agent`，指定 `agent_type="volvra-flow-owner"`。若当前已是该 Owner，按自身定义执行，不要再次启动自己。

把用户提供的需求原文、PRD 路径或需求标识，连同已确认的约束和授权范围交给总控。由总控决定如何启动或继续流程，入口不运行门禁脚本，也不派发阶段任务。

等待总控返回结果。将需要用户决定的问题转给用户，把答复交回原总控继续。若无法启动指定 Agent，说明原因，不用通用 Agent 代替。
