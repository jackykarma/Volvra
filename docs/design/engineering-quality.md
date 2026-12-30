# 工程代码质量与提测门禁

工程检查默认从本地仓库独立克隆。受限 Windows 进程改用原生 Git bundle 导出当前提交，核对 HEAD 与待测提交一致后在需求目录的随机临时子目录里独立检出。提交变化即停止，检查结束清理副本。创建临时目录时先尝试私有权限，受限 Windows 令牌被拒绝时才继承指定工作目录权限，不改变宿主权限。

目标是让接手的人知道改哪里、怎样证明改对了，以及哪些地方不能动。所有新需求都走本页流程。旧需求的状态中没有 `engineering`，继续按原回执交付。半自动和全自动使用同一组门禁。

## 1. 登记项目基线

首次接入时，在目标项目根目录调用 [`volvra-project-init`](../../delivery-flow/skills/volvra-project-init/SKILL.md)。它先运行 `flow.py preflight`，再根据实际代码和已有画像协调数据与工程团队。只想检查时可单独运行 `preflight`，无需需求编号。

项目条件不满足时，`prepare`、准备阶段的 `next`、`preflight` 和启动失败的输出会给出 `project_setup`。`skill` 和 `skill_path` 指向初始化入口，`blocks` 列出阻断项。`new` 和 `existing` 分别列出两条路径的专业技能。`init` 命令只补知识库模板。需求总控按同一入口补齐项目条件，保留原需求标识和模式。

| 项目 | 开工前 | 代码质量基线 |
| --- | --- | --- |
| 尚无代码 | 初始化阶段（`new_phase=configuration`）只登记平台、知识来源和测试环境，保留候选画像。首个需求入口材料通过检查后（`new_phase=baseline`）再选型，由工程团队验证骨架，数据团队实测并提交确认后的画像 | 核对技术栈、平台入口、构建、启动、基础测试、静态检查和适用的指标上限 |
| 已有代码 | 首次用 `volvra-project-onboarding` 接入，改已有代码时带 `--existing-code`，核对实际写入方、消费者和回归基线 | 按相同配置和范围测出当前值。记录历史超限原因，防止继续恶化 |
| 旧系统接入新模块 | 调查宿主和接入点。技术方案的 `design_guards.scope` 填 `mixed`，新模块单独检查 | 宿主按已有基线衡量，新模块用 `new.` 前缀单列。如 `depth` 与 `new.depth` |

确认后的画像应已提交，记录基线提交、工具版本、命令、阈值、技术债负责人和处理条件。工具不可用时写明具体缺口。缺少必要授权时按[流程约定](requirement-flow.md)暂停。已有骨架只补齐本次需要的路径，避免重复初始化。

## 2. 设计阶段固定检查计划

项目有现成工具时优先沿用。缺少相应工具的 Python 项目可以接入[代码结构检查](structure-check.md)。核心规则还可以在 `commands` 增加[变异检查](mutation-check.md) `mutation`。未选用时无需填豁免，选用后必须在提测提交上通过。开发时先跑选定的反例，避免到提测才发现测试识别不了错误。

`tech-design` 按[技术方案约定](design-guards.md)定级，使用 `volvra-code-design` 形成 `engineering/code-design.md`。以下各字段单独一行。用具体的下一次改动比较方案，说明引入模式、沿用已有实现或直接写条件分支的取舍。

```text
职责边界：清理任务筛选记录，仓储独占删除标记的修改权。
简化备选：两种保留期只差天数，使用同一个日期比较函数，增加保留期只需改配置。
并发与时序：恢复可能发生在扫描后、执行清理前。
共享状态：清理和恢复共用回收站记录及其版本。
原子边界：仓储事务按版本和删除标记争取清理权，失败时保留原件。
取消与恢复：提交前取消则回滚，提交后按记录状态恢复，重复执行不重复删除。
验证方法：控制两种任务的先后，分别断言原件、索引和写入次数。
```

所有定级都填回执顶层 `executor` 和 `engineering_plan`。不涉及并发时在“并发与时序”说明依据，省略共享状态、原子边界、取消与恢复。涉及并发至少为标准级，还需通过独立方案评审和质量挑战。涉及用户原件按红线定级。下面只展示一个存量项目的计划，命令对应目标仓库自有脚本。按目标项目替换，不要照抄或运行不明命令。

```json
{
  "executor": "design-session-12",
  "engineering_plan": {
    "standard": "沿用项目检查配置。对照画像基线，按清理模块内单个函数的最大嵌套层数衡量。",
    "baseline": {"nesting": 5},
    "limits": {"nesting": 4},
    "concurrency": true,
    "commands": {
      "build": ["python", "tools/build.py"],
      "static": ["python", "tools/lint_changed.py"],
      "unit": ["python", "-m", "unittest", "discover", "-s", "tests"],
      "regression": ["python", "tools/smoke.py"],
      "complexity": ["python", "tools/complexity.py"]
    },
    "measure_from": {"nesting": "complexity"},
    "exemptions": {
      "duplication": "项目尚无重复检测器，评审时逐处对照日期比较逻辑。",
      "architecture": "单模块项目，在评审中核对写入方和导入方向。"
    }
  }
}
```

- 构建、静态分析、全量单测和回归或冒烟四项必跑。复杂度、重复和架构检查各自配置命令，缺项在 `exemptions` 逐项说明原因和替代办法。已有工具按项目门槛设退出码，静态检查新增阻塞必须非零。命令参数逐项填写，避免凭据进入回执或原始日志。
- 选至少一个能反映改动范围的非负数值指标。`baseline`、`limits` 和实现或修复回执的 `measurements` 必须使用同一组指标名，单位和统计范围也要保持一致。新建部分的 `baseline` 填 0，表示不继承存量额度。已有代码超过项目上限时只允许持平或下降。不能用代码行数替代职责判断，或靠拆小函数绕过设计问题。
- `measure_from` 可将指标绑定到已登记的检查命令。每个被绑定的命令只输出一行度量 JSON，例如 `VOLVRA_METRICS {"nesting": 4}`。同一命令负责多个指标时，将数值合写在这一行。漏写、重复输出或与作者填报值不一致都会阻断提测。未绑定的指标由作者测量，在简化报告注明口径、命令和依据，评审者独立复核。改动关键方案或检查计划时先 `revise tech`。

## 3. 实现或修复

有 `engineering.trace` 时先按[首版实现查漏](engineering-trace.md)预检。下文示例展示 TDD 取证字段，新单每个切片还需填写 `clauses`、`paths` 和 `counterexample`。首版逐条核对验收要求，后续按本次修改的文件核对关联条款。

派发 `engineering.slices` 时，先在技术方案回执提交[切片计划](slice-plan.md)，由技术评审核对 `slice_review`。每轮处于实现或修复阶段时，须在编码前运行 `trace <编号> --register <草稿>`，再按下文取证。下例只展示 TDD 字段，实际回执保留登记时的 `slice`、`points` 和适用的 `integrations`。用于保护已有行为的 `kind=regression` 先跑 `baseline`，最终跑 `verify`，不能替代缺陷回归的红灯。

按[编码标准 D7](../../teams/product-engineering/standards/coding-and-test-standard.md)执行测试驱动开发（TDD）。存量行为缺少保护时先补特征测试。新增行为、行为变更和缺陷修复按可观察的行为切片。每片只改到测试通过，随后用 `volvra-code-simplification` 简化并复测，再用 `volvra-code-review` 自审。

### 每个切片怎样留证

新需求的工程状态带有 `tdd_version=1`。收到 `engineering.tdd` 时，在目标项目的需求分支上用以下命令取证。旧状态没有此标志，沿用原回执。示例从插件仓库调用，项目路径、测试标识和测试命令按实际情况替换。先核对命令可信，输出中不得含凭据或用户原件。

```powershell
$tdd = "delivery-flow/scripts/engineering_tdd.py"
$rid = "REQ-20261226-trash-retention-001"
$case = "test_keep_day_29"
$run = @("python", "-m", "unittest", "-v", "tests.test_retention.Retention.test_keep_day_29")

# 写好测试，尚未改实现。打开返回的 log，核对目标断言确实失败。
python $tdd --root D:/Product $rid red $case -- @run
# 写最少实现后，用原命令验证通过。
python $tdd --root D:/Product $rid green $case -- @run
# 简化、自审并提交后，在干净提交上按原命令复测这一项。
python $tdd --root D:/Product $rid verify $case -- @run
```

脚本在目标工作区直接执行指定命令，记录原退出码。红灯必须来自目标断言失败。首次运行已通过、找不到用例、跳过、环境或编译错误都要先查清原因。绿灯和复测要求命令返回 0，且目标用例实际通过。跳过、预期失败和意外成功（如 `expected failure`、`XFAIL`、`XPASS`）均不算通过。脚本保留日志，发现这类结果时返回非零，提交回执时再次核对。

三次使用同一测试标识和参数，开启详细输出，让日志含独立的测试标识。简化未改代码也要复测。重跑上一步后须重跑后续步骤。收到 `engineering.tdd.efficiency` 时，按[批量执行与证据复用](test-execution.md)在同一批次共用一次构建。提交变化后运行 `trace <编号> --reuse`，在最终提交实跑待复测项。未启用复用时，仍在最终提交上复测本轮全部切片。

每次只运行目标用例。比如 unittest 使用完整的模块、类和方法名，pytest 使用 `tests/test_retention.py::test_keep_day_29`。另跑全量测试。unittest 的红灯日志须显示只跑了一个用例，且 `FAIL` 详情属于该用例。测试准备出错、用例通过但其他测试失败，都不能作为红灯。其他框架也要核对目标用例与失败详情的对应关系。

误填标识且该标识下的命令从未启动时，改用正确标识重新采集即可。失败日志保留供复查，误填的标识不用写进回执。命令一旦启动，该切片就不能漏报。超时或重跑失败时，需查明原因并按顺序重新验证。

在 `implementation` 或 `fix` 通过回执的顶层填 `tdd`，逐片写明行为、唯一的测试标识及红灯日志中的断言原文。缺陷仍需逐单交 [fixes](quality-gates.md)，每单的 `regression` 对应一个走完三步的 `test`。

```json
{
  "tdd": [
    {"behavior": "删除后第 29 天仍保留照片", "test": "test_keep_day_29", "failure": "AssertionError: False is not true"}
  ]
}
```

纯重构与例外同样要交 `behavior` 和 `test`，另填下表的 `kind`，省略 `failure`。三类例外还要填 `reason`，说明适用范围和替代验证的依据。涉及状态、数据、接口或业务判断的变更单独走红灯、绿灯和复测。修复不能用例外或纯重构代替回归测试。

| kind | 范围 | 执行方式 |
| --- | --- | --- |
| `refactor` | 只调整结构，行为不变 | 改前用 `baseline` 运行特征测试，提交后用 `verify` 重跑，均须通过 |
| `visual` | 只变外观 | 用 `alternative` 执行截图比对等视觉检查 |
| `scaffold` | 空骨架，不含业务规则 | 用 `alternative` 验证构建和启动 |
| `spike` | 不进入交付代码的隔离实验 | 用 `alternative` 复跑实验，保留条件和观察结果 |

替代验证也须在最终提交上通过。命令、退出码、测试标识、阶段、修订、轮次及日志摘要随流程状态保存。原始输出在需求目录的 `engineering/tdd/r<修订>-<轮次>/<序号>.log`。红灯和绿灯可在开发中采集，最终复测绑定完整提交。脚本核对顺序、原文和摘要，独立评审者还要对照差异核实切片是否完整、失败原因是否正确、断言是否被削弱。记录本身无法证明第一次编辑实现的时点。

同一需求一次只跑一条 TDD 命令。脚本先预留日志编号，再启动测试。若本轮有未登记的日志，脚本会在启动下一条命令前停止，门禁也不会沿用上次成功。确认原进程已退出，核对日志、提交和可能产生的副作用后，运行以下命令。

```powershell
python $tdd --root D:/Product $rid recover
```

`recover` 只补登记本轮下一条原件，不执行测试。重复恢复不会新增记录。新日志的摘要覆盖命令、结果和输出。若只剩预留记录，返回 `interrupted`。旧日志缺少摘要或最终提交已变化时，返回 `unverified`。遇到这两种标记，核对现场后重新执行该步骤和后续步骤。日志损坏或序号不连续时，先找回原件，不能删除记录来沿用旧结果。

### 最终复测先失败后通过

新单的 `engineering.tdd.unstable` 列出本轮同一测试、同一提交、同一命令和阶段先失败后通过的记录。仅统计 `verify` 和 `alternative`。超时、输出无法核实也要查明原因。预期失败的红灯、开发中的绿灯、没有启动的命令和不同提交分开处理。最近一次仍失败时不能交通过。

### 补充诊断与专项复验

首次分流写入 `engineering.stability_version=1` 的新单，以 `engineering.stability` 为准。先读 `recheck` 中的失败序号、日志、最后通过序号和连续通过记录。它保留本轮不同候选提交的失败。已分流的旧单继续按原派发执行。

在实现或修复阶段，连续复测用原来的 `verify` 或 `alternative` 命令。另开诊断时用 `diagnostic` 绑定已登记的测试名、实际命令、当前干净提交和原始输出。诊断日志要包含测试名和真实结果。诊断通过不能代替正式验证。排除原因后，用 `recheck` 重放本轮该测试最后一次正式命令，不能另传命令。例如在项目根目录运行以下命令。

```powershell
python $tdd $rid diagnostic Player.resume -- python tools/probe.py Player.resume
python $tdd $rid recheck Player.resume
```

`recheck` 在同一提交最多执行两次，失败即停。每次单独校验资源、预算、状态和提交。只复验该测试，不增加开发轮次。原测试使用批量准备时，脚本重建一次准备环境，两次验证共用同一批制品。修复后在最终提交复验原失败项，其他项按[复测范围](test-execution.md#提交后确认复测范围)执行。

流程也读取本需求 `checks/` 和 `engineering/diagnostics/` 下的 UTF-8 `.log`。首次 `trace --register` 记录已有日志的摘要，后续补登不重置。脚本在新增或改变的日志中查找含完整测试名和逐例结果的同一行，如 `FAILED Player.resume`、`Player.resume ... ok` 或 `Player.resume passed=1 skipped=0 failed=0`。同一文件中失败优先。外部记录不证明执行命令或提交，无法自动识别的格式、其他目录的结果和专用仪器必须走 `diagnostic`。每次实测使用新文件，保留原件。已绑定的日志被改写或删除时先恢复原件。

例如正式复测通过后，另一次测量超时。即使之后的外部日志通过，仍要用原命令复测。将 `recheck` 给出的全部失败序号、失败日志相对路径和最后一次通过的序号写入该测试的 `instability`，说明原因及实际结果。没有正式或诊断命令失败时 `failed` 填空数组。没有外部失败时 `logs` 可省略。

| `category` | 交审前需要的证据 |
| --- | --- |
| `product` 产品行为错误 | 修复实现，用 `base` 指明失败候选的完整提交号，`fix_path` 指向本测试关联且实际修改的实现文件。在新提交验证原反例。 |
| `test` 测试或仪器错误 | 同样核对 `base`、`fix_path` 与修复差异。另在 `negative_control` 写清注入错误后原断言仍能检出的证据。 |
| `environment` 环境波动 | 在 `control` 说明改变的环境条件和保持不变的条件。同一提交、同一正式命令连续通过至少两次。 |
| `unknown` 原因未明 | 保留失败，补采诊断。单次通过、重启后恢复或仅超出少量时间都不足以归因。 |

以下样例中，记录 32、33 及补充日志均显示设备队列争用。解除占用后，记录 36、37 在同一提交连续通过。

```json
{
  "instability": {
    "category": "environment",
    "failed": [32, 33],
    "logs": ["checks/warm/attempt-3.log"],
    "passed": 37,
    "cause": "设备排队记录显示前一个任务未释放设备，三次均在取得设备前超时",
    "control": "保留原安装包、样本和时限，前一任务释放设备后重试",
    "evidence": "记录 36、37 均只结束一次，进度与时长同时保存"
  }
}
```

测试登记不接受事后改绑。编号对不上、原件损坏或漏填说明时，`trace --check` 和正式回执都不会通过。脚本核实记录及其关联，独立评审者核实归因、测量方法和断言。交审后又出现新的诊断失败时，评审者须退回核查。

### 提交工程报告

提交代码后在回执填实际 `executor`、完整 `commit` 和 `measurements`，例如 `{"nesting": 4}`。

| 文件 | 独占行字段 |
| --- | --- |
| `engineering/simplification.md` | 提交号、结论（已简化或无需简化）、改动（含保留理由）、验证（简化前后行为和指标依据） |
| `engineering/volvra-code-review.md` | 提交号、结论（可合入或不可合入）。涉及并发时另写“并发验证”，列出可控顺序和断言 |

报告字段用“字段名：内容”。各报告提交号都写完整 SHA。作者自审尚需修改时先解决再交通过。未解决的 P0、P1 不能随通过回执提交。候选构建、工程评审、提测和下游验证均针对同一提交。除 `workspace/` 流程材料外，代码、测试和配置必须已提交。

## 4. 独立工程代码评审

新单退回稳定性问题时，在 `findings` 的阻塞项中附上 `"stability": {"category": "test", "tests": ["Player.resume"]}`。原因未明用 `unknown`。同一修订内，`engineering.stability.required` 保留未关闭问题的原测试与条款，下一轮须在最终提交连续通过两次。评审者按 `review.scope` 决定[专项复验范围](incremental-delivery.md#稳定性专项复验)，按原编号填写 `resolved`。混有其他阻塞项时不能只验测试脚本。

若派发的 `engineering.evidence_review` 非空，按测试名对照 `engineering.slices.design_risks`、提交差异、失败与通过日志逐项核实。一个测试关联多个风险或同时出现波动时，一次说明各个判断。回执顶层可写 `"evidence_review": {"test_cancel": "复测记录 37 显示撤权后写入次数为零，重开仍为原分数"}`。通过与退回都须覆盖本轮全部待核测试，防止局部返工后漏查。证据不足时写清缺口并用 `findings` 登记阻塞项。不得把原因说明当作通过证明。

总控单独派发 `engineering-review`，仅传指定材料和实际提交。由未参与设计、实现或前轮工程代码评审的新会话执行，填真实 `executor` 和 `isolation=isolated`。无法隔离时提交 `needs-human`。脚本可查标识复用，宿主负责真正隔离上下文。评审者需核查检查命令是否真实覆盖目标模块、是否漏跑用例，不能仅凭退出码判断测试充分。

首轮在 `engineering/engineering-review.md` 分行填写提交号、评审结论（通过或需修改）、可读性、职责与依赖、简化空间、修改成本、并发与扩展。五项均附具体依据。首轮和复验中，任何必查项未核查都不能通过。阻塞项必须退回，允许延期的技术债记录负责人和重评条件。每项以稳定编号在正文引用，回执示例如下。

```json
{
  "findings": [
    {
      "id": "ENG-01",
      "level": "blocker",
      "location": "Cleaner.purge 的删除分支",
      "evidence": "扫描后发生恢复，仍按过期列表删除文件。",
      "change": "删除前在事务内核对版本与状态。",
      "benefit": "保留已恢复文件。",
      "risk": "事务范围过大会影响恢复延迟。",
      "verify": "暂停扫描、恢复、再清理，断言文件仍可打开。"
    }
  ]
}
```

同一需求修订内，首个候选提交做一次完整工程评审。`review.mode=verify` 时核对原问题、修复差异及当前提交的测试证据。报告写完整提交号、唯一评审结论和 `复验范围` 一行，逐项注明改动和核查依据，省去首轮五项。

收到 `review.scope` 时按 `coverage` 确定范围。首轮及全局、高风险或归属不明的改动按 `requirement` 评审，从需求基线核对累计改动的完整影响。`delta` 从上次评审提交 `review.previous_commit` 起，检查 `changed` 列出的路径、直接涉及的模块 `direct` 和受调用关系或共享数据影响的模块 `indirect`。缺少可靠差异时核对整版提交。

`findings` 只列新问题，无新增填空列表。`level=debt` 另填 `owner` 和 `trigger`。复审在报告里逐项引用编号，回执顶层用 `"resolved": {"ENG-01": "新提交在两种交错顺序下都保留了恢复成功的原件"}` 记录复验。未结阻塞不能因漏写而消失。独立工程评审通过后，QA 仍要在隔离上下文中执行风险审查和复验。

## 5. 合入检查、执行取证和工程自测

只在 `build-check` 执行。先核对主干变化。若合入会改变代码，退回原工程阶段，交新提交验证差异。确认命令可信、项目授权和执行环境后，按 `engineering.commands` 每次显式传入一条命令。以下示例假定从插件仓库调用。

```powershell
python delivery-flow/scripts/flow.py --root D:/Product engineering-check REQ-20261226-trash-retention-001 --kind unit --environment "Windows Python 3.12" -- python -m unittest discover -s tests
```

每项从待提测提交创建独立的临时 Git 副本。步骤之间不共享临时文件，依赖准备应封装在各项目命令中。副本沿用宿主权限和环境，不能隔离不受信任的程序。单条命令默认超时一小时。执行原件在需求目录 `engineering/evidence/r<修订>-<轮次>/<检查项>/<序号>/`，包括 `execution.log` 和 `result.json`。日志可能含内部信息，只给授权的工程人员查阅。

不同检查项可以并行，同一检查项同时只运行一次。工程检查、TDD 和命令取证共享[宿主并发名额](test-evidence.md#宿主内存和并发)。余量不足时先查 `engineering.resources`，待恢复后再派发。被拦下的任务不预留执行记录，仍可补登记已有日志。工程检查和 TDD 执行期间可以暂停或终止需求。已经启动的外部命令可能仍在运行，需核对进程和副作用。流程暂停后即使立即恢复，原任务的迟到结果也不能放行。检查项重跑前先核对原件。

单测和回归各自都要有实际通过的用例。日志摘要明确显示零执行、全部跳过、全部预期失败或只有这些结果时，即使命令返回 0，`engineering-check` 也会判为失败。混合结果仍须核查跳过原因和覆盖范围。脚本无法识别自定义格式时，评审者要对照原始日志确认执行情况。

失败和超时返回非零并保留记录。核实环境故障后在相同提交重新执行该项，保留前次结果。最近一次失败或中断不能复用旧成功。全部命令通过后，在目标环境自测并提交 `engineering/build-readiness.md`。按提测标准写明环境、已知问题、未验证项及日志位置，另逐行填写下列字段。合入检查或工程自测未执行时，即使在行首填写“通过”也不能提测。

```text
提交号：<完整 SHA>
结论：可提测
合入检查：通过，核对主干变更后确认写入契约和调用方一致。
工程自测：通过，目标设备覆盖保留期边界、升级和清理中途恢复，附记录位置。
```

无法提测写“不可提测”，两项分别写实际结果和未执行原因，提交 `fail`。工程评审或提测打回后，原 `implementation` 或 `fix` 收到反馈，修复提交关联的待复验单重新打开。新提交必须完成简化、自审、独立修复验证及全部工程检查。误填回执由原阶段更正。QA 通过及准出时重新核对证据，准出还核对历次执行记录的摘要。摘要可检测文件与流程索引不一致，不能防止同时改写状态及原件。

## 6. 跟踪质量变化

`flow.py metrics <需求标识>` 的 `engineering` 给出历轮指标、相对基线的差值、来源、提测检查状态、评审结论、阻塞项和技术债。`trend[].checked` 表示该轮已通过工程取证校验。未绑定工具的指标仍需独立判断。`flow.py report <需求标识>` 列出可阅读的变化和日志位置。

同一需求内按修订和提交比较，跨需求复盘时先核对口径。将反复退回的原因转成回归用例或项目检查规则。经验沉淀阶段把未结技术债、处理条件、实际收益和反例作为知识候选，交负责人确认。

## 7. 复盘首版和返工

在 `flow.py report <需求标识>` 的「工程质量」中查首版提交和独立评审结论，再按阻塞项编号回看失败场景。`flow.py metrics <需求标识>` 的 `engineering.first_pass` 从现有记录计算，无需补交回执。原有顶层 `first_pass_rate` 衡量各阶段的首次判定，包含格式和门禁错误，不能用来评价首版代码。

首次通过作者自审、交给独立工程评审的提交算需求首版，独立 Bug 取第一次交审的修复提交。`first_revision` 是该提交的修订号，`first_review` 是它的正式评审结果。尚无判定时为 `null`。即使修复或修订后通过，也保留首版的退回或未知状态。

`by_revision` 按修订号列出有候选提交的各版。每行统计该修订至今的记录。

| 字段 | 口径 |
|---|---|
| `first_commit`、`first_review`、`reviews` | 本修订首次送审的完整提交号、该提交的评审结果、已有正式结论的评审次数 |
| `first_blockers`、`later_blockers` | 首评、后续评审各自新增的阻塞项数。按首次登记的提交和轮次归属，已解决项保留，旧问题复验和技术债不重复计入 |
| `review_returns`、`build_returns` | 独立工程评审、提测检查正式退回的次数。格式补交、门禁拒绝和暂停不计 |
| `qa_new` | QA 在验证阶段新登记的缺陷数，含延期 P1。排除原版复现单和建议 |
| `qa_retests`、`qa_reopens` | QA 逐单复验的次数及其中判定重开的次数。因修订或工程退回自动重开的记录不计 |

未进入相应检查时，退回数和新增数为 `null`。缺少缺陷历史时，QA 统计也为 `null`。后续才发现的问题可能是首轮漏检，也可能由修复引入。对照原提交和修复提交重放反例，才能判断原因。

跨需求时，把同一项目中可比较的各份 `metrics` 结果传入 [`first_pass_metrics.aggregate(reports)`](../../delivery-flow/scripts/first_pass_metrics.py)。每个需求只取首版，需求编号重复时报错。`numerator` 为首评通过数，`denominator` 为已判定通过或退回的需求数。`unknown` 单列未判定和旧流程无记录的需求。`rate_percent` 是百分数，分母为零时为 `null`。比较前同时核对样本量、风险和评审范围。
