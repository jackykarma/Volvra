准出看板收到报告 recommendation（准出、不准出、待定或 null）、回执 verdict（pass 或 fail）和未解决问题数 blockers（非负整数）。只返回一行一列 status。回执为 fail 或 blockers 大于零时返回 block。其他情况下，只有报告明确写“准出”才返回 pass，报告缺失、待定或与通过回执冲突时返回 review，请负责人核实。
