# 02　哪些开源技能值得引入 Volvra

最值得先试的是两种做法。澄清时用反例划清业务对象和操作范围。做 H5 时让评审者从同一初态重走操作，看到每一步改变了什么。现有产品技能已经具备按依赖追问、编号追溯和独立评审的能力，可以在原处补强。

本次按方法能否解决具体交付问题选取样本。下文链接固定到调研时读取的提交，方便日后比较。研究只读上游源文件，未安装上游插件、执行其脚本或比较模型表现。

## 1. Matt Pocock 的访谈与领域建模

| 上游源码 | 方法与代价 | Volvra 的对应位置与取舍 |
| --- | --- | --- |
| [grilling](https://github.com/mattpocock/skills/blob/558baad362af1352fb24c7998d758ba15ed8d581/skills/productivity/grilling/SKILL.md) | 把决策按依赖拆开，每轮询问前提已经明确的问题，答复后重新排列。要求给推荐答案，提问方式便于直接同意 | [需求澄清](../../../teams/product-design/skills/volvra-requirement-analysis/references/clarification.md)已有分批、重新排序、先查事实等做法。保留其对单次提问量和授权的限制。缺少依据时给出选项与后果，避免推荐诱导默认同意 |
| [grill-with-docs](https://github.com/mattpocock/skills/blob/558baad362af1352fb24c7998d758ba15ed8d581/skills/engineering/grill-with-docs/SKILL.md) | 入口只组合访谈和领域建模，记录能力来自下一个技能 | [产品 Owner](../../../teams/product-design/skills/volvra-product-owner/SKILL.md)可以在同一轮澄清中安排两种工作。单引入入口文件得不到完整能力 |
| [domain-modeling](https://github.com/mattpocock/skills/blob/558baad362af1352fb24c7998d758ba15ed8d581/skills/engineering/domain-modeling/SKILL.md) | 发现同名异义时查术语表、代码与具体情景。术语确定后及时记录，难撤回、难从结果看懂且确有取舍的决定单独保留理由 | 在[需求分析](../../../teams/product-design/skills/volvra-requirement-analysis/SKILL.md)和澄清时记录含义与反例，在 PRD 第 3 节统一术语。只把已核实、跨需求有效的结论按[项目知识流程](../../design/knowledge-lifecycle.md)交给知识团队 |

### 用“选择”检查这套方法

在[相册 15.1](../../../teams/product-design/skills/volvra-h5-prototype/eval/files/current-trash-page.md)中，“进入多选模式”和“有选中项”是两件事。若作者想当然地将它们合成一个“选中”状态，即使提问很多，也可能漏掉整个分支。

| 只改变一个条件 | 已能查到的事实 | 仍要核实的结论 |
| --- | --- | --- |
| 进入“最近删除”，未点“选择” | 页面无固定底栏 | 本次需求是否改变入口或底栏？原件未要求改动，先沿用现状核对 |
| 点“选择”，尚未勾选 | 底栏为“全部恢复”“全部删除” | 不应套用“零选中就禁用操作”的通用做法 |
| 勾选一项 | 按钮变为“恢复”“删除” | 已选对象到期后，剩余选中数和下一步操作对象是否变化？ |
| 在选中项即将到期时打开删除确认框 | 现状有不可撤销提示和取消入口 | 若此时后台清理了最后一个选中项，原确认动作还能提交吗？允许扩大到全部项目吗？ |

最后一行是本研究构造的反例。用户只选了照片 A，列表中还有 B。若 A 消失后，确认删除会连 B 一起删掉，就超出了原有选择。建议明确禁止这类范围扩大。至于关闭对话框、提示状态变化还是允许重新选择，仍需核对来源和授权。不能把这几种候选行为写成已有规则。

引入这种方法的收益可以从提问本身观察。已有材料能回答的内容应该减少重复询问，剩下的问题要能说清不同答案会改变哪个操作、哪份数据或哪项验收。简单文案改动不需要另建领域文档。

## 2. Matt Pocock 的 prototype

[prototype 入口](https://github.com/mattpocock/skills/blob/558baad362af1352fb24c7998d758ba15ed8d581/skills/engineering/prototype/SKILL.md)先区分要验证的是业务逻辑还是页面组织。两条分支可以分别借用。

| 问题 | 上游做法 | 用在 Volvra 哪里 |
| --- | --- | --- |
| 不同事件顺序会产生什么结果？ | [逻辑原型](https://github.com/mattpocock/skills/blob/558baad362af1352fb24c7998d758ba15ed8d581/skills/engineering/prototype/LOGIC.md)把操作和状态变化分开。允许自由操作，也能按步骤从固定初态演练。每一步展示相关状态 | [收敛阶段 H5](../../../teams/product-design/skills/volvra-h5-prototype/SKILL.md)中，主界面让用户自然完成任务。评审面板只在需要时显示当前对象、选择范围、模拟事件和变化结果 |
| 用户怎样更容易理解一项操作？ | [界面原型](https://github.com/mattpocock/skills/blob/558baad362af1352fb24c7998d758ba15ed8d581/skills/engineering/prototype/UI.md)尽量复用已有上下文，用相同输入比较结构不同的版本 | 方向未定时固定照片数量、到期时间和用户任务，只改变需要比较的流程。已有正式稿时保留已确认部分，按[设计来源](../../design/ux-design.md)分工 |

这套上游原型用于快速试验，允许舍弃代码和简化错误处理。Volvra 的收敛原型还要交给体验、研发和质量团队，仍应保留离线单文件、异常与恢复、模拟标识以及 Spec 对应关系。涉及真实数据的清理只用模拟事件展示。

**最小试法**　在两张合成照片中仅选 A，固定触发“A 到期”，检查 B 是否仍在、当前按钮指向谁、原确认是否有效。重置后把到期事件移到打开确认框之前，再看结果。两条路径可以共用一套页面。状态面板直接切到“已过期”只能验证画面，无法说明原操作会怎样结束。

## 3. Paweł Huryn 的 create-prd

[create-prd](https://github.com/phuryn/pm-skills/blob/9af7bfd0bc47fdad43c2eaa7a43cd13918e7aaef/pm-execution/skills/create-prd/SKILL.md)以简短的决策文档为默认输出。它要求写清目标用户、现有做法、替代方案、产品能改变的结果，并核对关键功能和衡量方式是否指向同一个结果。

对回收站需求，正文开头可以用几句话讲清取舍。

> 用户删除照片后，文件仍占空间。11 月客服收到 320 条相关反馈。团队计划将回收站从永久保留改为保留 30 天，再自动清理。这个方案可能减少长期积压，但无法保证刚删除时立即释放空间。需要区分用户是想立刻腾出空间，还是不愿反复手动清空。

上段根据[纪要](../../../teams/product-design/skills/volvra-prd-writing/eval/files/trash-cleanup-notes.md)改写，最后两句是分析。用户行为尚待证实。可将这个问题交给[产品指标设计](../../../teams/product-design/skills/volvra-prd-writing/references/metrics.md)，先看能否从现有反馈中区分两种诉求。没有分母、观察周期和对照时，不能给出投诉率改善的结论。

建议将该做法用于完整规格的目标和范围部分。沿用 [Volvra 的入口差异](../../design/entry-materials.md)，局部增量可以只说明此次为什么变、哪些承诺不变。新旧规格都要保留足以判定行为的条款。强制套用整份市场分析模板会增加小需求的阅读负担。

## 4. GitHub Spec Kit

这是包含多条命令和模板的工作流。下面比较的是四个具体文件，不能把整个工具包的能力都归给写规格这一条命令。

| 源文件 | 可借用的方法 | 适用边界 |
| --- | --- | --- |
| [规格模板](https://github.com/github/spec-kit/blob/571736d35db0f0611f2faf90bc0703f2eb632670/templates/spec-template.md) | 先按重要程度描述可独立验证的用户任务，再列功能、关键实体和结果 | 在完整 PRD 中把关键任务与条款号关联。只引用已有规则，避免两处定义同一阈值 |
| [clarify](https://github.com/github/spec-kit/blob/571736d35db0f0611f2faf90bc0703f2eb632670/templates/commands/clarify.md) | 系统检查数据身份、唯一性、交互、故障和度量，优先询问影响实现或验收的问题 | 借用问题排序。上游的五问上限不适合当作高风险问题已问清的依据 |
| [checklist](https://github.com/github/spec-kit/blob/571736d35db0f0611f2faf90bc0703f2eb632670/templates/commands/checklist.md) | 为当前需求定制审稿问题，分清规格表达与程序行为 | 在[完整性评审](../../../teams/product-design/skills/volvra-requirement-completeness-review/SKILL.md)问“过期时原确认对哪些对象有效？”在原型走查时才操作验证 |
| [analyze](https://github.com/github/spec-kit/blob/571736d35db0f0611f2faf90bc0703f2eb632670/templates/commands/analyze.md) | 只读对照规格、计划和任务，查重复、缺失、术语漂移与冲突 | 迁移的是对照方法。产品阶段已有原件、PRD、页面原意与 H5，直接核对这些材料即可，无需提前要求工程任务单 |

## 5. 应保留哪些本地约定

- [半自动与全自动模式](../../../teams/product-design/skills/volvra-product-owner/SKILL.md)分别处理需要人决定的事项和授权内的假设。即使外部访谈默认推荐某个答案，Volvra 仍应按证据判断是否可以推荐或采用。
- 产品团队按[修订记录](../../design/document-history.md)保留原话、决定与当前有效版本。访谈随手更新独立术语文件、决策文件会多出另一套来源。优先复用已有位置。
- 新交互才进入相应的原型流程。复用界面按旧版核对，无界面需求用可判定场景和数据结果验证。原型不能证明真实性能或真实用户会接受方案。

[查看理论依据](01-spec-quality.md) · [查看本地证据与改进顺序](03-gap-analysis.md)
