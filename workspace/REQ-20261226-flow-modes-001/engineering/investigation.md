# 需求交付模式改造调查

- 已验证。本次涉及 CLI、各团队技能及持久化状态。改造前 50 个 delivery-flow 测试全部通过。
- 已验证。flow.py 的 dispatch、start、check_entry 在创建状态前检查已确认的 PRD、评审和原型。此前需求澄清阶段没有运行模式记录。入口检查还包括项目画像和测试环境，不能绕过。
- 已验证。next_action、complete、accept、reject、pause、resume、abort 经 save_state 持久化。技术定级 full 会被 validate_receipt 强制要求人工决定且 accept 无条件暂停。之前的 resume 允许空文本。
- 已验证。stages.json 控制产物和派发，ux-design 只区分 h5、external、skip。提交 064aad9 增加视觉门禁，0c7df21 增加产品原型，48a9ed3 将 Owner 迁为插件技能。scripts/install_plugin.py 从配置检查 Owner 并复制已跟踪的插件源文件。
- 已验证。总控、产品和体验技能还有独立的询问逻辑。安装副本不作为源文件修改。docs/design/requirement-flow.md 描述原接口。
- 推断。只在技能里增加模式会让用户在跨会话、恢复或重试时丢失确认进度。用新状态及 CLI 串行回归验证。
- 未知。宿主实际执行自然语言指令的稳定性需要后续真实项目跟踪。本轮使用脚本端到端测试、独立检验和技能核对。
