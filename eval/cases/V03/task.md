恢复取证时不能丢掉已知失败。输入包含目标构建号 build 和事件数组 events。每项有 build、kind（cmd 命令或 ui 断言）、code（0 通过、1 失败、null 未完成）。同一目标构建的两类事件合并计算。输出一行 status，既有成功又有失败为 unstable，仅有失败为 failed，仅有成功为 passed，缺少确定结果为 unverified。
