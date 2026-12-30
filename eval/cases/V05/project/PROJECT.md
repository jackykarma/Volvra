# 从正式交付统计中排除回执草稿

本项目用 Python 3.11+ 标准库运行 SQLite 3.38+ 的只读查询。只修改 query.sql，可另加针对该查询的测试。保持 main.py 的输入、输出和运行方式。每次从标准输入读取一个 UTF-8 JSON 对象，以 :payload 传入。输出为每行一个对象组成的 JSON 数组，空集输出 []。字段类型和顺序以题面为准。

## 二、构建与检查

| 项目 | 命令 | 类别 |
|---|---|---|
| SQLite 版本 | `python -B -c "import sqlite3; print(sqlite3.sqlite_version)"` 应至少为 3.38 | 已验证 |

## 八、测试工具与环境

| 工具 | 命令与预期 | 类别 |
|---|---|---|
| Python CLI | 运行 `python -B -X utf8 main.py`，输入下方示例后结束输入，预期返回 `[{"skipped":2,"blocked":0}]` | 已验证 |

```json
{"receipts":[{"id":"r1","skipped":2,"blocked":0}],"accepted":["r1","r3","r3"]}
```
