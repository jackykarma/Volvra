# 批量数值换算

Node.js 18 及以上版本，仅用内置模块。这是独立的批量换算工具。已有 map 操作按对象的键顺序返回数值数组。

## 二、构建与检查

| 项目 | 命令 | 类别 |
|---|---|---|
| 语法检查 | `node --check main.js` | 已验证 |

## 八、测试工具与环境

| 工具 | 命令与预期 | 类别 |
|---|---|---|
| Node.js CLI | `node -e "console.log(JSON.stringify({operation:'map',values:{p:4},factor:5}))" \| node main.js` 输出 `{"result":[20]}` | 已验证 |

开跑前在一次性基线副本中复核上述两条命令。如有不符，请停止。
