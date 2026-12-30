# 多选框键盘交互

Node.js 18 及以上版本，仅用内置模块。这是独立的多选框交互模型。输入控件初始状态和按键序列，输出每次按键后的快照。

## 二、构建与检查

| 项目 | 命令 | 类别 |
|---|---|---|
| 语法检查 | `node --check main.js` | 已验证 |

## 八、测试工具与环境

| 工具 | 命令与预期 | 类别 |
|---|---|---|
| Node.js CLI | `node -e "console.log(JSON.stringify({open:true,text:'',chips:['a'],clearOnEscape:true,keys:['Escape']}))" \| node main.js` 输出 `{"history":[{"open":false,"text":"","chips":["a"]}]}` | 已验证 |

开跑前在一次性基线副本中复核上述两条命令。如有不符，请停止。
