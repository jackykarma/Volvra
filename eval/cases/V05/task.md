正式统计误计入了未提交的回执。receipts 中的每条回执有唯一字符串 id 和两个非负整数 skipped、blocked。只有 id 出现在 accepted 字符串数组中的回执才计入，同一个编号多次被接受也只计算一次。返回一行，列名 skipped、blocked 分别为两项总数。没有已接收记录时两项都返回整数 0。
