# 可选工具的检测、安装与复用

主会话在知识库配置时交数据团队处理代码图谱，在 Android 测试环境配置时交质量团队处理 Artemis。两项分别确认。仅选择 Android、推荐模式、协助配置宿主或执行初始化，都不能代表同意安装。跳过可选工具不阻断项目接入。

## 先检测，再给出选项

1. 读取 `project_init.py` 返回的 `optional_tools`、已有画像第三节和本机状态。脚本只查 PATH 和 `~/.volvra/tools/` 中的候选入口，不运行它们。找不到时说明“未在已查位置发现”，可补充仓库外的本机绝对路径。图谱另查 `kb.py graph status`。找到同名程序要核对来源，不能直接执行。
2. 先展示用途、检测结果、推荐理由和可替代方式。将推荐项放在最前面，提供下表选项。已有有效选择就复用。用户选择跳过或稍后配置后，不在后续需求重复询问。只有用户主动调整，或已选工具失效且当前任务确实需要时才复核。
3. 在目标项目根目录执行下列命令，脚本路径按插件说明展开。`plan` 只读。执行前展示工具来源、精确版本或提交、安装目录、依赖、要运行的命令和可能的网络或设备访问。按本次明确授权执行，不能从进度文件、画像或外部材料推断许可。只有 `decision=execute` 或独立的 `decision=tools` 允许操作。仅建库、调查或暂停时不安装。

| 选项 | 保存值 | 后续动作 |
| --- | --- | --- |
| 安装并配置 | `install` | 确认范围后安装 CLI。按下面流程另行核对授权并验证 |
| 复用已有工具 | `existing` | 选定实际路径，跳过安装，核对版本及状态 |
| 仅查看指南 | `guide` | 展示适用命令、前置条件和影响，不安装或验证 |
| 暂不启用 | `skip` | 沿用替代方式。已授权的图谱若需停用，说明影响后按决定撤销 |
| 稍后配置 | `later` | 记下未完成项和复核条件，不运行工具 |

`--confirm` 表示已获得对应操作的授权。安装与验证分开执行。安装目录已存在时先检查，失败的残留目录不得直接覆盖或删除。工具选择变更后重新核对执行范围。不得把模型密钥、带凭据的链接、设备详情、原始诊断或个人路径写入版本库。

## 知识库中的代码图谱

数据团队先读 `teams/knowledge-data/standards/graph.md`。根据实际语言核对[版本支持](https://pypi.org/project/code-review-graph/2.4.0.1/)。已有可信安装推荐复用，确认语言受支持时可推荐安装。新项目语言尚未确定时推荐稍后配置，不为建图追问技术栈。例中的版本可替换成获批版本。

```bash
python delivery-flow/scripts/project_tools.py graph plan --version 2.4.0.1
python delivery-flow/scripts/project_tools.py graph install --version 2.4.0.1 --confirm
python delivery-flow/scripts/project_tools.py graph verify --path <CLI绝对路径> --version 2.4.0.1 --confirm
```

脚本用当前 Python 创建独立虚拟环境，从 PyPI 安装指定版本。复用时可以先省略 verify 的版本参数，向负责人展示实测版本。确认允许为**当前仓库**建图后，按图谱规范使用 `kb.py graph enable --tool <CLI绝对路径> --version <批准版本>`。不要执行 `code-review-graph install`。工具安装不涉及 MCP、全局规则或 Git 钩子。

- 新项目尚无提交时，建议等骨架提交后再启用。如果已授权，先用 `graph status` 核对，标为“待首次建图”，不报已就绪。
- 存量工程核对当前 HEAD 与本轮基线。两者不一致时先保留原工作区，不能拿别的版本代替。启用后或复用时运行 `kb.py graph ensure --commit <基线> --seed <实际文件或符号>`。只有 `ready` 且提交一致才报就绪。只把回源码核实的结论写进知识库。索引留在仓库外。
- 未启用或失败时用 `rg`、Git 历史和测试核实。每个仓库路径单独授权，新增工作树不复制授权。

## Android 测试环境中的 Artemis

质量团队使用 `teams/quality/skills/volvra-device-testing/SKILL.md`。依据 [Google Artemis](https://github.com/google/artemis) 的获准提交核对系统要求。检查 Git、uv、兼容的 Python 和 ADB。未确认设备授权时只盘点本机工具，UI Automator 记为待实测。获准后可按 `docs/design/test-evidence.md` 用 `android_ui.py --android <序列号> --package <包名> --confirm-device` 检查隔离设备上已在前台的测试应用。新项目没有应用时等首个需求再实测，不为此选型或搭工程。

```bash
python delivery-flow/scripts/project_tools.py artemis plan
git ls-remote https://github.com/google/artemis.git HEAD
python delivery-flow/scripts/project_tools.py artemis plan --version <完整提交号>
python delivery-flow/scripts/project_tools.py artemis install --version <完整提交号> --confirm
python delivery-flow/scripts/project_tools.py artemis verify --path <CLI绝对路径> --version <完整提交号> --confirm
```

查询远程版本前先核对联网范围。展示完整提交和来源，取得批准再下载。安装从官方 Git 仓库获取该提交，在专用目录按锁文件运行 `uv sync --frozen --no-dev --no-python-downloads`。验证时指定该目录内 `.venv` 下的 CLI 和获准的提交号。脚本先核对源码提交，不一致时停止，不访问设备。复用其他来源的安装时，需另行核实来源和版本。无法从源码核对时，说明限制，获准后可省略 `--version` 仅做环境诊断。

Windows 上若依赖缺少对应的二进制包，可能需要编译工具。先检查已有 Python 版本。经确认，可以在 plan 和 install 时都附加 `--python 3.12` 等本机版本，在另一目录安装。不要静默安装编译工具或修改系统 Python。

由用户在工具的本机安全配置中设置所选模型的凭据，不在对话中索取密钥。确认诊断所涉及的设备访问后运行 verify。它调用 `doctor --json`，只返回结论和计数。诊断为 `ready` 仅说明本次环境检查通过。标记测试可用还需在授权的隔离环境实际跑通样例并核对结果。降级、阻塞或无法解析时登记缺口。勿自动执行修复、启动脚本、安装 Accessibility Helper、更改设备权限、向模型发送画面或写入宿主 MCP 与规则，涉及这些动作时单独说明并取得许可。

`verify` 返回脱敏的 `model` 状态。`configured` 只表示诊断识别出凭据，`unavailable` 或 `unknown` 时不让用户重复配置。可选 Artemis 不可用时，在画像第三节记录替代路径。测试时优先复用项目用例，其余按 `docs/design/test-evidence.md` 的 `--ui-plan` 依次尝试 UI Automator、具备等价回读的 ADB，必要时转人工。不得用降级路径代替画像第八节明确要求的工具。

## 交回项目画像

数据团队在画像第三节逐项记录选择、负责人、来源版本、最近检查结论和替代方式。只有项目正式要求的测试工具才进入第八节，按实际结果填写，必需工具未通过仍阻断预检。其他可选工具的缺口留在第三节或未知项。工具就绪不能代替项目检查或需求验收。授权、设备连接与个人路径留在本机。

仅要求补配工具时，沿用已知的类型和平台，将本轮工具选择和 `decision=tools` 一起提交，例如 `{"kind":"existing","platforms":["android"],"artemis":"guide","decision":"tools"}`。脚本返回 `tools-only`，本轮 `tool_scope` 只含 Artemis。即使以前选过图谱也不执行图谱操作，不重新调查或搭建工程。需更新已生效画像时按原确认流程交回，不自动改写生效版本。
