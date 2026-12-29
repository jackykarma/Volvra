# 入口材料与复用界面验收

从 `flow.py next <rid>` 读取 `routing.entry_profile` 和 `routing.ui_scope`。所有路径相对 `workspace/<rid>/`，项目来源相对项目根目录。下文以设置页文案和导出异常为例。分流依据见[事实文件](routing-facts.md)，判定规则见[入口分流](flow-routing.md)。

| 入口 | 负责人 | 验收依据 | 独立复核 |
|---|---|---|---|
| `change` 微小需求 | 产品 | `change.md` | 用例评审同时核对原意 |
| `brief` 局部需求 | 产品 | `prd.md` 简版 | `prd-review.md` 核对增量与直接依赖 |
| `full` 跨模块、高风险或系统级需求 | 产品 | `prd.md` 完整版，第 9 节列验收条款 | 沿用完整 PRD 的独立评审 |
| `defect` 独立 Bug | QA | `bug.md` | 原版复现，修复后再独立复验 |

短格式用一级标题写任务名。以下示例中的字段各占一行，字段名和 `## 验收要点` 保持原样。每条验收要求以三段式编号开头，写出可观察的结果。编号不能重复，标明已删除的条款不参与验收。至少保留一条有效断言。测试、产品验收和准出沿用同一组编号。

各类材料均须核对风险。涉及全局红线时单独写一行，如 `- 适用红线：R01、R05`。项目红线列明约束和知识库编号，如 `- 项目红线：保留原件（KB-architecture-0002）`。没有适用项时省略相应行。编号与分流不符时，先复核范围及风险，再由总控修订。

## 写规格前先核对需求

新单的 `brief` 和 `full` 启用[需求覆盖检查](requirement-coverage.md)。即使已提供完整规格或没有界面，也要核对。微小需求、独立 Bug 和未启用此检查的在途任务沿用原约定。

1. 在 `challenge` 这一步，按 `coverage.parallel` 并行分析需求、存量影响和质量约束。独立挑战者只看原件与项目事实，将原意与风险问题写入 `flow/review/requirement-challenge.json`。收齐各方结果后再合并。
2. 进入 `clarify` 后，产品团队合并重复问题。半自动可一起询问少量互不影响的问题，有前后依赖时分开问。在 `requirement-clarification.md` 逐题记录依据，在 `requirement-coverage.json` 核对八个需求维度、九类异常和 17 类非功能需求，给每条承诺写出正常、边界和异常场景的验收标准。
3. 进入 `review` 后，另派独立评审者将检查结果写入 `flow/review/requirement-completeness.json`。仅当 `simple` 首轮计划续审时先交 `seal_inputs` 封存原意。局部修改按[增量复核规则](requirement-coverage.md#只复核受影响的验收条款)重审，有遗漏时补证或追问。通过后才写 PRD 和适用的原型。
4. `coverage.step=prd` 时核对 `coverage.skill`。作者用 `coverage.acceptance_lines` 填写已审条款。首轮若有 `coverage.resume_reviewer` 可交该独立评审者续审。另派时先只交 `coverage.inputs`，封存 `flow/review/原意清单.md`。总控重读 `next`，再交 `coverage.review_inputs` 和 `coverage.prd_sha256`，由评审者核对成稿。无界面需求也要封存原意清单。

每次更新材料后重新检查，按 `coverage.step` 和 `coverage.reason` 处理首个缺口。`ready` 只表示本项通过。带编号预检和启动仍检查其余材料，半自动与全自动沿用原确认安排。

## 微小需求

产品在 `change.md` 写清旧值、新值、哪些行为必须保留，以及怎样撤回。示例假定已核对设置页独占这条文案。

```markdown
# 设置页帮助入口
- 来源：sources/request.md
- 旧值：帮助
- 新值：使用帮助
- 范围：设置页帮助入口的标题
- 不变项：入口位置和点击目标保持不变
- 风险排除：标题仅此处使用，未改变数据、权限或操作规则
- 撤回方法：将标题恢复为“帮助”
## 验收要点
- 4.1.1 设置页完整显示“使用帮助”，点击后仍打开原帮助页
```

`test-case-review` 的独立评审者先读原件和变更单，核对调用方、行为与风险，再评审用例。通过时在回执中补充下列字段，`sources` 逐一列出派发的 `intent_review.sources`。发现新增交互、共享依赖或漏判风险时，交总控复核等级。

```json
{
  "isolation": "isolated",
  "intent_review": {
    "scope": "仅设置页一处标题，已核对没有其他调用方",
    "risks": "文案变长，需检查窄屏和大字号下的截断",
    "expected": "显示使用帮助，点击仍打开原帮助页",
    "sources": ["sources/request.md", "app/settings/HelpRow.kt"]
  }
}
```

## 局部需求

`prd.md` 聚焦本轮规则和异常。半自动模式可写“待确认”，全自动模式可写“AI 已确认”。已有用户确认记录时写“已确认”。涉及页面时同步准备 `product-intent.json`。以下示例假设已核对空状态和读取失败两条规则，澄清编号分别为 `C-01` 和 `C-02`。

```markdown
# 空相册返回入口
- 状态：待确认
- 目标：用户从空相册返回相册列表
- 范围：相册详情的空状态 P01
- 规则：加载完成且相册为空时显示返回按钮
- 异常：加载失败仍显示重试，不能误判为空相册
- 不变项：有照片时沿用原详情页
- 风险：检查加载时序，避免按钮闪现
## 验收要点
- 4.1.1 空相册加载完成后点击返回，回到相册列表 〔澄清 C-01〕
- 4.1.2 加载失败时显示重试，隐藏空状态按钮 〔澄清 C-02〕
```

启用覆盖检查时，简版用 `## 验收要点`，完整规格用 `## 9. 验收要点`。该节每行一条，以 `- 4.1.1` 这样的编号开头，沿用 `criteria` 的编号、`then` 原文和 `items` 引用。若验收结果要改，回到澄清和完整性评审，不能只改 PRD。

独立评审者在 `prd-review.md` 追加本轮结论，保留历史记录。`需求修订` 取本轮需求修订号，首次为 0。有界面时列齐全部页面编号，无界面时省略原意核对行。把下例“覆盖核对”一行的占位符替换为本轮 `coverage.prd_sha256`。

```markdown
## 评审记录 1
- 需求修订：0
- 评审者：独立评审乙
- 隔离情况：已隔离作者上下文
- 覆盖核对：<本轮 coverage.prd_sha256>
- 原意核对：P01
- 核对依据：对照原话和现行详情页，加载失败仍可重试，返回不改变相册内容
- 结论：可交付
```

## 独立 Bug

QA 在 `bug.md` 保存脱敏报告。把报告中的现象和已证实的结果分开记录。若现有约定只要求应用保持可用，不能自行指定提示文案。授权、版本映射和实测环境齐备后，按[原版复现与复验规则](bug-reproduction.md)提交证据。

```markdown
# 导出空相册时应用退出
- 来源：sources/request.md
- 版本：报告所指测试包 A，提交映射见 sources/build.md
- 实际结果：用户报告点击导出后应用退出
- 期望结果：提示相册为空，用户可以返回列表
- 期望依据：当前版本导出规格第 4 条
- 初始条件：使用隔离样本，打开一个空相册
- 恢复边界：沿用原有空状态，保留已有导出格式
## 验收要点
- 4.1.1 点击导出后显示空状态，应用保持可用，可返回相册列表
```

## 同一份材料怎样处理界面

- `none` 无界面验收，入口材料不附原型和页面契约。
- `design` 由产品准备 `product-intent.json`、`prototype/index.html` 和 `prototype/prototype-brief.md`，通过入口检查后进入体验设计。正式稿和风格参考分开登记。产品原型保留正式稿已定的行为与视觉，争议项标明出处。按[设计来源](ux-design.md)区分可探索的方案和只允许补齐的缺口。
- `reuse` 在启动前就核对既有界面。产品或 QA 记录用户原意，体验团队补齐旧版依据和允许的差异。不生成新稿。需要改变交互或布局时，交总控重新分流。

以下两份文件对应前文的设置页文案。假设 `sources/request.md` 中有引文原话，`sources/design/settings.png` 是已核实的旧版画面。原件中的文字须能逐字回查，页面编号与分流一致。

`product-intent.json` 记录用户要走的路径和预期结果。

```json
{
  "pages": {
    "P01": {
      "source": "sources/request.md",
      "quote": "把设置页的‘帮助’改成‘使用帮助’",
      "clause": "4.1.1",
      "entry": "设置页",
      "data": "当前用户设置",
      "state": "帮助入口可用",
      "journey": ["打开设置", "进入帮助"],
      "controls": ["使用帮助"],
      "initial": "标题完整显示使用帮助",
      "steps": [{"action": "点击使用帮助", "after": "打开原帮助页"}],
      "facts": {"标题": "使用帮助"}
    }
  },
  "assumptions": {}
}
```

`experience/page-contracts.json` 逐页指明依据、定位和本轮差异。`controls` 和 `facts` 写本轮应观察到的内容。

```json
{
  "P01": {
    "source": "sources/design/settings.png",
    "anchor": "设置页底部帮助入口",
    "difference": "帮助改为使用帮助，入口位置不变",
    "profile": {"theme": "浅色", "font": "系统默认 100%", "sample": "本机设置"},
    "bounds": {"使用帮助": [40, 720, 320, 96]},
    "controls": ["使用帮助"],
    "facts": {"标题": "使用帮助"},
    "interaction": "点击后进入原帮助页",
    "forbidden": "截断标题、挤压相邻入口或改变点击目标"
  }
}
```

页面契约的 `source` 也可引用已归档的旧稿、已确认条款或分流时核实的项目文件。另附对照图时，用 `reference` 指向 `experience/references/` 下的图片。收到 `ui_fidelity.visual_checks_version=1` 后，若 `source` 不是已归档的窗口截图，必须另附对照图。按[页面验收](page-fidelity.md)记录实测条件和控件位置。涉及既有动效时，在相应页面加 `"motion_ids": ["M01"]`，并按[动效清单](motion.md)填写 `experience/motion-spec.md`，确保编号一致。

启动后，复用界面的原件、原意清单、页面契约和适用的动效清单随需求一起保存。原件或契约变化须修订需求。工程、QA 和体验团队按[页面验收](page-fidelity.md)在本轮构建取证，逐项核对功能、交互、布局和视觉。旧图仅供对照。产品按本次入口材料和原始路径验收。
