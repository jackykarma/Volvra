# 测试取证与复核

打开 `workspace/<需求标识>/quality/evidence/index.html`，可按条款、用例和判定筛选，查看截图、播放录屏，核对日志、回读和历次执行。离线移交时保留整个 `evidence/` 目录及相对路径。原件限授权人员查阅，不把账号、令牌、个人数据或受保护的测试样本带进普通报告。用隔离的测试账号和脱敏数据采集，避免录到通知和其他应用。

本文适用于 `flow.py next` 含 `evidence` 的质量阶段。安装插件后将下文的脚本路径换成插件内的绝对路径，在目标项目根目录执行。未派发该字段的在途需求沿用启动时的约定。

## 开发前登记用例

收到 `design_guards` 时按[技术方案与红线门禁](design-guards.md)补充适用的红线和验证决策。准出时，P0 用例与必验决定需要当前构建的通过证据。归档中断时，恢复命令会检查已写完的回读文件，发现不一致时保留失败判定。

质量团队在 `test-planning` 阶段编写 `quality/test-cases.md`。编号在需求内唯一。条款取自 PRD 第 9 节，可多对多关联。不同设备或环境要分别判定时分配不同编号。以下只展示单条用例。收到 `quality` 时还要在文件中写错误实现对照表，按[用例评审与缺陷追踪](quality-gates.md)完成独立评审、登记问题和复验。

```markdown
### TC-01 清理到期照片并保留未到期照片
- 追溯：4.1.1、4.1.2
- 取证：data,interaction
- 优先级：P0
- 前置条件与数据构造：两张照片，分别删除了 31 天和 29 天
- 步骤：执行清理，重启应用，查询文件和媒体索引
- 预期结果（应发生）：删除满 31 天的照片及其索引记录
- 预期结果（不应发生）：29 天的照片、索引和其他相册不变
```

所有已执行用例都要保留日志。适用类型用逗号分隔，要求合并计算。涉及数据变化的界面操作同时标 `data`。有界面的需求至少安排一条需要截图的用例。

| 类型 | 适用场景 | 日志之外的证据 |
| --- | --- | --- |
| `data` | 业务规则、状态改变、数据写入 | 回读 JSON |
| `api` | 接口、集成 | 回读 JSON，日志保留脱敏请求、响应和重试 |
| `ui` | 关键界面状态 | 截图 |
| `interaction`、`motion`、`complex`、`reproduction` | 关键交互、动效、复杂操作、界面异常复现 | 截图和录屏 |
| `device` | 真机和系统行为 | 截图和回读 JSON |

规划通过时固定用例版本。发现漏测或范围改变，先由总控修订相应材料并重新规划。不得在测试失败后删改用例或降低取证要求。

## 提测后执行或导入

质量团队在 `verification` 阶段逐次采集。核对实际安装包或测试对象后，把 `next` 返回的需求标识和完整 `build_commit` 分别赋给示例中的 `$rid` 和 `$build`。示例采用 PowerShell，测试程序及文件路径替换为项目实际值。同一需求串行执行。

### 运行项目测试命令

```powershell
python delivery-flow/scripts/flow.py evidence $rid TC-01 --build $build --environment "Pixel 8，Android 15，升级安装，样本 A" --summary "清理后比对媒体索引和文件" --android $serial --record --exec python tests/check_cleanup.py
```

`--exec` 放在最后，后面是已核准的项目测试程序和参数。命令在当前目录运行，默认超时 300 秒，可在 `--exec` 前设 `--timeout`。脚本合并记录标准输出和错误输出，保存退出码。用例程序应在断言不符时返回非零。

- Android 采集需要可用的 adb 和已授权的测试设备。指定 `--android <设备序列号>` 自动截取执行前后画面，另加 `--record` 录制本次操作。设备需支持 `screenrecord` 和 adb shell 的终端模式。覆盖中间关键状态时，测试程序另存截图。录制提前结束或设备断开时核对日志，不得把片段当成完整录屏。
- 其他平台省略 Android 参数。子进程从环境变量 `VOLVRA_EVIDENCE_DIR` 取得本次新建的绝对路径。在该目录直接输出 `readback.json`、PNG/JPEG 截图、MP4/WebM 录屏。文件名用英文字母、数字、短横线、下划线和点。保留脚本使用的 `execution.log`、`result.json`、`before.png`、`after.png` 和 `recording.mp4`。
- 回读文件必须是 UTF-8 JSON，包含预期值 `expected` 和实际值 `actual`。预期取自需求，实际值由测试程序查询文件、数据库、系统服务或其他事实来源取得。可附查询方式、环境和原始观察。下例展示格式。

```json
{
  "expected": {"remaining": ["photo-29"], "other_albums_changed": false},
  "actual": {"remaining": ["photo-29"], "other_albums_changed": false},
  "source": "重启后查询媒体索引并对比文件列表"
}
```

### 导入已有执行记录

```powershell
python delivery-flow/scripts/flow.py evidence $rid TC-01 --build $build --environment "Android 15，样本 A" --summary "清理后复查文件与索引" --status passed --log ./output/run.log --screenshot ./output/after.png --recording ./output/run.mp4 --readback ./output/query.json
```

导入时，`--status` 取 `passed`、`failed` 或 `unverified`。日志支持 TXT 和 LOG，截图和录屏参数可重复。请核实附件来自同一次执行。导入时间与实际执行时间有差异时，在原始日志和说明中保留执行时间。不能把已有附件混入 `--exec` 模式。

无法执行时登记原因，保留已取得的部分证据。

```powershell
python delivery-flow/scripts/flow.py evidence $rid TC-01 --build $build --environment "仅有模拟器" --status unverified --summary "缺少目标设备，无法验证系统后台清理"
```

## 判定、归档和准出

- 每次执行在 `quality/evidence/r<轮次>/build-<提交>/<用例>/run-<序号>/` 单独归档。每份 `result.json` 记录当时的条款、标题、取证要求、构建、环境、时间、来源、判定和附件摘要。修复后用新提交重新执行，历史记录保留。
- 非零测试退出码、回读值不符或明确报告失败，都判未通过。取证失败或缺少必要附件时，原本的通过降为未验证，已有失败保留。同一构建先失败后通过记为不稳定，仍按未通过处理。
- 命令输出中的 `status` 对应本次执行，`case_status` 对应当前构建的汇总判定。退出码 0 表示该用例通过，1 表示记录已归档但用例未通过或未验证，2 表示命令或流程出错。发生错误先查归档状态，避免重复触发操作。
- 将 `quality/evidence/results.md` 的表格原样放入 `quality/acceptance-test.md`、派发的 `evidence.reports` 各专项报告和 `quality/volvra-release-gate.md`。表内链接相对于 `quality/` 下的报告。各报告仍需标明构建，保留实际观察、风险、缺陷和未验证原因。界面、真机、接口分别对应 `ui-fidelity-test.md`、`device-test.md`、`integration-test.md`。
- 验证、准出两次检查执行记录、附件摘要、清单和判定表。测试失败或不稳定时验证回执填 `fail`，进入修复。缺少原件、判定矛盾或条款漏报时先补正材料。未验证项不能用于无条件放行，全部未验证时只能建议不放行。最终决定仍由负责人作出。

```powershell
python delivery-flow/scripts/flow.py evidence-report $rid
```

此命令核验原件，重建 `manifest.json`、`results.md` 和 `index.html`。若采集进程中断，磁盘上留有未登记的执行目录，核对原件后在验证阶段运行 `python delivery-flow/scripts/flow.py evidence-report $rid --recover`。脚本保留现场，另写 `interrupted.json`。已知失败继续记为失败，其他中断记为未验证。恢复记录显示的是恢复时间。已登记但损坏的原件应从备份恢复。

文件摘要能发现归档后的改动，媒体结构检查能识别部分缺损或空轨。脚本不逐帧解码，也无法证明画面内容、导入来源或测试断言正确。审查者仍需核对原始观察与实际构建。
