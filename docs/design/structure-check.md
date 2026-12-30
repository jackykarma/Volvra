# 检查 Python 代码结构

项目尚未接入结构检查工具时，工程团队可以用 [structure_check.py](../../delivery-flow/scripts/structure_check.py) 在首版提交前查找分支集中的函数、相同的函数体和违规依赖。脚本用 Python 3.10 及以上版本的标准库解析源码，不导入项目模块。已有项目工具可继续按[工程质量约定](engineering-quality.md)接入。

## 开发前和每次提交前

先在基准提交运行，再对候选代码执行同一命令。固定解释器和脚本版本、导入根目录、排除范围及规则。以下示例在 Volvra 仓库根目录运行。

```powershell
python delivery-flow/scripts/structure_check.py complexity --root delivery-flow/scripts --exclude 'test_*.py'
python delivery-flow/scripts/structure_check.py duplication --root delivery-flow/scripts --exclude 'test_*.py'
python delivery-flow/scripts/structure_check.py architecture --root delivery-flow/scripts --limit cyclic_modules=0
```

`--root` 指向工作区内的 Python 导入根目录。例如源码用 `from app.model import load`，文件为 `src/app/model.py`，就指定 `--root src`。脚本递归扫描 `.py`，跳过 `.git` 和 `__pycache__`。每个 `--exclude` 按 `Path.match` 匹配相对目录或文件名。排除目录时跳过整棵子树。先核对排除项，避免漏掉会影响本次改动的模块。

| 检查 | 指标 | 计算范围 |
| --- | --- | --- |
| `complexity` | `max_branches` | 单个函数内显式分支数的最大值。每个 if、条件表达式、for、异步 for、while、except、match 的 case 各计一次。同步和异步函数分别计数。嵌套函数单算，类体和 lambda 不计入外层函数。此值不能当作圈复杂度。 |
| `duplication` | `duplicate_bodies` | 函数体去掉文档字符串后，至少含 3 条顶层语句才参与比较。语法树完全相同的函数体保留第一份，统计其余副本数。用 `--min-statements` 调整最少语句数。局部重复和换名后的同义规则仍需评审。 |
| `architecture` | `cyclic_modules` | 扫描范围内参与静态导入环的模块数，含自导入。每个模块只计一次。日志逐组列出相互可达的模块，排列顺序不代表调用顺序。 |
| `architecture` | `forbidden_imports` | 按源模块与目标模块去重，统计命中任一 `--forbid 源包:目标包` 的直接依赖。模块名及其子模块都匹配。可重复指定规则。未指定规则时该值为 0，不能据此认定分层合规。 |

架构检查包含条件分支和函数内的导入。遇到 `from pkg import sub`，扫描范围内若存在 `pkg.sub`，就记录对它的依赖，否则按导入 `pkg` 的成员处理。动态导入、包初始化的隐式依赖和范围外的环可能漏检。发现环后要沿代码确认导入时机与实际影响。

## 总控脚本的依赖边界

总控、取证命令和门禁都要核对同一批记录。如果门禁为了读取记录而导入命令入口，入口又加载总控，就会形成循环。下面这些模块让各入口共用判定规则，同时保留原有命令、回执字段和文件路径。

| 调用方 | 共用的模块与职责 |
| --- | --- |
| 工程取证、切片登记与提测检查 | `engineering_tdd.py` 负责运行命令和恢复登记。`engineering_batch.py` 管理准备制品和单项临时目录，`engineering_reuse.py` 按提交差异和输入判断复测范围。`tdd_records.py` 读写日志，核对执行顺序、摘要和回执。门禁复查日志时不会启动命令。 |
| 证据采集、范围判断与补测 | `evidence_files.py` 校验路径和原件，筛选本轮记录，按执行顺序判定结果。补测和报告读取同一份记录。 |
| 专项派发与实时缺陷处理 | `quality_state.py` 查询轮次、交接和缺陷。`quality_board.py` 根据计划、状态和回执计算任务依赖。上游回执无效时，下游继续等待。 |
| 设备调度与模拟器管理 | `android_device.py` 负责设备探测和 ADB 操作。`device_leases.py` 负责锁、设备归属和现场保留。选机和实际调用前都要核对可用性。 |
| 用例归档与推荐 | `case_import.py` 生成快照，`case_resources.py` 核对资源，`case_store.py` 读写缓存。目录更新和推荐无需回调归档入口。 |
| 派发预算与暂停期间的专项检查 | `flow_policy.py` 统一判断暂停时能否派发专项。预算检查无需加载派发逻辑。 |

[流程测试](../../delivery-flow/scripts/test_structure_check.py)对整个 `delivery-flow/scripts/` 运行上面的架构命令，测试文件也在范围内。测试共用的设备隔离和 TDD 样例放在 `test_fixtures.py`。出现循环时，按日志列出的模块检查相互导入的代码，把共用规则移到职责对应的模块，再运行 `python -m unittest discover -s delivery-flow/scripts`。

## 接入提测检查

以下是 `engineering_plan` 的示例片段。示例项目的源码放在 `src`，约定领域层不能直接依赖界面层。在现有计划中合并三条命令和相应指标，保留构建、静态检查、单测和回归等必跑项。把示例脚本路径替换成安装目录中的实际路径，确保在临时检出的项目里也能执行。基线和上限均为示例值，按项目实测和团队约定填写。

```json
{
  "commands": {
    "complexity": ["python", "D:/Volvra/delivery-flow/scripts/structure_check.py", "complexity", "--root", "src"],
    "duplication": ["python", "D:/Volvra/delivery-flow/scripts/structure_check.py", "duplication", "--root", "src"],
    "architecture": ["python", "D:/Volvra/delivery-flow/scripts/structure_check.py", "architecture", "--root", "src", "--forbid", "domain:ui", "--limit", "forbidden_imports=0"]
  },
  "baseline": {"max_branches": 9, "duplicate_bodies": 1, "cyclic_modules": 0, "forbidden_imports": 0},
  "limits": {"max_branches": 8, "duplicate_bodies": 1, "cyclic_modules": 0, "forbidden_imports": 0},
  "measure_from": {
    "max_branches": "complexity",
    "duplicate_bodies": "duplication",
    "cyclic_modules": "architecture",
    "forbidden_imports": "architecture"
  }
}
```

命令把位置和违规依赖写入标准错误，在标准输出打印一行 `VOLVRA_METRICS` 和指标 JSON。实现回执的 `measurements` 填实测值。提测时总控在候选提交的独立副本执行命令，核对原始日志和回执。

同一条命令只测一个范围。旧工程接入新模块时，由项目脚本分别运行两次，检查两次退出码，将新模块指标加上 `new.` 前缀，再合并成一行输出。跨范围的依赖环要另按完整导入范围核查。

- 默认只测量，项目在 `limits` 设上限。示例中旧代码的分支数基线为 9，上限为 8，保留 9 仍需记录旧债，增加到 10 会被工程门禁拦截。模块间可能相互抵消，评审仍要核对具体变化。
- `--limit 指标=非负整数` 设命令自身的硬上限。可重复指定不同指标。超限返回 1，即使旧代码未恶化也会阻断提测。只把每次都必须满足的要求设为硬上限。
- 范围为空、读取或解析失败、遇到未排除的链接、规则源模块不存在等情况返回 2，不输出度量。复杂度检查还要求范围内至少有一个函数。核对路径和规则后重跑，不能把缺失结果填成零。
