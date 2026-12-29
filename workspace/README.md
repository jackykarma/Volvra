# 交付流程测试

用[青屿花房](projects/order-app/PROJECT.md)的 24 笔合成订单，验证一项 Web 需求从分流到待放行的完整过程。每轮从同一个项目基线创建独立副本。这里不启动对照组、不评分，结果不计入 RSI。要比较原生执行与 Volvra 的效果，请看[手动端到端对照评测](../eval/README.md)。

| 目录 | 用途 | 版本管理 |
| --- | --- | --- |
| `projects/order-app/` | 可直接启动的花店订单服务和页面，初始版本不含金额排序 | 随源码保存 |
| `scenarios/sort-amount/` | 排序需求、分流依据和独立黑盒验收脚本 | 随源码保存 |
| `runs/<运行名>/` | 本次试跑的项目副本、基线截图和验收记录 | 仅保留在本机，由脚本创建 |

副本在 `runs/<运行名>/project/` 下，有自己的 Git 仓库。总控把交付记录写到副本内的 `workspace/<需求标识>/`。运行 `flow.py` 时始终用 `--root` 指向这个副本。

## 建立副本并预检

在 Volvra 源码仓库根目录打开 PowerShell。准备 Git、Python 3.11 或更高版本、本机 Google Chrome 和 Python Playwright。若当前 Python 环境缺少 Playwright，可运行 `python -m pip install playwright`。

```powershell
$run = "web-demo-01"
$folder = "workspace/runs/$run"
$project = "$folder/project"
$flow = "delivery-flow/scripts/flow.py"
python -B workspace/web_project.py $run
if ($LASTEXITCODE) { throw "副本未就绪" }
python -B $flow --root $project preflight
```

脚本把 `workspace/projects/order-app/` 复制到 `$project`，在副本内提交基线。服务测试和 Chrome 冒烟都通过后，脚本才提交 `.volvra/knowledge/profile.md`。两张首屏截图保存在 `$folder/baseline/`。390 × 844 是浏览器手机视口，未覆盖真机。检查失败时保留副本排查。运行名已存在时脚本会停止，重新试跑请换一个名称。

确认预检返回 `ok=true` 且没有警告。`confirmed_by: web-flow-fixture` 表示脚本已实测这个副本，不能据此登记人工确认或授权，也不能把这份画像移用到真实项目。流程中的[范围和授权](../docs/design/flow-intake.md)按本次实际指令核对。

## 用指定场景启动全自动流程

本例使用[订单金额排序](scenarios/sort-amount/request.md)。保留上面的 PowerShell 变量，把需求原文复制到副本，按[分流事实](scenarios/sort-amount/routing.json)核对来源。

```powershell
$case = "workspace/scenarios/sort-amount"
$rid = "REQ-$(Get-Date -Format yyyyMMdd)-sort-order-amount-001"
$sources = "$project/workspace/$rid/sources"
New-Item -ItemType Directory -Path $sources -ErrorAction Stop
Copy-Item "$case/request.md" $sources
python -B $flow --root $project triage --file "$case/routing.json" --requirement $rid
```

核对 `action=new`、`missing_sources=[]` 和本轮范围，再执行以下命令。若已有任务，在原副本用 `next` 继续。

首次试跑时，工程方案登记了异步请求和排序控件之间的时序风险。Volvra 13.0.0 在测试规划后要求从局部需求升为完整规格。本例已把核实过的 `concurrency` 和 `consistency` 写入分流依据，便于直接复跑修订后的范围。重点检查响应头已到、正文仍未读完时，排序操作能否覆盖加载或失败提示。

```powershell
python -B $flow --root $project prepare $rid --routing "$case/routing.json" --app-name "青屿花房" --auto
python -B $flow --root $project next $rid
```

`prepare` 固定分流和全自动模式，命令本身不启动模型。要继续交付，在副本根目录打开会话，加载与源码一致的 `volvra-flow-owner`，给出上面 `$rid` 的实际值，要求继续该任务。总控按 `next` 准备材料、核对入口并执行 `start`。项目预检通过仅表示基线就绪。开发和提交限于副本，不合入、不推送、不发布。

工程和 QA 在同一 Python 环境运行。用 Playwright 录制交互时，先执行 `python -m playwright install ffmpeg`。本次用 Chrome 直接截取窗口，录制 WebM，回读浏览器和 SQLite。每次用独立的临时数据库。外部黑盒脚本只核对它实际观察到的行为，不代替流程中的录屏、数据库回读或独立评审。

### 核对报告中的证据链接

首轮试跑有两份报告因链接格式被退回。13.0.0 的校验器会检查 Markdown 中的图片、录屏链接及所有含 `evidence/` 的链接。在验收、专项和准出报告中，实测链接应指向本轮 `quality/evidence/` 下的有效归档，路径从报告所在目录算起。设计参考图和工程日志另用行内代码写明路径，例如 `experience/references/P01.jpg`。格式退回后由原作者补正，按最新 `next` 更新受影响的回执，保留原件和执行次数。详见[测试取证与复核](../docs/design/test-evidence.md)。

## 在副本外验收

保持[验收脚本](scenarios/sort-amount/verify.py)和验收结果在项目外。不要把验收代码交给实现者。先在仓库根目录的另一个终端运行 `python -B workspace/runs/web-demo-01/project/server.py --port 0`，运行名按实际替换。服务使用临时 SQLite 数据库。回到原终端，输入服务打印的本机地址。

```powershell
$url = Read-Host "本机应用根地址"
python -B "$case/verify.py" $url --screenshots "$folder/acceptance"
```

核对退出码和 JSON 中两个视口的检查结果。未改动的基线缺少排序按钮，预期验收失败。验收后在服务终端按 Ctrl+C 停止。目录分开仅防止误拷贝，无法隔离本机文件访问。这里仅运行受信任的本地副本。

单测命令为 `python -B -m unittest discover -s workspace`。测试在临时仓库运行真实服务、预检、分流和全自动准备，检查场景能否进入完整规格。单测模拟了浏览器步骤，检查 Chrome 仍需运行上面的副本创建命令。

首轮完整试跑固定在 Volvra 13.0.0（`441c69f`）。在 14.0.0 及以后版本新建任务时，以本轮 `next` 的派发为准。收到 `engineering.slices` 时，按[垂直切片与整体验收](../docs/design/slice-plan.md)登记分片和联测，不复用旧版回执。
