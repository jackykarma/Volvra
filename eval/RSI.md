# Volvra 递归自我改进（RSI）

RSI 从失败项提出一条改进建议，生成可单独评测的技能补丁。复测证实目标改善且没有回归，下一轮才沿用这条修改。实验只写新目录，不改当前源码、已安装的插件、题库或评分规则。

在可信的 Volvra 源码仓库根目录使用 Python 3.11 及以上版本。控制器和实验数据不随插件安装。安装新版插件后也可点名 `volvra-rsi` 手动操作。

## 离线试跑

```powershell
python eval/rsi.py routes eval/workspace/routes-demo
python eval/rsi.py report eval/workspace/routes-demo
```

`routes` 读 [stages.json](../delivery-flow/stages.json)，检查每个阶段的标识和 `skills` 列出的基础技能名是否以行内代码的形式出现在对应 Owner 正文中。每轮补一个阶段的索引，自动复查全部阶段。不改派发规则、审批条件或门禁。检查通过只表示引用齐全，不能证明模型选对了技能或交付质量提高。

实验目录必须是新目录。默认最多测试 6 个候选，连续 2 次没有改善就停。开始时可用 `--limit` 和 `--patience` 调整，两者取值均为 1 至 20。

## 用真实结果改进技能

### 质量盲测

按[质量技能盲测说明](../teams/quality/eval/README.md)收集基线答卷。固定模型、工具权限、预算和执行环境，用一个不含凭据的标识记录这组条件。示例用 `qa-v1`，每个版本独立答两轮。

```powershell
python eval/rsi.py start eval/workspace/qa-demo --profile qa-v1 --sheets before-1.json before-2.json
```

控制器用原题库重新评分，区分漏检、误报和归因错误。它从预设的复核步骤中选择一条，补到对应技能。题面、答案、评审原话和交卷代码都不会写入补丁。

出现 `awaiting_evidence` 后，从报告读取 `pending.trial` 和 `pending.patch`。第一轮的文件在 `000/` 下。复制该轮 `questions/1.json`、`questions/2.json` 到独立答题环境。只提供相应技能，改过的用同轮 `skills/<技能名>/SKILL.md`，其他技能用原基线。不得给答题人实验报告、差异、历史答卷或评分器。每份题在新会话完成，只填 `answer` 和 `reason`，保留 `rsi_ticket`。不要直接编辑实验目录里的空白题。

```powershell
$trial = (python eval/rsi.py report eval/workspace/qa-demo | ConvertFrom-Json).pending.trial
python eval/rsi.py advance eval/workspace/qa-demo --trial $trial --profile qa-v1 --sheets after-1.json after-2.json
```

每次按原顺序传入相同轮数。控制器核对题集、选项、票据和环境标识。按题号排序后，答案和理由完全相同的整份答卷视为重复。票据和标识不能证明执行者确实独立，评审人仍需核对环境记录和答题依据。

### 端到端评测

按[手动对照评测](README.md)建立基线计划，独立验收并完成全部评分。**从基线开始，流程组每次执行都要核对安装目录。** 在一次性隔离环境中，由人在对应任务包目录运行以下命令。将路径替换成该环境实际使用的插件根目录，目录中应有 `skills/`、`teams/` 和 `delivery-flow/`。

```powershell
python worker.py --run --plugin "隔离环境中的插件根目录"
```

原生组继续使用 `python worker.py --run`，不安装 Volvra。每项都由本人核对后输入随机确认码，可能产生费用。执行器比较安装目录两份技能内容，去掉安装器注释后记录摘要。控制器只接受与基线或本轮候选一致的技能摘要。旧计划缺少摘要时仍可用 `bench.py report` 查看，不能用来选优。

```powershell
python eval/rsi.py start eval/workspace/flow-demo --bench eval/workspace/before
$trial = (python eval/rsi.py report eval/workspace/flow-demo | ConvertFrom-Json).pending.trial
python eval/bench.py plan eval/workspace/after --trial $trial --case eval/cases/P02 --case eval/cases/P06 --codex MODEL_ID --seconds 900
```

示例中的题目、模型和时限须与基线相同。固定题目顺序、宿主、CLI 版本、轮数、种子、执行器和判卷配置。新计划生成后，先在独立的干净源码副本上应用本轮累计补丁，再通过仓库安装脚本为隔离环境构建插件。只将安装副本交给流程组，不能把控制端仓库、评测记录和判据带进执行环境。确认宿主实际加载了指定插件，摘要只能校验指定目录的内容。

全部重新评分后，在原控制端执行以下命令。

```powershell
python eval/rsi.py advance eval/workspace/flow-demo --trial $trial --bench eval/workspace/after
```

端到端按宿主、题目和轮次核对原生与流程配对，只用流程组结果判断候选。交付题通过时还要有流程状态记录。未按要求暂停、误停、证据不足、超时或执行中断会触发不同的流程总控复核建议。如果确认是基础设施故障，保留记录，排除故障后另建实验。需要同时验证两种能力时，在 `start` 和每次 `advance` 都传 `--bench`、`--profile` 和 `--sheets`。

## 如何决定去留

每次 `advance` 都与当前最佳版本逐项比较。目标中至少有一项从失败变为通过，且没有新增失败、失败类别改变、原本稳定的盲测出现分歧或新增验收条件失败，才保留候选。已有失败题中的每条判据也参与检查。任一项回归均否决总分增长。失败时从上一个最佳版本尝试另一条规则，不会叠加失败的修改。

| 字段 | 含义 |
| --- | --- |
| `best`、`best_patch` | 最佳版本和相对实验目录的累计补丁。版本 0 为原基线，没有补丁 |
| `findings` | 最佳版本仍未通过的项目，优先处理错误放行和漏检 |
| `history` | 每轮父版本、通过数、目标改善项、回归项和取舍 |
| `pending` | 下一轮待测编号、假设、补丁和技能摘要。为空时无需再测 |
| `status` | `all_passed` 全部通过，`limit` 已达轮数上限，`stalled` 连续未改善，`exhausted` 规则用尽，`rolled_back` 已撤回 |

复测每次只验证一个候选。不要把同一批题反复调优后的分数当作泛化能力。合入前另用未参与选择的保留题集独立验收，并复核新增指令是否与既有规则冲突。

## 查阅、试用与撤回

每次操作追加一个编号目录。用 `report` 重放记录并核对源码和补丁。实验中不要改动基线。换版后需要查看原始结论，可读最后一轮的 `report.json`。保留可信的原始答卷、计划和验收证据，目录内的摘要用于发现误改，不能防止整套记录被替换。

```powershell
python eval/rsi.py report eval/workspace/qa-demo
python eval/rsi.py rollback eval/workspace/qa-demo
```

`rollback` 撤回最近一次保留，取消待测候选并停止实验。可重复撤回至基线。历史补丁和证据保留。实验没有改变安装或源码，回滚也不会改动这两处。

每份补丁都相对原始源码。若要在独立副本中试用，只选一份累计补丁，先检查再应用。以下命令中的 `$patch` 为控制端给出的补丁绝对路径。撤销已应用的补丁前，先确认副本没有其他相关改动。Windows 上先核对文件换行和 Git 配置。对 LF 副本可用 `git -c core.autocrlf=false apply`，对 CRLF 副本可用 `git -c core.autocrlf=true apply`。检查、应用和撤销要保持一致，避免换行被转换。

```powershell
git apply --check $patch
git apply $patch
```

```powershell
git apply --reverse --check $patch
git apply --reverse $patch
```
