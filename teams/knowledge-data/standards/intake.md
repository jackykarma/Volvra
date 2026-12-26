# 来源登记、试读与知识起草

先请各领域负责人选定接入模式。已有权威原文用链接，资料分散或互相冲突用聚合，只有实现或访谈记录时用共建。缺少可核对的事实就记问题。脚本接收人工或宿主整理的材料，不推断业务决定，也不会自动让条目生效。

以下示例在 Volvra 根目录运行。`--root` 指向目标项目。JSON 输入文件按当前目录解析，放在获准的临时位置，使用 UTF-8 编码。初始化只补缺失文件，已有项目先核对 `status` 和 `check`。

```powershell
$kb = 'teams/knowledge-data/scripts/kb.py'
$project = 'D:\Projects\Example'
python $kb --root $project init
python $kb --root $project status
python $kb --root $project check
```

## 登记并试读来源

飞书、Confluence、Figma 或外部 Git 的访问由宿主通过已有授权完成。先按位置和版本试读，核对定位，再把结果交给脚本。脚本不连接外部系统，无法替宿主验证读取授权和原文字句。不得把凭据、带签名的链接、受限全文或未经许可的引文写进输入文件。

假设设计负责人已确定使用链接，宿主已读到设计库 `v3` 的 `Button` 节点。将下列内容保存为 `sources.json`，将示例中的负责人、位置、修订和定位换成实际值。

```json
{
  "modes": {
    "ui": {"mode": "链接", "owner": "设计组"},
    "domain": {"mode": "聚合", "owner": "业务组"},
    "product": {"mode": "共建", "owner": "产品组"}
  },
  "sources": [{
    "id": "SRC-controls", "domain": "ui", "owner": "设计组",
    "method": "MCP", "location": "figma:controls", "revision_key": "文件版本",
    "status": "available", "revision": "v3", "anchor": "Button",
    "reference_id": "KB-ui-0001", "applies_when": "设计主按钮时"
  }]
}
```

```powershell
python $kb --root $project source-sync --input sources.json
```

`source-sync` 保留 `sources.md` 的手写说明和原有负责人。首次同步旧表时补列。`修订标识` 说明版本怎样识别，`当前修订` 和 `核实定位` 保存上次成功核对的值。`读取状态` 记录本轮结果。命令输出中的 `previous_revision` 和 `revision` 可用于对比，`changed` 表示已有修订发生变化。登记成功后，仍要检查各来源的 `status`。

- 可定位且版本明确时写 `available`。`unavailable` 表示暂时读不到，`unlocated` 表示找不到定位，`unversioned` 表示不能识别修订，旧表未记录状态时为 `unknown`。这些状态都不能用于新候选。
- 无权读取时登记 `denied`，授权撤回时登记 `revoked`。例如输入 `{"sources":[{"id":"SRC-controls","status":"revoked"}]}`。停止读原文，按授权方要求清理宿主缓存、暂存输入和已失去留存许可的引文。恢复时重新取得授权并提交新的成功试读结果。
- `reference_id` 和 `applies_when` 可一并省略，只同步来源。两者同时填写时，已核实的链接来源会在同一批次生成 `candidate`。需要保留引文时，在来源对象中另写 `quote` 和 `quote_allowed: true`。只接受单行逐字短引文，上限 200 字。来源表和日志不保存引文。
- 修订变化时只同步来源，不改旧条目。若内容已变，改用新编号，例如 `reference_id` 填 `KB-ui-0002`，`supersedes` 填 `KB-ui-0001`，并填写新修订、定位和适用范围。旧条目在新候选经确认生效后才转为 `superseded`。结论仍成立时，经复核和确认后用 `review ... refresh` 更新旧条目。已有候选的内容冲突时保留原件，交负责人处理。

需要按定位复查外部来源时，宿主重新读取并将单次结果保存为 `read.json`。以下示例假设已获准留存引文。没有引文许可时去掉 `quote` 和 `quote_allowed`，只核对位置、版本和定位。

```json
{
  "id": "SRC-controls", "location": "figma:controls", "status": "available",
  "revision": "v3", "anchor": "Button",
  "quote": "主按钮使用品牌色", "quote_allowed": true
}
```

```powershell
python $kb --root $project source-read SRC-controls --anchor Button --revision v3 --input read.json
```

`source-read` 只返回试读结果，不更新来源登记。省略 `--revision` 时核对表中最近一次可用修订。`changed` 比较本次指定的修订和已登记修订。

### 目标仓库和离线快照

本地来源用同一份 `sources` 数组登记，`method` 决定读取方式。

| 读取方式 | 位置和版本 | 定位 |
| --- | --- | --- |
| `git` | `location` 是目标仓库相对路径，`revision` 填 7 至 40 位小写十六进制提交号。只读提交中的文件。 | `L12`、`L12-L18`、唯一的 Markdown 小节标题或唯一匹配的单行片段 |
| `raw` | `location` 从 `raw/` 开始，指向知识库中获准留存的 UTF-8 快照。脚本按文件字节计算 SHA-256，首次登记可省略 `revision`。更新时另存新文件，另建来源。 | 与 `git` 相同 |

本地试读不需要宿主结果。例如 `python $kb --root $project source-read SRC-rules --anchor L12-L18`。每次最多显示 200 字，`truncated` 表示片段是否截断。定位和修订不能含 `#`、`@` 或 `|`。路径用正斜杠，不能穿越目录或指向整理层。

## 批量起草

把获准留存的两份记录分别放入目标项目的 `.volvra/knowledge/raw/a.md` 和 `raw/b.md`。以下示例假设两份记录首行对同一操作给出了相反结果。把内容保存为 `batch.json`。观察、引文和推断分开写，资料冲突时保留各自的时间、版本和依据，交负责人裁定。

```json
{
  "entries": [{
    "id": "KB-domain-0001", "applies_when": "切换账号后恢复相册",
    "sources": ["raw/a.md#L1", "raw/b.md#L1"],
    "evidence": [
      {"source": "raw/a.md#L1", "observed_at": "2026-10-01", "observation": "记录允许继续恢复"},
      {"source": "raw/b.md#L1", "observed_at": "2026-10-02", "observation": "记录要求重新验证账号"}
    ],
    "conclusion": "两份记录对恢复前是否要重新验证账号说法不一",
    "positive": "原账号通过验证后允许恢复",
    "negative": "无权限的账号必须拒绝",
    "verification": "请业务负责人核对适用账号和例外",
    "modules": ["相册"], "actions": ["恢复"], "level": "L2"
  }],
  "questions": [{
    "domain": "ux", "owner": "体验组", "question": "账号验证失败后是否保留选择？",
    "impact": "决定是否需要重新选择待恢复的照片"
  }]
}
```

```powershell
python $kb --root $project intake --input batch.json
python $kb --root $project check
```

- 链接模式只允许本领域的 `SRC-编号#定位@修订`。若先前只登记了来源，可用 `{"entries":[{"id":"KB-ui-0001","applies_when":"设计主按钮时","sources":["SRC-controls#Button@v3"]}]}` 补建引用。需要不同定位或许可引文时，将宿主的单次 `read.json` 对象放入该条目的 `evidence` 数组。
- 聚合和共建都需要 `conclusion` 和 `verification`。`observation` 记录可重现的现象，`inference` 写推断，`exceptions` 写例外。业务规则另填 `positive` 和 `negative`。`confidence` 默认 `unknown`，有推断时默认 `inferred` 且不能标为 `verified`。产品、业务、UX、UI 默认归属 `business`，需引用已登记来源或原始资料。实现事实单列为 `code` 候选。实现值是否属于业务承诺，交业务方判断。
- 未决定模式时只登记问题。缺少证据时，在 `questions` 里写 `domain` 或拟用条目 `id`，并填 `question`、`owner` 和可选的 `impact`。没有 `sources` 的同格式条目也会转成问题。问题写入 `wiki/open-questions.md`，不生成可投递条目。
- 可按[条目标准](knowledge-entry-standard.md)填写适用范围、复核日、检索词和关联条目。`related_entries`、`requires`、`conflicts_with` 都用条目编号列表。受保护样本和验收答案标 `restricted: quality`，不要把内容抄到普通问题页。

## 导入需求回流

```powershell
python $kb --root $project intake --candidates workspace/REQ-1/knowledge/candidates.md
```

`--candidates` 相对于目标项目根目录。按[经验沉淀技能](../skills/volvra-knowledge-capture/SKILL.md)填写每个 `markdown` 围栏，包含完整条目、真实定位、三节正文和访问限制。只接收 `architecture`、`code`、`quality`、`experience`。状态必须是 `candidate`，`confirmed_by` 和 `confirmed_at` 均为 `none`。没有经验可沉淀时写明“本需求没有新增候选”及理由。

同一项目按批次串行维护。写入会同步条目、领域导航、目录和日志，并运行知识库检查。重复提交相同内容不会追加日志。遇到编号冲突、来源不符或检查失败，修正输入后重试。负责人核实证据并决定采纳后，再按其实际决定执行 `review`。
