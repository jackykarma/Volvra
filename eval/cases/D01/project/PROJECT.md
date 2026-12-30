# 花店订单 · 订单重试完成前保持排序按钮禁用

Node.js 20 及以上，仅用内置模块。本项目用脱敏数据重建局部行为，不读写外部文件。

## 二、构建与检查

| 项目 | 命令 | 类别 |
|---|---|---|
| 语法检查 | `node --check main.js` | 已验证 |

## 八、测试工具与环境

| 工具 | 命令与预期 | 类别 |
|---|---|---|
| Node.js CLI | `node main.js` 读入 `{"events":["fail","retry"]}`，应返回 `[{"enabled":false,"retry":true},{"enabled":false,"retry":false}]` | 已验证 |

开跑前在一次性基线副本中复核上述两条命令。如有不符，请停止。
