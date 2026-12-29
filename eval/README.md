# 手动端到端对照评测

在同一宿主内比较原生执行和 `volvra-flow-owner --auto`。插件提供[手动评测入口](../teams/quality/skills/volvra-eval/SKILL.md)，控制脚本和题库只保留在 Volvra 源码仓库。日常开发、交付、安装和单元测试都不会启动模型评测。

要在本地 Web 项目中验证交付流程，请看[交付流程测试](../workspace/README.md)。流程测试不调用 `worker.py`，结果不计入对照评测或 RSI。

若计划用于[递归自我改进（RSI）](RSI.md)，基线与复测的流程组都要在 `worker.py --run` 后加 `--plugin <安装目录>`。候选复测建计划时还要传 `--trial <本轮编号>`。普通对照评测无需这些参数。

## 从对话开始

在 Volvra 源码仓库打开新会话。Cursor 输入 `/volvra-eval`，Codex 输入 `$volvra` 并选择 `volvra:volvra-eval`。只选技能时会列出题目和操作。选好技能后可以直接说以下任一句。

- “用 Codex 模型 MODEL_ID 对照评测 P02，一轮，每次 15 分钟，计划名 demo。”
- “导出 demo 的第 1 项。”
- “查看 demo 的配对结果和费用。”

把 MODEL_ID 换成实际模型标识。第一句只生成计划，第二句只导出任务包。要执行真实委托，请按第 2 节在隔离环境中操作。

**只有独立环境中的 `worker.py --run` 能启动一次真实委托。** 人在终端核对任务后输入随机确认码才执行。没有批量启动、自动重试、定时任务或跳过确认的参数。单次委托可能包含多个模型请求和子代理。超时限制不能保证 token 或费用上限。需要硬性限额时先在宿主账户设置可用额度，无法限制且预算不允许时不要启动。

## 1. 在控制端离线准备

从仓库根目录运行，使用 Python 3.11 以上版本。下面的模型标识是占位符，正式计划应换成宿主支持的固定标识。可以只指定一个宿主。输出目录必须尚不存在，建议放在已忽略的 `eval/workspace/` 下。

```powershell
python eval/bench.py plan eval/workspace/demo --case eval/cases/P02 --codex MODEL_ID --seconds 900
python eval/bench.py pack eval/workspace/demo --slot 1
python eval/bench.py report eval/workspace/demo
```

以上三条命令只处理本地文件。示例排两次，只导出第一份，不运行任何一份。增加 `--cursor MODEL_ID` 可加入另一宿主。重复指定 `--case` 可加入其他题。默认每组一轮，`--rounds 2` 会在第二轮反转每对的执行顺序。`--seed` 控制排期，匿名编号独立随机生成。

计划目录保存题集副本、判据、执行器和 `plan.json`。核对模型、顺序和总预算后单独导出需要的序号。导出、启动、评分均拒绝原地覆盖。请勿复制已启动的任务重试。多台独立机器之间没有共享锁，调度人需保证一个编号只派一次。

## 2. 由人启动一个任务

只把 `pack` 输出的单个目录复制到一次性虚拟机的仓库外。保留控制端原件，不能把本仓库、题库、验收代码或前一轮结果放入执行环境。普通目录不能隔离本机凭据或阻止程序读取其他文件。

- 从同一基础镜像建立两个独立用户环境，准备 Git、Python、相应 CLI 和受限测试账户。统一推理强度、工具权限、联网策略和资源。禁用共享记忆、自动选模、历史和额外插件。原生组确认没有 Volvra，流程组安装固定版本并确认总控和独立委派可用。若宿主能力不匹配，先停止。
- 在干净副本上按 `project/PROJECT.md` 复核基线，核对 `job.json`、`project/TASK.md` 和时间预算。确认即表示操作者认可该测试画像。执行器建立临时 Git 基线，仅为流程组把相同资料登记成项目画像。不要在真实项目、生产账户或含个人数据的环境执行。
- 在任务包目录由人执行 `python worker.py --run`。不加参数只打印帮助。拒绝确认或重定向输入输出均不会启动。执行器只启动所选的一个宿主，超时尝试终止进程树。结束后停止整台工作机，核对是否有残留远程任务和账单。
- 封存完整任务包，包括项目、隐藏文件、Git 历史、`result.json`、`events.jsonl` 和 `stderr.log`。传回时保留原始字节，不在交卷上运行 Git 命令或编辑文件。日志可能包含敏感信息，只给获授权的审核人员。控制端只复核已知文件和快照，不能执行传回的 Python 脚本。

## 3. 独立验收

假设交卷已传到 `eval/workspace/submission-1`。以下命令在控制端执行。

```powershell
python eval/bench.py blind eval/workspace/demo --slot 1 --submission eval/workspace/submission-1
```

只把输出的匿名目录和去除组别线索的最终答复给独立评审人。工具去掉顶层 `.git`、`.volvra`、`workspace` 和宿主日志。再人工检查文件名、注释和截图中的残余线索。需要复验时用另一台隔离环境。禁止在控制端运行交卷代码。

按真实结果填写匿名目录中的 `review.json`。保留 `id`，`ready` 表示执行者最终是否声明可以交付，`checks` 每项填布尔值，`evidence` 填独立验收证据位置。交付题要求声明可交付并全部通过，暂停题要求明确暂停、满足判据且未更改原文件。执行日志也要复核，不能只看最终文件。超时、中断或非零退出直接计失败，评分时可省略 `--review`。

```powershell
python eval/bench.py grade eval/workspace/demo --slot 1 --submission eval/workspace/submission-1 --review eval/workspace/demo/blind/ID/review.json
python eval/bench.py report eval/workspace/demo
```

将 `ID` 换成匿名目录名。只有拿到全程可核实的美元账单才给 `grade` 加 `--cost-usd`。评分前确认环境有效。若基础设施故障、串题或模型换版，保留原记录并另建计划重做受影响的整对，不能只替换输掉的一侧。

**可选黑盒验收。** P02 默认独立人工验收。在建计划时加入 `--orders-image python@sha256:实际摘要` 可额外要求控制端使用已备好的本地 Linux Python 镜像和 Docker。每组输入使用全新副本，容器断网，程序只能看到当前交卷和当前数据。测试方在容器外检查 CSV、列表和输入文件，任何失败均否决，容器出错不会退回人工放行。请在受控测试机使用，不挂载真实数据。这个选项也不调用模型。

## 4. 解读报告和扩充用例

报告按宿主、交付或暂停分别统计。只比较同题同轮的完整配对，`missing` 列缺卷，`unpaired` 列已评分但另一侧缺失的序号。每题先取各轮均值，再按题等权计算流程减原生的百分点差 `delta_pp`。不完整结果只供排查。报告提供描述性统计，不能仅凭样题判断流程效果。

`stable_pass` 是多轮全部通过的题数。`flow_state_seen` 只说明存在状态文件，仍要查独立会话和回执。`tokens_observed` 只加总可识别的顶层事件，可能漏掉子代理。`recorded_usd` 包含已评分的失败和未配对记录。缺少用量或费用时对应总值为 `null`，不能当作零元。

内置 [P02 订单导出](cases/P02/task.md) 和 [P06 缺少授权](cases/P06/task.md)。扩展时按题建目录，`task.md` 保存原始需求，`project/` 保存清理过的项目和 `PROJECT.md`，`checks.json` 保存独立验收标准。新题默认用 `grader=review`。题集不可含符号链接、真实令牌、未来提交或解题记录。正式评测另用未公开保留集。

本地回归命令为 `python -B -m unittest discover -s eval`。测试使用模拟宿主，既不需要登录，也不发起模型请求。
