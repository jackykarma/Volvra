# 体验设计分流与评审

`--auto` 决定是否等待常规确认。**设计来源决定 AI 可以改什么。** 例如用户说“全自动完成出发提醒，按附件的交互稿实现”，团队必须保留选车次、设提前量、保存与重试的既定行为。没有指定的外观由体验团队补齐。不能为了减少一步操作而重排交互。

## 怎样选择路线

总控先按[入口材料](entry-materials.md)判断界面范围。只有 `ui_scope=design` 进入 `ux-design`。原件存放在需求目录 `sources/design/`，风格参考在 `sources/reference/`。外部稿不可复制时，存放可核对的链接、版本和覆盖范围，先确认授权与可读性。遇到“参考图”里标有“签字定稿”等矛盾，先核实原意，再继续该页设计。

| 本轮依据 | `design.strategy` | `next.design_review.kind` | 做到什么程度 |
| --- | --- | --- | --- |
| 任何正式稿，含局部稿 | `provided` | `preserve` | 逐页保留已定的视觉和交互，只补缺口。禁止另起风格研究或候选竞赛 |
| 无稿的存量产品 | `existing` | `extend` | 沿用同类页面、导航、反馈、组件与 Token，核对差异和相邻状态。缺规范先从实现提取 |
| 新产品无稿，已有风格偏好或授权自由发挥 | `preference` | `explore` | 固定用户指定部分，只比较开放问题。参考图只提炼适用特征 |
| 新产品无稿、无偏好，全自动 | `autonomous` | `explore` | 从任务和使用场景研究、试做、实测，选定基线并延展到相关页 |
| 明确免交视觉稿 | `skip` | 不派发 | 保留交互稿、文案、适配和适用的动效检查。已有正式稿或风格偏好时不能指定跳过 |

无稿的新项目在半自动下沿用需求确认、必要时收集风格、成稿确认。全自动不等用户选案。两种模式都保留授权和规则冲突处理。`reuse` 只核对旧版依据与允许差异，仍做构建验证和盲测。`none` 不做界面设计或走查。[总流程图](../diagrams/requirement-flow/requirement-flow.html)展示有新设计时的交接与返工。

## 自主设计

1. **先找会改变决定的证据。** [设计研究](../../teams/experience-polish/skills/volvra-design-research/SKILL.md)从产品原型和阶段上下文找出关键任务。列明使用者要认出什么、做什么、哪里容易出错。用有出处的观察提出可证伪的问题。按需查公开案例，不上传原件。缺网络时用本地证据，区分截图所见、操作结果和推断。
2. **选一个有代表性的任务。** [方案试选](../../teams/experience-polish/skills/volvra-design-exploration/SKILL.md)固定同一数据、任务、初始状态、视口和输入方式，制作 2～3 版可操作 H5。比较一个主要差异，如单选项纵排或分列。检查错误、修正、取消、重试，复测可能推翻选择的场景。页面有滚动时分别保留当前视口和补充全页图。无需每页重做多版。
3. **让评审者先看结果。** 先交中性编号的等条件画面和关键状态，隐藏作者推荐。首轮意见保存后再交同版操作证据。找出否决理由和最强反例。若组合两个方案，合并版也要实测。只在确定唯一可行解时免多案比较，写清排除其他选择的依据。排期紧或工具不可用不能证明只有一种解法。
4. **按任务定稿。** 排除误导、越权、不可恢复损失及适用无障碍要求不满足的方案。其余比较误操作代价、可恢复性、使用频率、迁移成本和证据可靠性。检验去掉品牌名或重复装饰后，用户还能否辨认任务与后果。保留有用的分组和熟悉的控件。不要用固定配色禁令或“AI 味”分数裁决。

例如在出发提醒页，大字模式下纵排有利于把数字和单位放在一起，分列有可能让全部选项同时可见。比较时先看乘客能否核对同一车次，再验证选中 30 分钟、提交超长备注、删改重试后能否看到正确的提前量。若只给了排版截图，保存结果和键盘焦点仍需操作验证。

## 按稿补缺

产品团队先用原型核对业务，保留指定步骤及已有画面。体验团队按页核对状态，工程团队按相同编号还原。两份稿都能决定同一个元素时，分别检查外观与行为。两者冲突、缺少可读版本、与产品规则或无障碍要求冲突时，列出位置、后果和最小改动，交总控协调。涉及业务交产品，涉及授权或必须由人决定的事项按原流程暂停。

| `--design-input` | 每页 `provided` | 默认视觉来源 | 例子 |
| --- | --- | --- | --- |
| `both` | `visual` 与 `interaction` | `external` | 对照原件核对页、状态和连接，只补未说明的异常和适配 |
| `visual` | 仅 `visual` | `external` | 保留版式、组件、层级与已给文案。按已确认规则补保存、失败、焦点与恢复 |
| `interaction` | 仅 `interaction` | `h5` | 保留步骤、控件语义、反馈和退出条件，在这些约束内补外观 |
| `partial` | 逐页填实际维度，整页无稿填 `{}` | `h5` | P01 有视觉，P02 有交互，P03 无稿。按邻页和项目规范补缺并检查衔接 |

仅 `preserve` 在 [`experience/page-contracts.json`](page-fidelity.md) 每个页面加 `provided`。下面是 `partial` 的**字段摘录**，其余页面字段、对照图、主控件和位置仍按页面验收约定填写。

```json
{
  "P01": {
    "source": "sources/design/reminder.png",
    "provided": {"visual": "sources/design/reminder.png"}
  },
  "P02": {
    "source": "sources/design/retry.html",
    "provided": {"interaction": "sources/design/retry.html"}
  },
  "P03": {
    "source": "experience/visual-design.html",
    "provided": {}
  }
}
```

- 路径相对本需求目录，必须属于本轮封存的正式稿。同一份文件同时定义两个维度时，两项可以指向同一文件。分开提供时各自引用。一个维度有多份依据时，登记主件，其余定位写进对应规格。版本、画板、状态、已定项和补缺理由写进规格，`provided` 只放路径。
- 有视觉原稿时 `source` 引用它，否则引用该页交互原稿。即使指定 `--visual-source h5`，原件仍是设计依据。只有没有原件的页才以补稿为来源。整单不能把全部原稿替换成补稿。交互原件不能充当最终的渲染对照图。
- `external` 复用外部视觉稿，交付视觉规格和适配依据。`h5` 另交高保真 `visual-design.html`。两者都交可操作的 `interaction-prototype.html`。最终对照图排除预览工具和未选候选。补稿不能冒充原件。

## 通过回执

新建状态带 `design_review_version=1`。总控按本轮 `next` 派发。以下为自主设计的派发字段示例，`pages` 关联页面编号和验收条款。

```json
{
  "design_review": {
    "version": 1,
    "kind": "explore",
    "pages": {"P01": "4.1.1"},
    "isolation": true,
    "guide": "docs/design/ux-design.md"
  }
}
```

`execution=inline` 和阶段 `isolation=false` 保持不变。嵌套的 `isolation=true` 只指[定稿前评审](../../teams/experience-polish/skills/volvra-design-critique/SKILL.md)。总控交给未参与设计、不继承作者上下文的会话。评审者先看目标、不可改项、等条件画面和必要的原稿或存量依据，记录第一眼判断，再对照同版实测。按布局、文字排版、颜色、界面细节、文案、无障碍和动效复核。原稿路线只纠偏、报冲突并检查补缺，存量路线只核对变化及其影响。各页观察交给体验 Owner。

以下 JSON 是 `ux-design` 的 `pass` 回执**增量字段示例**。常规字段、产物、上下文反馈和动效约定仍按[需求自动工作流](requirement-flow.md#5-阶段回执)填写。示例会话名和样本仅演示格式。

```json
{
  "design_review": {
    "kind": "explore",
    "author": "design-session-01",
    "reviewer": "review-session-02",
    "isolation": "isolated",
    "pages": {
      "P01": "320×640 大字下，修正超长备注后保存仍显示提前 30 分钟。软键盘遮挡待真机复核。"
    },
    "exploration": {
      "page": "P01",
      "basis": "产品原型规定三档单选。用同一车次对照 390×844 默认字号和 320×640 根字号 200%。",
      "alternatives": {
        "纵排": "大字下数字与单位同行，第三项需滚动。",
        "三列": "大字下三项在首屏，数字和单位分行，需保留选项边界。"
      },
      "selected": "三列",
      "reason": "能同时比较三档。保留选中标记和分组，若真机易误选则复查。"
    }
  }
}
```

正式稿场景的相同字段如下。存量项目将 `kind` 设为 `extend`，写本轮与旧版的具体差异。两条路线都不填 `exploration`。

```json
{
  "design_review": {
    "kind": "preserve",
    "author": "design-session-03",
    "reviewer": "review-session-04",
    "isolation": "isolated",
    "pages": {
      "P01": "按视觉稿保持提前量位置，补入错误说明后原选项未移位。",
      "P02": "按交互稿返回保留备注，重试时未重复创建提醒。",
      "P03": "缺稿的空态沿用相邻页按钮，返回后仍能核对车次。"
    }
  }
}
```

- 体验 Owner 汇总一份回执。`author`、`reviewer` 写实际会话标识。独立评审要求两者不同。无法隔离时如实填写实际执行者，`isolation` 填 `degraded`，另填 `limitation` 说明原因和影响，告知用户。不得把自检写成独立评审。`flow.py report` 的历史记录展示本轮路线、适用的选案及评审隔离情况。
- `pages` 逐项覆盖派发的全部页面，写可核对的状态、条件、观察和结论。仅 `explore` 在 `exploration` 记录代表页、依据、最终轮候选及取舍。单案另填 `single_reason`。脚本核对编号、来源、维度、候选名、观察是否雷同、选择及隔离声明，无法据此证明稿件内容、真实隔离或审美质量。评审者要打开原稿和可操作稿复核。
- 完整依据、反例、局限和复评结果进入 `experience/interaction-spec.md` 或 `experience/visual-spec.md`，交互文案、适配与[动效](motion.md)按原分工交付。评审后先修阻断问题、复测关联状态，再封存规格、页面契约和对照图。内部试选不消耗阶段返工次数。没有可行解时不硬选，按原因交 `fail` 或 `needs-human`。未派发 `design_review` 的旧单沿用原回执。

## 修订和验证

- **中途补稿或撤稿。** 按实际授权更新原件登记，保留既有归档。仅设计变化时执行 `flow.py revise <需求标识> ux --design-input visual --reason "补交视觉稿"` 等命令。撤回全部正式稿时按[修订规则](requirement-flow.md#9-确认修订和异常恢复)移走原稿并指定 `none`。重读派发，不能沿用旧路线的评审。业务范围或核心产品流程变化须退回需求修订。
- **工程与质量。** 只接收定稿和适用原件。实现后由未见过设计和路径的另一位走查者进行首次体验盲测。报告保存后再对照原件、页面约定和最终渲染图，按[页面验收](page-fidelity.md)复核当前构建。
- **知识沉淀。** 可复验的取舍与反例按[知识生命周期](knowledge-lifecycle.md)交给知识团队。明确获准复用的用户纠正保留脱敏出处、任务、例外与复核条件。涉及 UX/UI 规范时按领域起草，不能把 AI 自选或一次交稿推成长期偏好。

### 怎样回归

在插件仓库运行 `python -m unittest discover -s delivery-flow/scripts -p test_ux_design.py`。这组[分流测试](../../delivery-flow/scripts/test_ux_design.py)覆盖补稿、撤稿、切换模式、旧单续跑、原件约束、单案例外和评审降级。完整流程另跑 `python -m unittest discover -s delivery-flow/scripts`。

人工或模型复核可从三个技能的 `eval/evals.json` 选场景。[研究题](../../teams/experience-polish/skills/volvra-design-research/eval/evals.json)检查证据边界，[试选题](../../teams/experience-polish/skills/volvra-design-exploration/eval/evals.json)检查候选是否真的可操作，[评审题](../../teams/experience-polish/skills/volvra-design-critique/eval/evals.json)检查是否越权改稿、混用首评和复评。文本推演只能验证决策，涉及布局、输入和反馈的结论须在相应环境下操作。

## 方法来源

将以下开源项目的方法改写为 Volvra 的任务和验收要求。链接固定到研究时的源码版本。运行时无需安装这些项目。

| 参考项目 | 采用的方法 | 在 Volvra 的落点 |
| --- | --- | --- |
| [Emil Kowalski / Skills](https://github.com/emilkowalski/skills/tree/3ee2f065beba5b627beba0217d79d17b9c2a8423) | 区分可测事实与推断，同条件比较可操作方案，保留明确纠正的适用范围 | 设计研究、方案试选、知识沉淀 |
| [Impeccable](https://github.com/pbakaus/impeccable/tree/814eac1833422d0d17069e36d81cffcf32acd73e) | 按页面用途选方向，先看渲染结果再读评价，检验装饰对任务的作用 | 视觉设计、定稿前评审 |
| [Jakub Krehel / Skills](https://github.com/jakubkrehel/skills/tree/0c1a63218beb7600046ab5e8b5bd6b6518468a36) | 从排版到焦点、动效打断等细节逐项复核 | 交互、视觉、文案、适配、动效和还原走查 |
| [UX Wise Agent](https://github.com/marvinrez/ux-wise-agent/tree/a42b6c0e3bdfabd1125c5e69bb94b316f5bb8f97) | 比较任务收益与误操作代价，用反例推翻假设，保留取舍条件 | 设计研究、评审和冲突退回 |
