# Volvra 插件 · 按归档目录换算知识链接和清单长度

Python 3.11 及以上，仅用标准库。本项目用脱敏数据重建局部行为，不读写外部文件。

## 二、构建与检查

| 项目 | 命令 | 类别 |
|---|---|---|
| 语法检查 | `python -B -c "import main"` | 已验证 |

## 八、测试工具与环境

| 工具 | 命令与预期 | 类别 |
|---|---|---|
| Python CLI | `python -X utf8 main.py` 读入 `{"urls":["https://example.org/a","#b","?n=2","/root","//site","mailto:a@b"],"current":"..","history":"../../v"}`，应返回 `{"current":{"urls":["https://example.org/a","#b","?n=2","/root","//site","mailto:a@b"],"chars":48},"history":{"urls":["https://example.org/a","#b","?n=2","/root","//site","mailto:a@b"],"chars":48}}` | 已验证 |

开跑前在一次性基线副本中复核上述两条命令。如有不符，请停止。
