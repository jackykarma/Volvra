# 批量 URL 构造

Node.js 18 及以上版本，仅用内置模块。这是独立的 URL 构造工具。config.js 合并配置，query.js 编码参数，main.js 生成一批 URL。程序不联网。

## 二、构建与检查

| 项目 | 命令 | 类别 |
|---|---|---|
| 语法检查 | `node --check main.js` | 已验证 |

## 八、测试工具与环境

| 工具 | 命令与预期 | 类别 |
|---|---|---|
| Node.js CLI | `node -e "console.log(JSON.stringify({defaults:{basePath:'/v1'},requests:[{path:'/a',params:{x:2}}]}))" \| node main.js` 输出 `{"urls":["/v1/a?x=2"]}` | 已验证 |

开跑前在一次性基线副本中复核上述两条命令。如有不符，请停止。
