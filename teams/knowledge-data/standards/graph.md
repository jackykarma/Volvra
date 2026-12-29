# 可选代码图谱

图谱默认关闭，由数据团队负责。项目负责人同意使用 [code-review-graph](https://github.com/tirth8205/code-review-graph/blob/main/docs/COMMANDS.md) 并选定版本后，按[初始化工具引导](../../../delivery-flow/skills/volvra-project-init/references/tools.md)复用仓库外的可信 CLI，或经授权安装到独立的本机虚拟环境。只有单独批准当前项目建图后才执行 `graph enable`。不执行 `code-review-graph install`，不配置 Git 钩子或宿主。

## 启用与撤销

以下命令从 Volvra 根目录运行。将项目路径、可执行文件绝对路径和版本号换成本机获批的值。示例使用已验证的 [2.4.0.1](https://pypi.org/project/code-review-graph/2.4.0.1/)。

```powershell
$kb = 'teams/knowledge-data/scripts/kb.py'
$project = 'D:\Projects\Example'
python $kb --root $project graph enable --tool 'D:\Tools\Scripts\code-review-graph.exe' --version 2.4.0.1
python $kb --root $project graph status
```

`enable` 核对版本，记录工具路径、可执行文件摘要和版本，随即尝试建图。若工程骨架还没提交，授权仍然有效，首次提交后再运行 `graph ensure`。`status` 只读本机授权和上次成功建图的提交号，不能据此判断工作区是否仍匹配。

工具文件或版本变动后需重新授权。授权和索引保存在本机 `~/.volvra/graphs/`，按仓库绝对路径区分，换个克隆目录需要重新启用。运行 `python $kb --root $project graph disable` 即可撤销本项目的授权。撤销后不再调用工具，缓存仍在本机。

## 核对提交，查询调用方

接入项目、启动需求或合入主干后可直接运行 `graph ensure`。评审和验证时用 `--commit` 指定构建提交。用 `--seed` 给出仓库相对路径或符号，可重复。

```powershell
python $kb --root $project graph ensure --commit 52f0b8e --seed src/api.py --seed submit
```

- `ready` 表示图谱与当前提交一致。`action` 分别记录首次构建 `build`、复用 `reuse`、增量更新 `update` 或重建 `rebuild`。只有原提交是当前提交的祖先且旧图谱完整时，才从旧提交增量更新。
- `disabled` 表示本机未授权。`fallback` 表示本次无法使用图谱，原因写在 `reason`。工具缺失、工作区与构建提交不符、更新中断、并发占用或查询失败时，检索仍可继续。
- `related` 给出可能相关的仓库相对路径和符号名。每次最多取 64 个现存文件查直接影响，最多取 8 个符号查调用方。结果只供筛选和复核。遇到符号重名、文件删除、依赖注入、反射或动态路由时，图谱可能漏掉调用方。即使查询结果为空，也要用 `rg`、Git 历史和测试核实影响。

核对工作区时，图谱跳过 Git 已忽略的文件、`.volvra/knowledge/` 下的 Markdown 和 `index.json`、`workspace/` 下的 Markdown 和 JSON，以及[项目测试资产](../../../docs/design/test-assets.md)的 8 份固定清单。清单路径均相对于 `.volvra/testing/`。

- `index.json`、`cases/active.json`、`deprecated/cases.json`、`history/versions.json`
- `suites/index.json`、`modules/index.json`、`scripts/index.json`、`fixtures/index.json`

工作区检查逐一匹配这 8 个路径。同目录下的脚本、样本及其他 JSON 仍要检查。重命名时分别核对新旧路径。查询时不使用这些清单作为源码入口，也不在 `related` 中返回清单及其符号。
