---
name: volvra-requirement-analysis
description: 需求分析与澄清。拆解需求原话、纪要和方案，核查非功能需求，按依赖澄清规则和验收缺口。适合单独分析、专项质量要求或带着用户逐项问清。独立挑战和评审另行派发。
---

# 需求分析与澄清

按当前任务读取相应分支。流程内以 `coverage.step` 和本项 `focus` 为准。单独委托只交要求的结果。

| 任务 | 读取并执行 | 交付 |
| --- | --- | --- |
| 原话、方案、用户任务，或 `focus=analysis` | [需求分析](references/analysis.md) | 分开事实、决定、建议、假设和问题，按需维护 `requirement-analysis.md` |
| 质量要求或 `focus=nonfunctional` | [非功能需求](references/nonfunctional.md) | 核实 17 类要求的适用性、依据、验证方法和缺口。技术可行性交工程团队 |
| 澄清、追问、评审后补问，或 `step=clarify` | [澄清与记录](references/clarification.md) | 合并有效问题，按授权处理，保留 `requirement-clarification.md` 和已派发的覆盖记录 |

- `challenge` 阶段同一入口可以有两个不同的 `focus`。分派时只执行收到的任务，返回 `findings`。收到 `combine_analysis` 时按 `parallel` 逐项核对，一次读取原件，分别保留两类结论和存量影响。不得按入口名丢弃第二项，也不代替独立挑战。
- `clarify` 阶段按澄清记录核对八个维度、九类异常和非功能要求，缺什么补什么。独立调用缺少分析时先读分析分支。已有材料能回答的直接引出处。只有 Owner 更新共享记录，验收条件交 `volvra-acceptance-criteria`，写稿前交独立完整性评审。
- 未派发 `focus` 的旧单和流程外任务按实际委托选择。只要求分析时列出疑问即可，不擅自启动澄清或写稿。
