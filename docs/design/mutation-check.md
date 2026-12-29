# 用变异测试检查关键断言

假设回收站应在删除满 30 天时清理。只验证第 29 和第 31 天，即使开发者把 `>= 30` 写成 `> 30`，测试仍然通过。开发期间就可以在副本中改错这个运算符，确认第 30 天的断言能发现偏差。

## 设计时选定范围

从关键规则的错误实现对照表中选少量会改变用户结果的错误，例如提前删除或越过数量上限。核对具体条件、对应的测试和运行预算。优先使用项目已有的变异测试工具。Python 项目可以用 [mutation_check.py](../../delivery-flow/scripts/mutation_check.py) 检查比较运算符，脚本只依赖标准库。

在 [工程检查计划](engineering-quality.md) 的 `engineering_plan.commands` 中按需加一项。保留必跑项和原有豁免。未选择 `mutation` 无需申请豁免，登记后必须通过。示例中的路径换成当前插件脚本的绝对路径。若项目自带检查脚本，也可以用项目内的相对路径。

```json
{
  "mutation": ["python", "D:/Volvra/delivery-flow/scripts/mutation_check.py", "retention.py", "--line", "2", "--test", "test_retention.Retention.test_boundary"]
}
```

## 首版提交前先运行

以下两个文件位于临时示例项目的根目录。只对可信项目和隔离样本运行。测试仍能使用宿主权限访问绝对路径和外部服务，先核对依赖、写入范围和日志内容。

`retention.py`

```python
def expired(days):
    return days >= 30
```

`test_retention.py`

```python
import unittest
from retention import expired

class Retention(unittest.TestCase):
    def test_boundary(self):
        self.assertFalse(expired(29))
        self.assertTrue(expired(30))
```

先按原规则完成测试驱动开发，再从目标项目根目录运行已选命令。

```powershell
python D:/Volvra/delivery-flow/scripts/mutation_check.py retention.py --line 2 --test test_retention.Retention.test_boundary
```

脚本分别在新临时副本中运行原版、逐个变异和原版复测。每轮只翻转一个运算符，日志列出文件、行列、改动、失败用例和断言摘要。副本跳过 Git 元数据、`.venv`、Python 字节码缓存、符号链接和 Windows 重解析点。子进程以隔离模式启动，优先从副本根目录导入模块，不依赖外部 `PYTHONPATH`。大项目应预估复制成本。

- 输入一个项目内的相对 `.py` 路径。`--test` 指定 unittest 用例、类或模块的点分名称，可重复。
- `--line` 指定行号，可重复。省略时检查整份文件。每个指定行都要包含匹配的运算符。`--operator boundary` 对调 `<` 与 `<=`、`>` 与 `>=`。`--operator equality` 对调 `==` 与 `!=`。默认选两类。
- `--limit` 默认 8，范围 1 到 32。超出预算时先缩小范围。`--timeout` 是单次测试的超时秒数，默认 30，范围 1 到 300。提测仍受整项工程检查超时限制。

| 退出码 | 结果与处理 |
| --- | --- |
| 0 | 每个选定的变异都触发了断言失败，原版前后均通过。独立评审核对失败原因和选点是否合理。 |
| 1 | 至少一处变异后测试仍通过，日志标记 `survived`。例如将示例中的 30 天断言改为 31 天就会漏掉边界。检查输入和断言，补测后重跑。 |
| 2 | 范围无效、基线失败、空跑、跳过、预期失败、环境错误、超时或两次运行的用例不一致。查明原因后重跑。 |

等价变异可能不影响行为。调整检查范围时先说明依据，按 `revise tech` 修订已登记的计划。变异检查只覆盖选定错误，保留原有的测试先行、并发反例和真实入口验证。

## 提测时再次取证

独立工程评审通过后，在目标项目根目录执行计划中的原命令。总控从待提测提交检出独立副本，并按轮次归档结果。

```powershell
python D:/Volvra/delivery-flow/scripts/flow.py engineering-check REQ-20261226-trash-retention-001 --kind mutation --environment "Windows Python 3.12" -- python D:/Volvra/delivery-flow/scripts/mutation_check.py retention.py --line 2 --test test_retention.Retention.test_boundary
```

其他语言的项目可用自有脚本包装变异工具。先确认原版测试实际通过，再从工具报告统计选中的变异总数和被有效断言识别的数量。若有超时、编译错误、跳过或未识别的变异，须返回非零。日志中单独输出一行摘要，例如 `VOLVRA_MUTATION {"total":2,"killed":2}`。工程门禁要求退出码为 0，摘要唯一，两个计数均为正整数且相等。评审者仍需核查原始报告和未选范围。
