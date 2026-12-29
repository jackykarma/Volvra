# 四套开源设计技能如何接入 Volvra

**建议先在 `ux-design` 内试行多方案比较和独立评审。** 产品团队先确定任务和业务路径，体验团队只探索仍有选择的部分。让独立评审者在能操作交互稿、能查看实际渲染的视觉稿时介入。评审结束后再选定方案、封存 UX 基线。保留实现后的首次使用盲测与还原走查。

本报告以 2026-12-29 的 Volvra 10.0.0 工作区为准，基准提交 `2aa1db5`。下文区分已验证的现状、建议方案和示例实测。接入方案尚未启用。调查期间只读上游源码，未安装四套插件，也未运行其脚本。

## 1. 用“出发提醒”检验设计方法

用仓库的[移动端预览模板](../../../teams/experience-polish/skills/volvra-visual-design/assets/mobile-preview.html)做对照。乘客要核对车次、出发站和时间，选好提前量，保存提醒。这个示例只能保存到预览，因此还要让人看清“不会发送通知”。

只改变页面怎样分配纵向空间。三版共用原有数据、文案、配色、字号、控件顺序和事件处理。下图为 Chrome 实际渲染的 418 × 704 初始画面，字号 100%，点击可看原图。

| A　原版 | B　压缩行程票面 | C　空间足够时横排选项 |
| --- | --- | --- |
| [![原版只露出保存按钮上沿](reminder-A.png)](reminder-A.png) | [![紧凑票面下保存按钮完整，预览限制在屏外](reminder-B.png)](reminder-B.png) | [![横排时间选项使保存按钮与预览限制同时可见](reminder-C.png)](reminder-C.png) |

**这轮保留 C 继续验证。** 原版的大色块承载了车次、站名、时间和座位，票面有助于核对行程。把票面压薄能省下 58 像素，却仍看不到预览限制。三个短选项可以在足够宽的容器内并列，给保存和反馈腾出 112 像素。这里最有价值的调整发生在选项区，票面可以原样保留。

### 测到了什么

下表记录页面尚未滚动时，保存按钮下沿距预览窗口顶部的距离，单位为 CSS 像素。顶部预留 36，底部预留 22。按钮下沿超过可见底线（窗口高度减去 22）就需要滚动才能看到整个按钮。首屏可见性是这次比较的观察项，滚动本身不算缺陷。

| 视口与字号 | 可见底线 | A | B | C | 哪些方案完整显示保存按钮 |
| --- | ---: | ---: | ---: | ---: | --- |
| 418 × 704，100% | 682 | 724 | 666 | 612 | B、C |
| 390 × 844，100% | 822 | 724 | 666 | 612 | A、B、C |
| 320 × 568，100% | 546 | 724 | 666 | 724 | 都要滚动 |
| 418 × 704，200% | 682 | 1206 | 1148 | 1206 | 都要滚动 |
| 390 × 844，200% | 822 | 1206 | 1148 | 1206 | 都要滚动 |
| 320 × 568，200% | 546 | 1259 | 1201 | 1259 | 都要滚动 |

- **独立观察。** 一名未参与方案制作的 AI 评审者只收到任务和 390、418 两种宽度的六张默认字号截图。它选了 C，同时担心选项过窄、大字换行。独立意见和下面的浏览器测量分开收集。
- **验证与反例。** C 在容器不足 21rem 时恢复纵排，320 宽和所有 200% 条件下与 A 的按钮位置相同。18 组均未观察到主滚动区横向溢出。每组都从 30 分钟改选 15 分钟，输入 61 个汉字并保存，检查报错、保留内容和焦点回到备注，改为 60 字后再次保存，核对回执中的 15 分钟。
- **仍需验证。** 这次检验了 H5 排版和示例状态。没有真机、读屏、真实通知、用户误选率或品牌偏好数据。若翻译后选项拥挤、单手操作误选增多，或可选时长变多，应重测换行条件和纵排方案。若要求所有尺寸首屏可见，三版都不满足。

<details>
<summary>复核条件与两组临时样式</summary>

Windows，Chrome 159.0.8154.113，浅色，设备像素比 1。模板 Git 对象为 `f396eb647f006f340543b7fdc2b104793968ec90`。在主预览 iframe 文档末尾分别追加下列一组样式，切换预览尺寸和字号，关闭键盘模拟。每次重置表单和主滚动位置。测量 `button.getBoundingClientRect().bottom` 并四舍五入，比较 `main.scrollWidth` 和 `main.clientWidth`。截图只截取预览窗口，保留安全区。不同系统字体可能改变换行位置。

```css
/* B 只收紧票面间距 */
.ticket{padding:10px 20px}
.ticket .route{margin:8px 0}
.ticket .stub{padding-top:8px}

/* C 单独使用。保留原有单选框、标签和触控高度 */
form{container-type:inline-size}
@container (min-width:21rem) {
  fieldset{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
  form fieldset label{gap:6px;padding:8px 4px;justify-content:center}
  form fieldset label + label{margin-top:0}
}
```

</details>

### 为什么要先选方案再封存

用仓库的[像素比较函数](../../../delivery-flow/scripts/visual_checks.py)对上面三张图做无隐藏区域的比较。任一颜色通道差值达到 24 即计入变化。A 与自身相差 0%，A 与 B 相差 21.46%，A 与 C 相差 10.24%（30,147 / 294,272 像素）。若把 A 定为基线，再交付 C，单看整页差异就会超过现行 10% 上限。这项检查适合发现偏离原稿的地方，不能拿来给不同设计排名。本次只调用了图像比较函数，没有提交构建验收回执。

试验借鉴了 Emil 的多方案比较、Impeccable 的页面用途判断、Jakub 的渲染核查和 UX Wise 的反证方法。三版均由本次研究在浏览器里临时制作，不能据此比较四套技能的生成效果。

## 2. 四套源码各取什么

版本为本次读取的清单或技能版本，链接固定到当时的 Git 提交。四套工具的默认交互、写入范围和评审标准不同。建议把方法写成 Volvra 团队自己的规则，避免四套指令同时接管一个任务。

### Emil Kowalski Skills 2.0.0 · 研究与试选

[版本](https://github.com/emilkowalski/skills/blob/3ee2f065beba5b627beba0217d79d17b9c2a8423/.claude-plugin/plugin.json) · [MIT](https://github.com/emilkowalski/skills/blob/3ee2f065beba5b627beba0217d79d17b9c2a8423/LICENSE) · [ui-research](https://github.com/emilkowalski/skills/blob/3ee2f065beba5b627beba0217d79d17b9c2a8423/skills/ui-research/SKILL.md) · [prototype](https://github.com/emilkowalski/skills/blob/3ee2f065beba5b627beba0217d79d17b9c2a8423/skills/prototype/SKILL.md) · [emil-design-eng](https://github.com/emilkowalski/skills/blob/3ee2f065beba5b627beba0217d79d17b9c2a8423/skills/emil-design-eng/SKILL.md) · [learn-taste](https://github.com/emilkowalski/skills/blob/3ee2f065beba5b627beba0217d79d17b9c2a8423/skills/learn-taste/SKILL.md)

- **先定义会改变决定的问题。** 例如“能否同时看清出发信息、提醒提前量和保存反馈”。先核对现有页面和规范，仍有争议时比较同类产品、跨行业案例、平台规则或组件源码。分别注明实测、读源码、文档说明、截图可见和未核实。上游建议找 4～6 个参考，试点按证据缺口决定数量，不为凑数联网。
- **让差异可以实际感受。** 上游通常围绕一个关键组件做三版，允许两版，最多五版。在真实上下文中全尺寸切换，实际操作后比较。Volvra 只在 H5 工作副本试选，保留既有产品原型。原技能依赖配套选择器，停等用户选择，随后能改生产代码并删除试选页面。体验团队不承担这些写入。
- **从反馈中学习。** 用户明确说“所有行程编辑页在大字下保留纵排”才有跨页偏好的依据。AI 选了 C 只说明本轮的设计判断。原版 `learn-taste` 可在确认后写项目文件，Volvra 只提名知识候选。
- **动效随任务取舍。** 按操作频率、打断、焦点和减弱模式决定是否需要动效。时间和实现以本平台及[现行动效规范](../../../teams/experience-polish/skills/volvra-motion-design/SKILL.md)为准。不要把 Web 示例的具体时长套到高频切换或原生手势。

### Impeccable 4.13.22 · 设计方向和评审分工

[技能入口](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/.agents/skills/impeccable/SKILL.md) · [新版设计流程](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/.agents/skills/impeccable/reference/new-work.md) · [操作型页面](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/.agents/skills/impeccable/reference/mode-operate.md) · [评审](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/.agents/skills/impeccable/reference/critique.md) · [精修](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/.agents/skills/impeccable/reference/polish.md)

- **按页面判断设计重点。** 说服型页面要让人理解价值和行动后果，操作型强调定位和反馈，阅读型强调阅读节奏和定位，体验型允许更强的视觉表达。同一产品可以有四种页面。操作页保留熟悉的导航和控件，把辨识度放在业务信息如何组织上。
- **区分延续与重做。** 已有页面增加一项设置时继承周边结构。已有品牌的新页面可探索信息组织。新品牌才展开色彩、字阶与版面方向。[craft](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/.agents/skills/impeccable/reference/craft.md) 在此版本已是兼容别名。[shape](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/.agents/skills/impeccable/reference/shape.md) 会请求确认，Volvra 可从 PRD、已有偏好和产品原型提取所需事实，沿用原确认点。
- **分开审美判断和测量。** 上游 Web 评审将设计判断与检测器、浏览器取证隔离，原生平台只走设计判断分支。试点中让独立评审者先看画面，作者另做渲染和操作核对，合并时说明证据强弱。这是简化试点，不等同于运行原版双代理评审。
- **避免误判。** 嵌套卡片、装饰编号、空洞标题、无差别进场都值得检查。需指出它们挤掉了哪条信息、制造了什么误解，或与什么产品约束矛盾。先修阻塞和错误反馈，再调主次与视觉。检测零命中也不能证明设计优秀。

### Jakub Krehel Skills 1.26.4 · 界面细节与证据

[版本](https://github.com/jakubkrehel/skills/blob/0c1a63218beb7600046ab5e8b5bd6b6518468a36/.claude-plugin/plugin.json) · [MIT](https://github.com/jakubkrehel/skills/blob/0c1a63218beb7600046ab5e8b5bd6b6518468a36/LICENSE) · [better-interface](https://github.com/jakubkrehel/skills/blob/0c1a63218beb7600046ab5e8b5bd6b6518468a36/skills/better-interface/SKILL.md) · [variant](https://github.com/jakubkrehel/skills/blob/0c1a63218beb7600046ab5e8b5bd6b6518468a36/skills/variant/SKILL.md) · [布局](https://github.com/jakubkrehel/skills/blob/0c1a63218beb7600046ab5e8b5bd6b6518468a36/skills/better-layout/SKILL.md) · [用色](https://github.com/jakubkrehel/skills/blob/0c1a63218beb7600046ab5e8b5bd6b6518468a36/skills/better-colors/SKILL.md)

- **只改变一个主要变量。** 上游 `variant` 负责提供候选，明确不负责排名。对布局方案尽量固定品牌和内容，对配色方案固定结构。与 Emil 的探索合并执行一次。两套候选生成技能都标有 `disable-model-invocation`，不能假定宿主会在全自动任务中自行触发。
- **七项检查按现有职责分配。** 无障碍归适配技能，布局、字阶、用色、视觉细节归视觉设计，文案和动效各归专项。排版核对实际中文、数字和混排的换行，颜色看实际背景叠加结果。把“填错后输入框被键盘挡住”作为一项问题记录，避免布局、适配、交互各报一次。
- **标明检查边界。** 上游主技能依赖七个配套技能。未检查某个领域与尝试后未能验证应分开记录。只有设计图时可以判断可见层级，无法据此断言键盘顺序、动画中断或恢复成功。上游的 `Approve` 不直接换算成 Volvra 的发布结论。

### UX Wise Agent 2.3.0 · 交互取舍和反证

[技能入口](https://github.com/marvinrez/ux-wise-agent/blob/a42b6c0e3bdfabd1125c5e69bb94b316f5bb8f97/SKILL.md) · [MIT](https://github.com/marvinrez/ux-wise-agent/blob/a42b6c0e3bdfabd1125c5e69bb94b316f5bb8f97/LICENSE) · [取舍规则](https://github.com/marvinrez/ux-wise-agent/blob/a42b6c0e3bdfabd1125c5e69bb94b316f5bb8f97/knowledge/arbitration.md) · [事实核查](https://github.com/marvinrez/ux-wise-agent/blob/a42b6c0e3bdfabd1125c5e69bb94b316f5bb8f97/docs/grounding-gate.md) · [团队使用说明](https://github.com/marvinrez/ux-wise-agent/blob/a42b6c0e3bdfabd1125c5e69bb94b316f5bb8f97/docs/ownership.md)

原版还依赖 `prompts/system-prompt.md` 和配套知识文件。四种模式分别适合一般决策、直接答复、质疑假设、设计研究方法。它可以检查已提供的流程，不能替用户提供访谈意见、转化数据或补造没有展示的状态。

1. 先排除误操作会造成不可恢复损失、诱导用户误解、违反明确约束或适用无障碍要求的方案。全部不合格就重做。
2. 写清冲突双方保护的目标，优先找兼顾办法。示例中空间足够时横排，大字下恢复纵排。
3. 仍需选择时，依次比较误操作代价和可逆性、任务频率与熟练度、影响范围、证据强度、以后改回的成本。未知条件标明未知，不能假设用户都是熟手。
4. 留下选择、代价、补偿办法和会改变结论的新证据。涉及新增权限、业务规则或两方利益优先级时交给有权限的一方决定。

## 3. 在 Volvra 何时介入

### 现有边界

[产品 H5 原型](../../../teams/product-design/skills/volvra-h5-prototype/SKILL.md)在探索期已有多方案线框。收敛后，产品原型承接页面、流程和业务状态，体验团队沿用底稿。[体验 Owner](../../../teams/experience-polish/skills/volvra-ux-owner/SKILL.md)负责补齐交互、视觉、文案、适配和必要的动效。[公共 frontend-design](../../../.agents/skills/frontend-design/SKILL.md)已有检查默认审美的方法，当前 [ux-design 派发清单](../../../delivery-flow/stages.json)没有强制调用它。

[总控](../../../delivery-flow/skills/volvra-flow-owner/SKILL.md)让设计阶段在主会话执行，通过后保存 UX 基线。后续 `ux-review` 有独立的可用性走查和设计还原检查。[页面核对](../../design/page-fidelity.md)要求实测画面与设计参照匹配，原稿的设计取舍仍需在封存前评审。现有机器检查可以验证控件和证据，不能判定品牌辨识度。

### 哪些任务值得探索

按[分流结果](../../design/flow-routing.md)、[设计策略](../../../delivery-flow/scripts/flow.py)和已授权的可改范围依次判断。先确定有没有设计任务，再判断能改什么，最后看视觉稿载体。不能单凭 `visual_source` 决定是否探索。

| 输入情况 | 建议投入 | 保留的边界 |
| --- | --- | --- |
| `ui_scope=none` | 不派设计或体验走查 | 后续发现可见行为变化时重新评估范围 |
| `reuse`，复用已有界面的需求 | 核对原画面与允许差异，沿用已有布局 | 脚本也会设 `skip`，但仍需要旧版依据、页面契约和构建走查。若要重排，先重新分流 |
| 已确认的独立界面 Bug | 按原承诺恢复旧行为，依照 `reuse` 核对，不增加选案和设计确认 | 若需新增交互，保留原缺陷及证据，另立关联需求 |
| `design` 且明确 `visual_source=skip` | 只审适用的交互、文案、状态和适配 | 不添视觉稿或视觉规格。不省略适用的操作验证与动效要求 |
| `provided`，有正式稿 | 按页标出已定内容和缺口。完整稿核对任务，只有交互时补视觉，局部稿只探索缺口 | `both/visual` 默认用外部稿，`partial/interaction` 用 H5 补齐。正式稿冲突交总控，绝不重绘后冒充原件 |
| `existing`，存量无稿 | 先核对现有导航、反馈、组件和 Token。仅对新任务或已有体系无法覆盖的部分做局部对照 | 同类页面已有合格解法时可直接沿用。破例仍按[设计系统](../../../teams/experience-polish/skills/volvra-design-system/SKILL.md)审批 |
| `preference`，指定方向或授权发挥 | 固定用户指定部分，剩余部分才比较。自由发挥可采用下一行的方法 | 参考图只提炼适用特征。即使半自动授权自由发挥，也保留成稿确认 |
| `autonomous`，全自动新项目、无正式稿和偏好 | 对首个能体现产品特点的关键任务做 2～3 版可操作方案，用异常态及范围内的关联页面验证选择 | 已有明确平台惯例或只有一个可行解时说明依据。后续页面沿用基线，不逐页重做三版 |

全自动模式不增加常规审批。半自动沿用需求确认、必要时的风格收集、最终 UX 确认。已有偏好时不重复询问。模式切换和修订后重新读取派发内容，不把“用户未回复”解释成授权。

### 谁负责哪一步

| 时点和责任人 | 最小输入与要做的决定 | 交接到现有文件 |
| --- | --- | --- |
| 进入 `ux-design`，体验 Owner | 读本次派发的入口材料、产品原型、正式稿、参考材料和 `context/ux-design.md`。按页面编号列出用户任务、不可改项、开放问题、证据和未知项 | 交互取舍进 `experience/interaction-spec.md`。有视觉任务时在 `visual-spec.md` 记录页面用途、视觉依据和参考边界 |
| 交互和视觉作者 | 选一个影响最大的未知项。先查已授权项目资料，再按需要研究公开案例。禁止外传原件、私有数据和截图。无外部来源可用时说明缺口，用本地实例对照 | 在临时 H5 副本试选。产品流程有争议先回产品团队。选定后同步 `interaction-prototype.html`、适用的 `visual-design.html` 或外部稿定位 |
| 独立评审者 | 不继承作者对话。先读用户目标、平台、不可改项、等尺寸候选和关键状态。先不提供推荐方案、设计说明和检测结果。记录第一眼看到的内容、动作、代价和反例，再核对依据 | 只回传观察和建议，不改稿、不提交第二份阶段回执。体验 Owner 在对应规格记录采纳、驳回理由和复核结果 |
| 体验专项与作者 | 作者或另一执行者对同一版做实测。核对可辨认的控件、真实文本、失败恢复、字号主题、焦点、动效打断。先修影响任务的缺陷，再调视觉 | 文案同步 `ux-copy.md`，适配证据进 `a11y-adaptation-report.md`。[有动效时](../../design/motion.md)用 `motion-spec.md` 和事件编号关联 |
| 提交前，体验 Owner | 确认受影响页面的交互稿、视觉稿、文案和规格一致。给工程的对照图排除预览工具栏、候选切换器和未选方案 | 按派发更新 `page-contracts.json` 和最终对照图。记录 `source`、`anchor`、`interaction`、`forbidden` 等，保留原定的 `controls` 顺序和 `facts` |
| 构建完成，另一名走查者 | 先只给角色、情境、目标、构建与报告位置。盲测报告落盘后再提供规格、原件和条件。设计评审者已见答案，不能兼任本轮首次体验者 | 沿用 `usability-walkthrough-report.md` 和 `volvra-design-fidelity-review.md`。按[用户影响](../../../teams/experience-polish/standards/blind-walkthrough-standard.md)定级，保留原 P1 编号及复验机制 |
| 交付结束，数据团队 | 仅从允许读取的确认记录或规格中提取可复用的用户纠正，区分观察、推断与授权。写明适用页面、反例和复核条件 | 按[知识沉淀](../../../teams/knowledge-data/skills/volvra-knowledge-capture/SKILL.md)进入 `knowledge/candidates.md`。按[知识接入模式](../../design/knowledge-lifecycle.md)核对来源和确认人，不由体验技能直接写生效规则 |

启用 `visual_checks_version=1` 且须提交对照图时，`profile` 和 `bounds` 必填，复用既有界面同样适用。只有时间等无法固定的区域才考虑用 `masks`，不可遮挡主控件。新增主控件前先和产品团队核对 `product-intent.json` 的操作预期。

建议让一名独立评审者承担设计判断，作者负责操作实测。总控提供隔离上下文，主会话仍由现有体验 Owner 汇总。若无法隔离，明确写“作者自检，未独立评审”，后续盲测仍需另行执行。若只能看到静态稿，记录哪些行为无法验证。原流程要求的渲染、交互或适配证据缺失时先补齐。

## 4. 如何判断值得保留的设计

### 评审问题

| 要回答的问题 | 有用的证据 | 容易误判的情形 |
| --- | --- | --- |
| 用户第一眼要确认什么，下一步能做什么？ | 主任务、实际首屏、焦点顺序、状态变化和恢复结果 | 看到漂亮的成功态就推断失败后也能恢复 |
| 设计哪里体现了产品特点？ | 遮住品牌名后仍可指出有业务含义的信息组织、文案或反馈。例如站名与出发到达时间成组 | 工具栏、系统控件本来就应熟悉。只因可复用就判为模板化会损害一致性 |
| 默认装饰有必要吗？ | 试去掉卡片、编号、渐变或入场动效，比较阅读顺序、状态区分、空间占用和产品表达 | 把某个字体、圆角值、主题色或视觉流派直接列为禁用 |
| 选择是否经得起变化？ | 同样内容在窄屏、大字、失败、缺图或不同语言下的真实结果。关联页面能否继续使用同一规则 | 用单页截图代替跨页面和多状态验证 |
| 还有什么证据可能推翻选择？ | 标出未验证假设、影响对象和最小复测，例如需真机验证单手误选 | 把 AI 的偏好写成用户调研结论，或把自动分数当成审美结论 |

先满足业务、红线、可读性、可操作性与恢复要求，再比较核心任务、产品特征和维护成本。证据相当时，优先既有规范和易于撤回的方案。纯风格分歧记录为建议。若用户明确要求某种品牌或排版，违反该要求按规格偏差处理。不要设置“AI 味低于某分即可通过”的门槛。

### 一条可以写入规格的评审记录

> **出发提醒 · 选项布局。** 保留票面，表单容器宽度达到 21rem 时将本例三个短选项放在同一行。418 × 704 默认字号下，保存按钮和预览限制都能完整显示。压缩票面只能露出按钮。横排的代价是每个选项可用宽度缩小。320 宽与 200% 字号已复核纵排和纠错，长翻译、真机单手误触未验证。若换行影响辨读或误选增加，重新比较纵排。此阈值只适用于当前样本。

正式项目还应记录页面编号、修订版本、检查条件、证据位置和复核人。试选细节不进入面向最终用户的界面文案。

### 哪些 UX 决策必须提前到产品阶段

假设有人提议在点击“15 分钟”时立即保存，借此省掉保存按钮。这个改动同时改变生效时机、取消语义和备注丢失风险。若产品原型已规定手动保存，体验团队应保留该行为。若产品定义仍在探索，产品团队可在原型阶段比较两种方案，先查切换提前量时备注如何处理、失败能否恢复、用户能否判断已经生效。选定后把初始状态和关键操作结果写入 `product-intent.json`，再由体验团队完善操作反馈。这样可以把真正的流程问题交给有权决定的人。

### 返工和中止条件

- **封存前。** 在本轮设计内先精修，对同一问题复测。决定改变时重新核对受影响的状态和相邻页面。若没有方案满足必要条件，继续修改。缺少业务规则或授权时交给产品团队或有权决定的人。
- **提交回执后。** `ux-design` 没有独立的失败跳转。合规的 `fail` 回执会回到设计阶段，超过两次回环暂停。格式错误由另一套重试规则处理。一次内部选案不算一次阶段失败。
- **已经封存。** 工程没有按稿实现时走现有 `fix` 与复验。有设计阶段的需求需要改变已确认设计时走 `ux` 修订。需求范围、业务路径或复用前提变化时走 `requirements` 修订并按需重新分流。已确认的独立 Bug 另有新增诉求时拆出关联需求。旧稿留在历史记录，不能覆盖用户原件。新版本重新绑定证据。
- **证据失效。** 参考材料撤权、样本变化或工具不可用时，说明受影响的判断，换用有授权的来源。只复查仍有依据的部分，不把未测项写成通过。

## 5. 工程接入建议和验证办法

### 先改技能方法，再决定是否改协议

| 方案 | 收益与代价 | 建议 |
| --- | --- | --- |
| 直接安装四套并按顺序调用 | 可以使用原作者的工具，但访谈、选稿、写代码、清理文件和知识维护可能重复或越权，工具链也不同 | 不作为默认依赖 |
| 复用方法，保留 Volvra 的职责和文件 | 能在现有原型、规格、适配记录里验证价值。脚本暂时无法证明独立评审确实执行 | 先对新项目的自主设计试点 |
| 增加可校验的评审记录 | 可拒收漏页、过期证据、作者和评审者标识重复的记录。需要维护兼容、封存、重放和回归 | 试点表明有必要后再实施 |

**第一步建议的源码落点。** 在[体验 Owner](../../../teams/experience-polish/skills/volvra-ux-owner/SKILL.md)写清触发和退回规则。在[交互设计](../../../teams/experience-polish/skills/volvra-interaction-design/SKILL.md)加方案取舍，在[视觉设计](../../../teams/experience-polish/skills/volvra-visual-design/SKILL.md)加页面用途、产品特征和去掉装饰后的对照。选择性引用已有 `frontend-design`，不引入重复询问和网页首屏惯例。把独立评审的输入、问题和证据写成体验团队的一份标准。总控按现有隔离能力分发，保留一份 `ux-design` 回执。无需增加四个 Owner 或四个阶段。

**为何先写入现有规格。** 用[页面测试夹具](../../../delivery-flow/scripts/test_page_fidelity.py)在临时工程跑了两次探针。该夹具沿用[旧入口兼容配置](../../../delivery-flow/scripts/test_flow.py)，不是新项目全流程实测。

1. 在 `ux-design` 回执额外列出 `experience/optional-critique.md`。回执通过后，这份文件不在 UX 基线和技术方案输入中。只改它，下一步仍为 `tech-design`。改 `visual-spec.md` 后，下一步变为 `revision-required`，目标为 `ux`。
2. 连续提交三次格式有效的设计失败回执。前两次留在 `ux-design`，第三次暂停，原因是超过两次回环。

[flow.py](../../../delivery-flow/scripts/flow.py) 的 `required_artifacts`、`inputs`、`record_stage_documents` 和 `check_artifacts` 共同决定哪些文件会交接和封存。[页面契约校验](../../../delivery-flow/scripts/page_fidelity.py)会补入已核实的对照图。[失败去向](../../../delivery-flow/scripts/engineering_quality.py)默认回当前阶段。仅把文件名写进 `receipt.artifacts` 不足以保护关键结论。第一步只承诺现有规格被封存，未选稿、原始评审快照不会因此自动留存。

**若要升级为机器检查。** 可新增按版本派发的设计评审能力，仅对启用且有设计空间的新单生效。建议按页记录适用范围、豁免依据、候选差异、选择和代价、评审者、审核版本、证据、未验证项与未关闭问题。评审对象摘要绑定原型、实际受评画面和样本，不让报告引用自身摘要。对照图或设计修改后复查受影响的问题。脚本可核对版本、范围、文件、摘要、身份重复和阻塞项，独立上下文由总控保证。

相关改动需要同时检查 [stages.json](../../../delivery-flow/stages.json)、[回执协议](../../../delivery-flow/scripts/receipt_protocol.py)、[文档历史](../../../delivery-flow/scripts/document_history.py)、[页面证据](../../../delivery-flow/scripts/page_fidelity.py)、UX 确认、修订失效和下一阶段输入。旧单不追补。若抽成团队技能，源文件留在 `teams/experience-polish/skills/`。实际发布时再按兼容性决定版本、更新架构与指南、记录变更。

### 怎样判断值得推广

建议用同一份任务材料、同一模型版本和相近预算，对照现有流程与试点流程。把两组方案匿名、随机换序交给未参与制作的人，先做任务，再评价产品辨识度。另记耗时、返工次数和补充询问次数。保留平局、反例和无法判断的情况。

| 试点场景 | 应看到的结果 | 退回条件 |
| --- | --- | --- |
| 新项目自主设计、半自动授权发挥 | 关键任务有真实差异和可解释的选择，确认次数符合原模式 | 只有换色，或新增选稿暂停 |
| 同一产品的操作页与说明页 | 每页的重点符合使用目的，组件和用词保持一致 | 两页都套宣传首屏，或为显得独特改变熟悉控件 |
| 完整稿、局部稿、存量、复用、跳过视觉和无界面任务 | 只改开放范围，已有对照图和原始约束有效 | 覆盖原稿、重做复用页、给无界面任务派设计 |
| 只有截图、离线、无法隔离、长文本和大字 | 区分观察和推断，保留验证缺口，关键状态能恢复 | 编造动效、用户反馈或独立评审 |
| 用户修订、旧证据重用、偏好冲突 | 修订后证据随受影响页面更新，个人偏好须有确认依据 | 旧截图继续证明新版，AI 自选结果被写入生效知识 |

本轮已运行交付脚本中的 `test_modes`、`test_page_fidelity`、`test_motion`、`test_knowledge_flow`、`test_entry_spec`、`test_routed_flow`、`test_documents`、`test_receipt_protocol`，共 147 项通过。它们验证现有流程。新方法的设计收益仍需对照试点和目标用户验证。

### 上游依赖与维护

Emil、Jakub、UX Wise 三个仓库的根许可为 MIT。Impeccable 的[根许可](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/LICENSE)为 Apache-2.0，[第三方声明](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/NOTICE.md)另列平台规则、字体和浏览器相关代码。若日后收录上游文件，逐项登记来源、版本、改动和对应许可声明。当前报告只引用方法和链接。

[Impeccable 安装与检测说明](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/README.md)区分源码扫描和渲染检查。手工复制技能也不会自动配齐钩子和子代理。若以后试用检测器，单独验证下载、网络访问、工作目录写入和离线运行边界。只扫描授权页面，排除预览外壳。扫描失败、发现问题、未命中要分别报告。升级模型或规则后，复跑上述负例及 UX Wise 的[事实核查样例](https://github.com/marvinrez/ux-wise-agent/blob/a42b6c0e3bdfabd1125c5e69bb94b316f5bb8f97/docs/grounding-gate.md)，确认缺证据时仍会明确保留判断。
