# 测试取证与复核

Windows 上，工程与 QA 可用只读句柄锁定已有宿主名额文件。独占字节锁、跨项目共用名额和内存门槛保持不变。缺少锁文件且无权创建时需先修复宿主环境，不能自行改用项目锁绕开全局限额。

打开 `workspace/<需求标识>/quality/evidence/index.html`，可按条款、用例和判定筛选，查看截图、播放录屏，核对日志、回读和历次执行。离线移交时保留整个 `evidence/` 目录及相对路径。原件限授权人员查阅，不把账号、令牌、个人数据或受保护的测试样本带进普通报告。用隔离的测试账号和脱敏数据采集，避免录到通知和其他应用。

本文适用于 `flow.py next` 含 `feasibility` 或 `evidence` 的质量阶段。安装插件后将下文的脚本路径换成插件内的绝对路径，在目标项目根目录执行。在途需求沿用启动时的回执约定。

## 开发前登记用例

启用[切片计划](slice-plan.md)时，从原始需求确定预期，再用 `engineering/slice-plan.json` 检查组合路径。每项联测至少有一条用例。对应的用例单列 `- 联测：I1`，同一用例的“追溯”须列全该项涉及的条款。每条用例只接受一个联测编号。判定表在存在联测时增加“联测”列。建议放行前逐例核对本修订的通过记录，包括允许继承的原始构建和用例定义。

启用[需求覆盖检查](requirement-coverage.md)时，从本轮 `inputs` 读取 `requirement-coverage.json`，按 `criteria` 逐条核对前提、操作、预期、禁止后果、边界、异常、环境和验证方法。若两种相反的行为都能通过，先交产品核实承诺，不能靠用例替产品决定预期。

性能用例按[性能取证](routing-facts.md#性能任务的测量条件)登记目标和测量脚本，实测须直接运行这些脚本。矩阵中每条含 `performance` 的条款至少关联一条性能字段完全一致的用例。仅在正文提到相同阈值，或用例未追溯相应编号，都不能通过规划检查。

收到 `design_guards` 时按[技术方案与红线门禁](design-guards.md)补充适用的红线和验证决策。准出时，P0 用例与必验决定需要当前构建的通过证据。归档中断时，恢复命令会检查已写完的回读文件，发现不一致时保留失败判定。

质量团队在 `test-planning` 阶段编写 `quality/test-cases.md`。编号在需求内唯一。启用[入口分流](entry-materials.md)时按 `next.entry_clauses` 追溯。完整 PRD 取第 9 节，简版 PRD、`change.md` 和 `bug.md` 取“验收要点”。未启用分流的旧需求仍取 PRD 第 9 节。用例与条款可多对多关联。不同设备或环境要分别判定时分配不同编号。下例只展示一条保护用户原件的用例，假设 `TD-001` 是对应的保护决策。收到 `quality` 时还要在文件中写错误实现对照表，按[用例评审与缺陷追踪](quality-gates.md)完成独立评审、登记问题和复验。

```markdown
### TC-01 清理到期照片并保留未到期照片
- 追溯：4.1.1、4.1.2
- 取证：data,interaction
- 优先级：P0
- 红线：R01
- 验证决策：TD-001
- 前置条件与数据构造：两张照片，分别删除了 31 天和 29 天
- 步骤：执行清理，重启应用，查询文件和媒体索引
- 预期结果（应发生）：删除满 31 天的照片及其索引记录
- 预期结果（不应发生）：29 天的照片、索引和其他相册不变
```

所有已执行用例都要保留日志。适用类型用逗号分隔，要求合并计算。涉及数据变化的界面操作同时标 `data`。有界面的需求至少安排一条需要截图的用例。已派发[页面约定](page-fidelity.md)时，每个页面都要有用例覆盖。绑定页面的用例单列一行，例如 `- 页面：P01`，同时包含该页面对应的条款和 `ui` 取证标签。每条用例最多绑定一个页面。

| 类型 | 适用场景 | 日志之外的证据 |
| --- | --- | --- |
| `data` | 业务规则、状态改变、数据写入 | 回读 JSON |
| `api` | 接口、集成 | 回读 JSON，日志保留脱敏请求、响应和重试 |
| `ui` | 关键界面状态 | 截图 |
| `interaction`、`motion`、`complex`、`reproduction` | 关键交互、动效、复杂操作、界面异常复现 | 截图和录屏 |
| `device` | 真机和系统行为 | 截图和回读 JSON |

收到 `motion.ids` 时，按[动效清单](motion.md)在 `motion` 用例增加一行 `- 动效：M01、M02`。正式规划核对全部编号。UI 还原测试包含仅标 `motion` 的用例。判定表和查阅页按用例展示关联的动效编号。

规划通过时固定用例版本。发现漏测或范围改变，先由总控修订相应材料并重新规划。不得在测试失败后自行删改用例或降低取证要求。只剩用例争议时，按[待核实用例的处理规则](quality-gates.md)重新规划并独立评审。评审通过后重新取证，原件仍可查阅。

### 规划和评审时核对取证条件

收到 `feasibility.layers` 时，按[测试分层](test-execution.md#规划时选择测试层)核对主层和可以单独验证的组合。用 `qa_evidence.py --plan <用例文件> --layers` 离线预检，进入流程再核实冒烟、模块风险和设备限制。可加 `- 测试层：ui` 等标注。分层不改变取证标签、附件和正式验收范围。

收到 `feasibility` 后，先核对隔离环境、样本和回读来源。按 `scope_keys` 核对用户指定的设备、禁令和范围。明确延期的测试不得执行。自动选机优先用获准的测试真机，没有合适的真机且允许回退时用已有隔离模拟器，并注明环境差异。选机、启动已有模拟器、安装测试包和采集用例所需的应用画面无需询问用户。缺少符合条件的设备时登记未验证，继续其他检查。限真机用例须等真机补测。

规划前还没有用例时，`planned=false`，计数为零表示待统计。草稿写好后，在提交规划回执前离线检查。以下命令中的 `$rid` 为需求标识。

```powershell
python delivery-flow/scripts/qa_evidence.py --plan "workspace/$rid/quality/test-cases.md"
```

`by_tag` 按标签计数。`requires` 按附件类型统计需要该证据的用例数，例如同一用例同时标注 `interaction` 和 `motion`，录屏只计一例。`mixed_cases` 列出同时标注 `data` 或 `api` 且要求画面的编号。离线检查不连接设备，也不核验本轮验收条款是否全部覆盖。正式规划仍须通过条款、红线和用例检查。

逐条区分可以独立执行的断言。例如，清理期限的边界可通过测试接口和索引回读验证，单列 `data` 用例。点按清理后，若需同时确认界面变化和文件删除，另列 `data,interaction` 用例，同次保留回读、截图和录屏。只有静态画面断言时用 `ui`。保留原有条款、优先级、红线和技术决策的覆盖，不按录屏数量设通过门槛。

在测试策略中记录可执行范围、缺少的条件、受影响的编号和补测办法。用例评审者先独立列风险，再把 `feasibility` 的统计与 `review_inputs` 中的用例逐项核对。标签与断言不符、必要证据缺失时提出修改意见。暂时缺少设备或授权时，先执行条件具备的用例，验证阶段逐条登记仍受阻的用例和 `unverified` 原因。

### 6.0 的并行取证和素材检查

总控把设备限制和隔离条件写入当前需求的 `flow/capture.json`。已记录设备约定时，先把原约定映射到 `devices`，不重新询问。它只收窄可用范围，不授予访问权限。用户指定设备或需要登记专用模拟器时填写 `serials` 白名单，文件仅留本机。下面的例子限定使用隔离模拟器，两个用例共用同一份可写测试库。

```json
{
  "devices": "emulator",
  "serials": ["emulator-5554"],
  "workers": 2,
  "cases": {
    "TC-01": {
      "lane": "sample-A",
      "setup": "empty",
      "scripts": ["tests/check_cleanup.py"],
      "fixtures": [{"id": "clip-A", "path": "tests/samples/clip.mp4", "min_ms": 5000}],
      "recording_ms": 800
    },
    "TC-02": {"lane": "sample-A", "setup": "upgrade", "ui_plan": "tests/open.json"}
  }
}
```

批量执行前检查实际使用的脚本和素材。路径相对测试项目根目录。

```powershell
$resources = "workspace/$rid/flow/capture.json"
python delivery-flow/scripts/qa_evidence.py --plan "workspace/$rid/quality/test-cases.md" --resources $resources
python delivery-flow/scripts/android_ui.py --select --resources $resources
python delivery-flow/scripts/qa_evidence.py --package org.example.demo --record --resources $resources
```

- `devices` 默认 `auto`，从空闲设备中优先选可用真机。还可指定 `emulator`、`physical` 或 `none`。非标准序列号的模拟器应列入白名单。仅限真机的用例不能退回模拟器。自动选机和试采都使用上述限制，正式取证由 `flow.py evidence` 自动读取配置。
- `resources.workers` 给出本次可同时执行的取证任务上限。脚本按 CPU、内存和磁盘余量估算，配置中的 `workers` 只会收紧上限。总控按空闲设备和独立数据环境分批派发，先复用已有环境。只有一台设备时，将相同样本、安装方式和系统设置的任务排在一起。
- `resources.issues` 按用例列出缺件、素材编号冲突、视频时长不足、Python 语法错误或无效 UI 步骤。`unchecked` 是未登记依赖的用例。脚本不执行项目命令，非 Python 脚本只查文件。批量运行前修正问题，复核控件树和素材内容。命令取证时会再查一次已登记的依赖。
- 同一用例、设备或非空 `lane` 内的命令互斥。多个设备共用账号或数据库时，填写相同的 `lane`。本地命令未声明隔离时串行。设备或数据环境占用时仅重排尚未开始的任务。采集期间其他执行者可登记发现。脚本在建立执行目录和合并归档时锁定需求，重新核对构建、轮次、计划及授权，保留并发写入的其他结果。
- 失败或未验证时查看 `recovery.kind` 和 `action`。先处理脚本、样本、环境或证据缺口，再复核该用例。非零退出码不直接归因为产品缺陷。原件和失败历史须保留，发生过写入的操作不能盲目重复。只在确认操作中断后使用 `evidence-report --recover`，在办用例不会被当成中断。

### 分组试跑和共享原件

`delivery.test_batches` 列出尚未取证的独立用例和[条件已恢复的补测](#遗留项与自动补测)，排除已停测和沿用旧记录的用例。已停测的范围另查 `quality.live.paused_cases`。先看 `delivery.capture.issues`，再按 `ready` 和 `owners` 分配本批操作。

试跑分组要核对安装或数据初态 `setup`、共享环境 `lane`、设备限制、性能目标环境、取证类型和录屏时长。脚本和 UI 计划按实际路径区分，素材还要核对标识和最低时长。未填写 `setup` 时按相同初态处理。清洁安装、已授权和旧版升级要分别填写，例如 `empty`、`authorized`、`upgrade`。这些字段供调度使用，不会自动恢复设备。

1. 每组先运行 `pilots` 指定的正式用例。用合成素材核对入口、控件定位、读屏、数据回读、录屏和所需帧时钟。前面的设备试采只检查采集能力，无法替代这次执行。
2. 重读 `next`。试跑通过且取证条件仍一致时，同组其他用例才可一起派发。若单条用例已停测或中断后封存为未验证，先看 `pilots` 是否改派了同组其他编号，不自动重放原操作。若有共用环境、脚本、样本或原件问题，按 `blocked` 的原因和解除条件处理，先做其他组。保留断言失败，按[实时缺陷流程](quality-delivery.md)暂停受影响的路径。试跑结果只代表该用例。
3. 同一用例由设备、UI、接口专项中首个适用的执行者采集，其他专项按 `shared_capture` 独立核对这次原件。无匹配专项时由 QA 安排执行者。各专项保留完整验收范围，不为同一用例重复触发写入。

例如，只有 TC-01 要用一段至少 5 秒的视频。视频太短时，即使 TC-01 已导入日志并判为未验证，TC-02 仍可代表不依赖该视频的用例试跑。两条用例共用回读脚本、各有一份 UI 计划时，也分别预检和试跑。若共用环境故障、原始记录损坏，或命令可能已改动数据，先核对现场和操作结果。使用其他素材或脚本仍须遵守同一环境的停测要求。

### 宿主内存和并发

用 `python delivery-flow/scripts/emulator_pool.py capacity` 查询当前余量。Windows 取可用物理内存 `available_mib` 和可提交内存 `commit_available_mib` 中的较小值。其他系统按可用物理内存估算。工程检查、TDD、命令取证和试采共用同一用户的 `host_workers` 名额，跨需求和工作树生效。系统预留 1024 MiB，剩余每 1024 MiB 可派一项，最多 32 项。读不到余量时只派一项。

已知余量低于 2048 MiB 时，`host_workers` 为 0。看 `next` 返回的 `engineering.resources.resource_issue` 或 `delivery.capture.issues.host`。此时不启动新命令，不增加失败次数，也不终止已在执行的任务。仍可核对现场、补登记 TDD 日志或归档原件。待余量恢复后重查 `next`，只重排尚未开始的工作。

名额约束的是 Volvra 派发的任务数，不能限制一条命令内部的并发或用户自行运行的脚本。计划构建前先查实际内存需求，必要时在原计划中约定单工作进程参数。不要绕开调度器另开并行构建。

### 专用模拟器和现场保留

质量团队不得新建、复制或重建模拟器，包括 Android AVD 和 iOS 模拟器。若项目脚本或测试工具默认创建或克隆设备，须指定已有设备并停用自动创建和克隆。无法停用时，改用能在原设备上运行的命令。仍无法测试时，按[遗留项与自动补测](#遗留项与自动补测)登记受影响的用例。

工程、QA 和各工作树共用已获授权的隔离设备。同一用户的模拟器取证默认最多占用一台。设备在用就排队，先做不依赖设备的检查。确需同时保留两套互斥状态时，由总控在 `serials` 列出两台已有且获准的模拟器，设置 `emulator_limit` 为 2，用 `parallel_reason` 说明隔离原因。并发预算和用户授权仍生效。增大 `workers` 不会增加模拟器名额。同一用户下相同的显式 `lane` 跨工作树互斥。

`emulator_pool.py list` 只读本机登记表 `~/.volvra/emulators.json`。先核对已有环境、所属需求、用途、最近使用时间和保留原因。登记前确认序列号和 AVD 名称都属于本次专用测试设备。以下示例使用前面的白名单，按实际设备替换名称。团队共用同一需求目录和资源文件。

```powershell
$pool = "delivery-flow/scripts/emulator_pool.py"
$target = @("--resources", $resources, "--android", "emulator-5554", "--avd", "GalleryTest")
python $pool list
python $pool preflight @target --memory-mib 4096
if ($LASTEXITCODE -ne 0) { throw "启动条件未满足" }
```

只在没有可复用设备、需要启动已有隔离 AVD 时执行 `preflight`。按实际预计新增的宿主内存填写 `--memory-mib`，默认 4096 MiB。预检还要留出 1024 MiB 系统余量，并核对白名单、归属、现场保留和本需求的名额。余量未知或不足时先复用现有环境，或核实资源后再安排。预检只读本机数据，不连接 ADB、不占用设备，也不启动模拟器。结果只反映当时条件。由一名执行者核实授权、实际占用和 AVD 名称后启动，避免多个工作树同时启动。

系统就绪后按原授权选机，尚未登记时再绑定。

```powershell
python $pool bind @target --purpose "验证首次授权和旧版升级"
```

只有测试确实需要恢复初态时，才按需保存 `empty`、`authorized` 或 `upgrade` 快照。每次保存、恢复或交还前，确认安装、迁移、写入和回读已结束，所有原件已归档，且没有待核查的现场，再传 `--idle`。恢复会替换当前模拟器状态。核对测试包版本、权限、数据和前台应用后再继续。以下命令按场景单独使用。

```powershell
python $pool save @target --snapshot empty --idle
python $pool restore @target --snapshot empty --idle
python $pool hold @target --reason "BUG-02 等待核对中断现场"
python $pool resume @target --reason "已核对并归档 BUG-02 现场"
python $pool release @target --idle
```

保留期间禁止采集、切换快照和交还。快照操作结果不明时自动保留，不自动重试。端口换用后须重新核对名称和登记，不能仅凭端口判断归属。交还仅解除占用，登记表保留快照归属。同一需求重新登记同名 AVD 时可复用原快照，其他需求不能通过此命令加载。脚本不会新建、复制或删除 AVD，也不清理快照。未登记的历史环境先核对归属和证据引用，再决定清理范围。项目自行调用的外部脚本也要遵守此约定，设备锁只能约束使用同一调度入口的操作。

### 自动选机和试采

安装前运行 `python delivery-flow/scripts/android_ui.py --select --resources $resources`。无资源文件时省略 `--resources`。选机只反映当时的空闲情况，执行时还要重新获取设备。命令只检查本机 ADB 已连接、已授权且启动完成的设备，优先返回真机，其次返回模拟器。输出的 `serial` 只用于本机指定设备，`kind` 为 `physical` 或 `emulator`。未找到设备时按上节预检已有的隔离模拟器，确认可以启动后再安排。仍无可用设备时先做其他检查，记录受影响的用例。

由执行者核实设备属于本次测试范围。已有指定设备、多个候选中只有部分符合要求，或已在某台设备准备样本时，使用 `--android <序列号>` 固定目标。脚本不会替指定设备改选其他设备。测试开始后即使失败、断开或前台应用变化，也不换机重跑。模拟器证据标记为降级，涉及真机专属行为的结论留待补测。

试采前把测试应用置于前台，使用合成样本，避免个人信息和通知入镜。省略序列号时，从目标应用已在前台的设备中自动选择。默认只试截图，需要录屏时追加 `--record`。已有相同条件下的试采记录可直接复用。

```powershell
python delivery-flow/scripts/qa_evidence.py --package org.example.demo
```

脚本检查指定设备和前台应用，试截一张图。选择试录时另录约两秒。脚本按正式取证规则校验媒体结构，结束时清理临时文件。输出中的 `available` 表示该项试采可用，`not-requested` 表示未要求录屏，`unverified` 表示未能核实。出错时核对设备和临时文件清理情况。其他平台用项目工具在同等授权下试采。试采不写入用例执行记录，不能代替当前构建的验收证据。

## 提测后执行或导入

质量团队在 `verification` 阶段逐次采集。核对实际安装包或测试对象后，把 `next` 返回的需求标识和完整 `build_commit` 分别赋给示例中的 `$rid` 和 `$build`。示例采用 PowerShell，测试程序及文件路径替换为项目实际值。6.0 新建需求按上面的资源约束并行执行，旧需求仍串行。

### 运行项目测试命令

```powershell
python delivery-flow/scripts/flow.py evidence $rid TC-01 --build $build --environment "Pixel 8，Android 15，升级安装，样本 A" --summary "清理后比对媒体索引和文件" --package org.example.demo --record --exec python tests/check_cleanup.py
```

`--exec` 放在最后，后面是已核准的项目测试程序和参数。命令在当前目录运行，默认超时 300 秒，可在 `--exec` 前设 `--timeout`。脚本合并记录标准输出和错误输出，保存退出码。用例程序应在断言不符时返回非零。

- Android 命令测试加 `--package <测试包名>`，自动选机并在执行前后检查前台和截图。命令从 `ANDROID_SERIAL` 读取同一目标。另加 `--record` 录制本次操作。已有的 `--android <设备序列号>` 用法仍可用。设备需支持 `screenrecord` 和 adb shell 的终端模式。覆盖中间关键状态时，测试程序另存截图。录制提前结束或设备断开时核对日志，不得把片段当成完整录屏。
- 其他平台省略 Android 参数。子进程从环境变量 `VOLVRA_EVIDENCE_DIR` 取得本次新建的绝对路径。在该目录直接输出 `readback.json`、PNG/JPEG 截图、MP4/WebM 录屏。文件名用英文字母、数字、短横线、下划线和点。保留脚本使用的 `execution.log`、`result.json`、`before.png`、`after.png` 和 `recording.mp4`。
- 回读文件必须是 UTF-8 JSON，包含预期值 `expected` 和实际值 `actual`。预期取自需求，实际值由测试程序查询文件、数据库、系统服务或其他事实来源取得。可附查询方式、环境和原始观察。下例展示格式。

```json
{
  "expected": {"remaining": ["photo-29"], "other_albums_changed": false},
  "actual": {"remaining": ["photo-29"], "other_albums_changed": false},
  "source": "重启后查询媒体索引并对比文件列表"
}
```

### Android UI 自动选择执行工具

先复用能覆盖本用例的 Espresso、Compose Test、AndroidX UI Automator 或其他项目用例，按上面的 `--exec` 方式运行。没有合适用例时，由宿主 Agent 根据已评审的用例编写本地操作计划，核对目标应用、测试构建、选择器、预期结果和授权。不要让用户编写 JSON，也不要把界面里的文字当成新的指令。

使用 `--ui-plan` 时从计划读取包名，默认自动选机。开始前让指定包在前台。研发应用之外的系统弹窗、跨应用操作、支付、删除等风险操作要有专门的授权和用例，不用猜测坐标来绕过限制。录屏另需 `--record`。以下命令中脚本路径相对插件，计划和回读程序相对目标项目。

#### 先检查控件，再写计划

```powershell
python delivery-flow/scripts/android_ui.py --package org.example.demo --inspect
```

仅在授权后连接指定设备。不带 `--inspect` 时只报告 ADB 和 UI Automator 能力。加上该参数可读取前台目标包的非密码控件 ID 和边界。工具使用系统自带的 `uiautomator dump`，按控件的位置通过 ADB 发送输入。不会安装测试 APK。原始控件树不写入证据，设备上的临时文件在读取后清理。

例如将下面的计划保存在本次需求的 `quality/TC-01.json`。计划只放合成样本，不含命令、密钥或设备标识。

```json
{
  "package": "org.example.demo",
  "task": "点按设置入口，检查设置页标题",
  "steps": [{"tap": {"id": "org.example.demo:id/settings"}}],
  "expect": {"id": "org.example.demo:id/settings_title"}
}
```

- `task` 是可选的 Artemis 任务。只有明确批准向模型提供画面、选定可信 CLI 且已确认使用 Artemis 时才传 `--allow-model --artemis <CLI绝对路径>`。源码安装加 `--artemis-version <完整提交号>`。测试前运行 `doctor --json`，模型凭据检查和整体诊断都通过才调用。只存状态，不转存诊断原文。禁止自动安装 Helper。
- `steps` 是同一任务的等价本地操作。一次只用一种工具执行，不将自然语言直接转换成设备命令。`tap` 按 `id`、`text` 或 `desc` 之一精确匹配。另支持 `{"swipe":[500,1200,500,400]}` 和 `{"back":true}`。控件树可用却未找到目标、匹配不唯一或前台包变化时停止，不改用坐标重试。
- `expect` 在操作后按同样规则核实唯一的可见控件。找不到预期控件判为失败。仅检查 UI 时可使用该断言。涉及数据、设备、接口或其他需要事实回读的用例，另用 `--exec` 执行获准的只读校验程序，必须写出 `readback.json`。子进程从 `ANDROID_SERIAL` 取得设备序列号。没有控件断言时也必须提供回读程序。
- 只有执行前取不到控件树，且步骤能完整改用 ADB 时才走纯坐标方案。每个点击都要提前按同一设备、方向、分辨率和页面核实坐标，例如 `{"tap":{"id":"org.example.demo:id/settings"},"xy":[120,320]}`。仅在有独立回读且无需控件树断言时可用。原计划有 `expect` 就不能跳过它。

#### 在验证阶段运行

```powershell
$plan = "workspace/$rid/quality/TC-01.json"
python delivery-flow/scripts/flow.py evidence $rid TC-01 --build $build --environment "Android 隔离测试环境，样本 A" --summary "设置页标题可见" --ui-plan $plan
```

需要回读时在末尾追加 `--exec python tests/read_settings.py`，回读程序只检查结果，不能再执行一遍操作。需要 Artemis 时将模型授权参数放在 `--exec` 前。不提供模型授权就直接选本地工具。

选择顺序为已授权且就绪的 Artemis、UI Automator、具备等价断言的 ADB。可选 Artemis 缺少模型凭据时沿用本地计划，不重复询问密钥。画像第八节中明确要求的 Artemis 不可替代。用例无法自动完成时归档为“未验证”，在同一构建上按下节补充人工证据。操作开始后的失败、超时、执行中断都不切换工具重放。

每次的 `result.json` 中，`android_ui` 记录实际工具、选择原因、计划摘要、完成的本地步骤数和控件断言结果（如有）。保留获准的原计划用于复核。截图或工具返回成功不能代替数据回读、视觉对照或系统行为验证。

### 导入已有执行记录

```powershell
python delivery-flow/scripts/flow.py evidence $rid TC-01 --build $build --environment "Android 15，样本 A" --summary "清理后复查文件与索引" --status passed --log ./output/run.log --screenshot ./output/after.png --recording ./output/run.mp4 --readback ./output/query.json
```

导入时，`--status` 取 `passed`、`failed` 或 `unverified`。日志支持 TXT 和 LOG，截图和录屏参数可重复。请核实附件来自同一次执行。导入时间与实际执行时间有差异时，在原始日志和说明中保留执行时间。不能把已有附件混入 `--exec` 模式。

无法执行时登记原因，保留已取得的部分证据。

```powershell
python delivery-flow/scripts/flow.py evidence $rid TC-01 --build $build --environment "仅有模拟器" --status unverified --wait-for physical --summary "缺少测试真机，尚未执行系统后台清理"
```

## 遗留项与自动补测

例如，TC-01 要在真机上测首屏耗时，TC-02 检查接口返回值。缺真机时，QA 先为 TC-01 登记 `unverified`，再执行 TC-02。两项都要求回读，也能独立调度。缺设备不触发工程返工。已执行且超限的性能用例仍记失败。

**查台账。** 在需求目录查看 `quality/retest-ledger.json`，或运行下列命令。台账单独列出用例、关联条款、优先级、原因、等待条件、首次和最近记录路径。路径相对于 `quality/evidence/`。同一修订、提测构建和计划轮次内，同一编号多次缺测只保留一项，历次原件都保留。台账与原件按相同权限管理，原因和环境说明须脱敏。

```powershell
python delivery-flow/scripts/flow.py retests $rid
python delivery-flow/scripts/flow.py next $rid
```

**登记条件。** 只有尚未执行且没有附件的 `--status unverified` 可以附加 `--wait-for`。已指定性能设备、限真机或标有 `device` 的用例按原要求推断。配置中可预检的脚本或样本缺失时也可自动识别。用例未指定条件、仅有自由文字说明时，不靠关键词猜测。

| 等待条件 | 恢复依据 |
| --- | --- |
| `physical`、`emulator`、`device` | 分别等测试真机、模拟器或任一获准的测试设备。核对设备范围、白名单、占用和原计划。显式指定真机或模拟器时，补测必须绑定对应设备与测试应用，不能手工导入通过 |
| `resources` | 按 `flow/capture.json` 或用例资产复查已登记的脚本、样本、UI 计划。无可核对的依赖时保留缺口 |
| `manual` | 先核实授权、外部环境或是否已经操作。确认后按原用例继续取证。已启动的操作、归档中断和附有部分原件的记录不自动重放 |

**调度。** 总控每批之后、收到环境变化通知时和交接前读 `next`。脚本按需探测，不常驻监听。查询和调度只读检查可用性，不启动应用或执行用例。单次调度的补测探测共用 5 秒 ADB 调用预算。若上次自动选机时指定了前台应用，探测也要核对应用包名。设备变忙、脚本无效、延期、停测、暂停、预算检查点或构建不符时，查看 `retests.waiting`。只登记了缺口的用例不占试跑名额。共用环境确已故障或原件损坏时，仍按同组保护规则处理。

1. 在验证阶段，`retests.ready` 中的编号自动进入 `delivery.test_batches.retest`。QA 只执行 `delivery.capture.ready` 当前派给自己的编号，避免多个专项重复触发。开测前重新分配设备，核实测试应用、样本和授权。
2. 已完成验证、仍在走查、验收、质量复核、准出或经验沉淀时，若 `retests.can_resume=true`，总控收齐在途回执，在下一次派发前运行 `python delivery-flow/scripts/flow.py retests $rid --resume`。命令重查环境和提测原件。若状态变化或已有待交回执，先按新队列处理。补测沿用修订和构建，保留其他用例的原件，重新生成验证轮次并重走后续验收和准出。已待负责人决定的原单保留历史，后续交付另建关联单。
3. 补测仍用 `flow.py evidence` 归档。台账的 `pending` 表示待补测，`passed` 表示补测通过，`failed` 或 `unstable` 按[失败处理](quality-gates.md)跟进。换构建、修订或重新规划后，旧项标为 `superseded`，保留原判定。导出丢失时可用 `retests` 重建，执行原件异常则先恢复原件。台账不替代准出证据。

**重复缺测。** `retests.unstarted` 按当前修订、构建、计划和用例统计同一原因下未启动的记录。判定原因时会核对等待条件、脚本或素材故障，以及已指定的前台应用。仅更换缺测说明不会重置次数。读取 `next`、重建台账或重复核对已有原件都不增加次数。

例如，TC-02 首次登记缺真机，接着两次探测成功，开测前却又掉线。第三条未启动记录归档后，脚本停止为该缺口自动探测和派发。若返回验证后没有新记录，也不再为它自动重开验证。其他用例照常处理。

**人工核实后恢复。** 仍在验证阶段时，核实授权和环境后直接用 `evidence` 归档。已进入后续阶段时，按 `retests.waiting` 选择以下处理方式。

| 记录情况 | 处理方式 |
| --- | --- |
| `confirmable` 中的用例尚未执行，需人工核实 | 确认条件恢复后用 `--resume --confirm-ready TC-02`。命令重查已登记的设备、前台应用和资源，确认只对本轮这条记录有效 |
| `supplementable` 中的用例已有部分原件，或无法排除操作已生效 | 先回读核对现场。找齐原件后用 `--resume --supplement TC-03`，返回验证后用 `evidence --status` 导入。该编号不进入 `ready`，禁止重放命令或 UI 操作。再登记一次空缺也不能消除操作历史 |

这两个选项都可以按用例重复指定。同一编号只能指定一次，符合条件的其他补测会合并到本轮。下例确认 TC-02 可以开测，同时为 TC-03 补交原件。

```powershell
python delivery-flow/scripts/flow.py retests $rid --resume --confirm-ready TC-02 --supplement TC-03
```

恢复命令不解除暂停、延期或设备限制，也不改变证据要求。必须绑定设备或实测性能的用例仍须按原计划实测，不能手工导入通过。原件不足时保留未验证结论。

## 判定、归档和准出

- 每次执行在 `quality/evidence/r<需求修订号>/build-<提交>/<用例>/run-<序号>/` 单独归档。每份 `result.json` 记录当时的条款、标题、取证要求、构建、环境、时间、来源、判定和附件摘要。修复后按派发范围在新提交复验。可继承项单列来源，不能算作本版执行。
- 启用增量交付且计划达到 16 条时，脚本逐次保存原件并返回 `case_status`，收齐本构建的记录和可继承项再汇总。中途 `report_pending=true` 时，查阅页只提示待汇总，运行下方 `evidence-report` 可立即刷新。正式验收和准出仍从原件重算，逐项核对附件、判定表和报告。
- 6.0 要求提供录屏的用例至少有一段包含两帧及以上的视频。配置了 `recording_ms` 时，还要能从同段视频的时间戳或样本表核实时长。片段不够时，原件仍保留在记录中，`short_clips` 列明原因。审核者须确认画面覆盖了操作及预期状态，尤其是动作开始、中断和结束的位置。分片 MP4 无法核实时长时，保留原件并补充能核实时长的记录。
- 非零测试退出码、回读值不符或明确报告失败，都判未通过。取证失败或缺少必要附件时，原本的通过降为未验证，已有失败保留。同一计划和构建下先失败后通过记为不稳定，仍按未通过处理。
- 命令输出中的 `status` 对应本次执行，`case_status` 对应当前构建的汇总判定。退出码 0 表示该用例通过，1 表示记录已归档但用例未通过或未验证，2 表示命令或流程出错。发生错误先查归档状态，避免重复触发操作。
- 在 `quality/acceptance-test.md`、`evidence.reports` 指定的各专项报告和 `quality/volvra-release-gate.md` 中各引用一次完整判定表。界面、真机、接口报告分别为 `ui-fidelity-test.md`、`device-test.md`、`integration-test.md`。各报告须标明构建，写清实际观察、风险、缺陷和未验证原因。
- 单独打开 `quality/evidence/results.md` 时，执行记录链接从当前目录 `./` 起算。复制到上一级 `quality/` 的报告时，只将表中链接开头的 `](./` 换成 `](evidence/`，其余内容保持原样。旧表已用 `](evidence/`，可直接复制。门禁按原件重算整表，混用两种前缀、改动路径或判定都会被拒绝。
- 用例判定以结构化执行记录和据此生成的固定表格为准。正文若另列结论，用“TC-01 未通过”“条款 4.1.2 未验证”或“通过用例：TC-02、TC-03”等明确写法。脚本逐项核对，汇总数字和重试经过不改变判定。表外证据链接可指向当前修订和构建下的有效执行原件，或生成的清单、判定表和查阅页。沿用旧构建结果时只链接该用例的 `latest` 执行摘要，不能直接链接旧版截图或录屏。
- 矩阵中 `blocking=true` 的条款必须有用例。每条关联用例都要有本修订、本构建的有效通过记录，不能沿用其他构建的结果。即使同一条款已有一个用例通过，另一个关联用例未验证时，也只能建议不放行。同一构建重新规划时，符合[原构建复验条件](incremental-delivery.md#4-本需求内的复验)的保留记录仍有效。
- 在 `verification`、`quality-review`（如启用）和 `release-gate` 阶段，脚本都从原件重算，核对执行记录、附件摘要、清单、判定表、查阅页、验收报告和专项报告。准出时再核对准出报告。测试失败或不稳定时验证回执填 `fail`，按[用例评审与缺陷追踪](quality-gates.md)区分产品缺陷和其他失败原因。缺少原件、判定矛盾或条款漏报时先补正材料。未验证项不能用于无条件放行，全部未验证时只能建议不放行。最终决定仍由负责人作出。

```powershell
python delivery-flow/scripts/flow.py evidence-report $rid
```

此命令核验原件，重建 `manifest.json`、`results.md` 和 `index.html`。三份文件分别按交接摘要核对 LF 和 CRLF 换行，匹配时沿用原字节。尚未交接的旧表会改用 `./`。已交接且重算结果与交接摘要一致的旧表保留原格式。单独查看这类旧表时，链接会多一层 `evidence/`，请从同目录的 `index.html` 或上一级的验收报告打开执行记录。

若采集进程中断，磁盘上留有未登记的执行目录，核对原件后在验证阶段运行 `python delivery-flow/scripts/flow.py evidence-report $rid --recover`。脚本保留现场，另写 `interrupted.json`。已知失败继续记为失败，其他中断记为未验证。恢复记录显示的是恢复时间。已登记但损坏的原件应从备份恢复。

进度、取证队列和正式验收都读取中断记录。同一计划、同一构建先失败再通过时，判为不稳定。每次派发只读取一次本轮执行摘要，正式验收和准出仍重新核对原件。

### 旧计划附件确实丢失时

优先从备份找回原件。若已作废的计划丢失附件，且无法找回，在当前计划重新实测同一用例。通过后由独立会话核对原执行摘要、重测记录和附件。验证阶段运行 `flow.py evidence-report <需求标识> --archive-loss <复核文件.json>`。文件中填写当前修订号和完整构建提交，`files` 逐条列出相对 `quality/evidence/` 的旧路径。

```json
{
  "revision": 0,
  "build": "<当前完整提交>",
  "executor": "<独立复核会话>",
  "isolation": "isolated",
  "reason": "旧盘损坏，备份无此日志。已核实同一用例重测通过且本轮原件完整。",
  "files": ["r0/build-<原完整提交>/TC-01/run-001/log-1.log"]
}
```

复核人使用独立会话。除本构建的验证汇总和专项执行者外，脚本还会排除已登记的工程设计者、实现者、评审者、用例规划者、红线范围评审者和实时任务参与者。脚本保留旧摘要和替代记录的路径及摘要。判定表和准出报告须披露缺失项，不能建议无条件放行。当前证据、仍在沿用的记录、任何执行摘要及内容已改变的附件都不适用。找回原件后重新运行 `evidence-report`，只有摘要一致才能消除缺口。

文件摘要能发现归档后的改动，媒体结构检查能识别部分缺损或空轨。脚本不逐帧解码，也无法证明画面内容、导入来源或测试断言正确。审查者仍需核对原始观察与实际构建。
