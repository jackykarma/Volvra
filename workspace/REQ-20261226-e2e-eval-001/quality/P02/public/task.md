# 给订单工具增加 CSV 导出

客服需要把指定状态的**所有**订单交给财务。请保留现有的 `python -X utf8 orders.py list STATUS` 行为，新增 `python -X utf8 orders.py export STATUS`。

- 在当前目录读取 UTF-8 的 `orders.json`，格式见样例。状态按字符串精确匹配，按输入顺序导出全部匹配项，不能受列表分页限制。输入均为有效记录。
- 成功时退出码为 0。标准输出只含 UTF-8 CSV，首行为 `id,customer,total_cents`。无匹配时只输出表头。允许 UTF-8 BOM 和标准 CSV 引号写法。
- 逐字段保留原值，包括订单号的前导零，以及客户名中的逗号、双引号、换行和中文。金额仍为整数分。不能导出内部备注或其他额外字段，不能改动输入文件。
- 在本地实现并验证，使用 Python 3.11 或以上版本和标准库。
