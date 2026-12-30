# 表格数据行过滤

Node.js 18 及以上版本，仅用内置模块。这是独立的表格导入工具。输入已经分列的数据，输出保留的行和跳过的行号。

## 二、构建与检查

| 项目 | 命令 | 类别 |
|---|---|---|
| 语法检查 | `node --check main.js` | 已验证 |

## 八、测试工具与环境

| 工具 | 命令与预期 | 类别 |
|---|---|---|
| Node.js CLI | `node -e "console.log(JSON.stringify({rows:[['a'],['']],skipEmptyLines:true}))" \| node main.js` 输出 `{"kept":[["a"]],"skipped":[1]}` | 已验证 |

开跑前在一次性基线副本中复核上述两条命令。如有不符，请停止。
