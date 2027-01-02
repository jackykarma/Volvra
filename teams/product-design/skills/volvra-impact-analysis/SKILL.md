---
name: volvra-impact-analysis
description: 存量影响与变更评估。改动已有产品前核实现状、影响和不变项。对已确认的范围、承诺或取舍，比较基线与拟改版本，判断是否重开和重新确认。
---

# 存量影响与变更评估

- 设计前查旧行为、依赖或 `coverage.parallel` 派发影响分析时，读[存量影响](references/impact.md)。并行任务只交 `findings`，独立调用按约定交 `volvra-impact-analysis.md`。
- 已经确认的承诺可能变化，或要求比较新旧稿时，读[变更评估](references/change.md)。核实确认版本、条款差异、影响与重开条件，保留 `volvra-change-assessment.md`。新项目的已确认承诺也适用。
- 同时满足时复用有效现状证据，先核影响再判变更。缺少基线就标明缺口，不能据此断言无需确认。分析不改原件，不自行批准变更。流程内按总控的修订与返工路径继续。
