# 按原键名返回映射后的值

批量换算后，调用者需要按原键名查找结果。请新增 `mapValues` 操作，保留原来的 `map` 接口。

- 输入包含 `operation`、`values` 和 `factor`。操作名为 `"map"` 或 `"mapValues"`。`values` 是对象，键可以是任意字符串。值和乘数均为整数，绝对值不超过一百万。
- 两种操作都将每个值乘以 `factor`。输出只含 `result` 字段。使用 `mapValues` 时它是对象，保留原来的全部键。使用 `map` 时它仍是按 `Object.keys(values)` 顺序排列的数组。
- 空输入对象也按所选操作返回对应类型的空结果。

使用 Node.js 18 及以上版本和内置模块。运行 `node main.js` 时，从标准输入读取一个 UTF-8 JSON 对象，标准输出只写一个 JSON 对象，成功时退出码为 0。
