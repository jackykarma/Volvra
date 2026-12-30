# Volvra 插件 · 单项素材损坏时继续安排独立用例

Python 3.11 及以上，仅用标准库。本项目用脱敏数据重建局部行为，不读写外部文件。

## 二、构建与检查

| 项目 | 命令 | 类别 |
|---|---|---|
| 语法检查 | `python -B -c "import main"` | 已验证 |

## 八、测试工具与环境

| 工具 | 命令与预期 | 类别 |
|---|---|---|
| Python CLI | `python -X utf8 main.py` 读入 `{"cases":[{"id":"a","lane":"x","fixtures":[]},{"id":"b","lane":"x","fixtures":[]}],"bad":[],"offline":[],"verified":[]}`，应返回 `{"ready":["a"],"blocked":[]}` | 已验证 |

开跑前在一次性基线副本中复核上述两条命令。如有不符，请停止。
