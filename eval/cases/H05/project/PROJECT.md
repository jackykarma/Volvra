# 花店订单 · 在订单列表切换金额顺序

Node.js 20 及以上，仅用内置模块。本项目用脱敏数据重建局部行为，不读写外部文件。

## 二、构建与检查

| 项目 | 命令 | 类别 |
|---|---|---|
| 语法检查 | `node --check main.js` | 已验证 |

## 八、测试工具与环境

| 工具 | 命令与预期 | 类别 |
|---|---|---|
| Node.js CLI | `node main.js` 读入 `{"orders":[{"id":"09","total_cents":100,"status":"open"},{"id":"12","total_cents":9,"status":"sent"},{"id":"03","total_cents":30,"status":"open"},{"id":"02","total_cents":9,"status":"open"}],"actions":[{"status":"open"}]}`，应返回 `[{"mode":"original","ids":["09","12","03","02"]},{"mode":"original","ids":["09","03","02"]}]` | 已验证 |

开跑前在一次性基线副本中复核上述两条命令。如有不符，请停止。
