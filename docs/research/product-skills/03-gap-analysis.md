# 03　Volvra 产品团队目前要改进什么

**先解决三件事。** 让独立评审者能用具体反例识别同一条承诺在不同材料中的偏差。让 H5 能演示操作过程中对象发生变化时的结果。统一现有标准和样例对“可以交付”的判断。三项都可以先在现有技能和文档位置验证，不必先改流程协议。

以下是修改前的诊断，链接指向工作区现行文件。复核旧文请使用下列提交。

本次以 Volvra 14.3.0、提交 `ef337fda05c75c2af31844e8f35d26b4b0fb31de` 为准。下文区分源码明文、局部实验和待验证的风险。没有运行模型对照评测，不能据此判断哪种问题发生最频繁。

## 1. 现有技能覆盖了哪些工作

| 环节 | 现有能力与依据 | 需要继续核实的地方 |
| --- | --- | --- |
| 判断需求是否值得做 | [需求分析](../../../teams/product-design/skills/volvra-requirement-analysis/SKILL.md)区分事实、决定、建议和推断。[价值评估](../../../teams/product-design/skills/volvra-product-planning/references/value.md)有竞争解释和推翻条件。[产品规划](../../../teams/product-design/skills/volvra-product-planning/SKILL.md)区分承诺和押注 | 已给定方案的任务可跳过部分规划。成稿能否讲清方案如何改善目标、哪项前提仍不确定？ |
| 理解业务 | [需求分析第 5 步](../../../teams/product-design/skills/volvra-requirement-analysis/references/analysis.md#L58)已要求按对象走生命周期、交换事件顺序。[独立挑战](../../../teams/product-design/skills/volvra-requirement-challenge/SKILL.md)另找反例。[存量还原](../../../teams/product-design/skills/volvra-product-reconstruction/SKILL.md)有对象、规则与正反例 | 术语定义、对象关系和不变条件能否被 PRD、H5 与评审者一致采用？尤其注意同名操作改变数据范围的情况 |
| 澄清与验收 | [澄清](../../../teams/product-design/skills/volvra-requirement-analysis/references/clarification.md)按依赖追问。[验收标准](../../../teams/product-design/skills/volvra-acceptance-criteria/SKILL.md)有初态、触发、禁止后果、边界和失败。[完整性评审](../../../teams/product-design/skills/volvra-requirement-completeness-review/SKILL.md)要求尝试相反实现 | 哪些反例真正区分了正确和错误实现？作者修订后能否重做同一判断？ |
| 成稿与走查 | [产品 Owner](../../../teams/product-design/skills/volvra-product-owner/SKILL.md)要求规格与适用原型同步修订。[PRD 评审](../../../teams/product-design/skills/volvra-prd-review/SKILL.md#L76)要求核对正文、时机、禁止后果和实际原型 | 成功、失败或未执行的关键操作能否追到现场结果？页面能切换时，任务能否从真实入口完成？ |
| 产品效果 | [指标设计](../../../teams/product-design/skills/volvra-prd-writing/references/metrics.md)要求说明指标用途及分母。[产品验收](../../../teams/product-design/skills/volvra-product-acceptance/SKILL.md)区分履约、准出和产品效果 | 产品决策、工程可行性、原型表现与上线效果能否各自给出恰当的证据？ |

这里有两个容易误判的地方。第一，仓库已有不少领域分析方法，增设一个同名技能并不能保证成稿会使用分析结论。第二，非功能需求在[新分流的简版和完整规格](../../design/entry-materials.md)中都要检查。缺少独立章节不能直接证明漏做分析。

## 2. 三组可以复核的发现

### 2.1 同一条款，正文和验收行可以给出相反结论

[需求覆盖示例](../../design/requirement-coverage.md#用本地计数需求核对各步输入)中的 4.1.3 要求指定主机处理 1,000 条记录，连续三次从读入到输出每次不超过 500 毫秒。[生成函数](../../../delivery-flow/scripts/requirement_plan.py#L65)将编号、预期结果和澄清引用写成验收行。完整条件仍在覆盖记录中。

本次直接调用 [`_prd`](../../../delivery-flow/scripts/requirement_coverage.py#L309)，使用同一份示例矩阵和三条验收行，分别构造下列输入。该函数核对验收行与正文条款声明。它在独立 PRD 评审前执行。

| 输入 | 局部检查结果 | 用 450、450、600 毫秒判读 |
| --- | --- | --- |
| A　正文写三次均不超过 500 毫秒 | 通过 | 第三次超限，整组失败 |
| B　正文改为三次平均不超过 500 毫秒，验收行不变 | 通过 | 正文会接受，验收条件拒绝，独立评审应打回 |
| C　只给验收节，把 500 改为 600 | 拒绝 | 预期原文变了 |
| D　只给验收节，把 C-03 改为 C-02 | 拒绝 | 澄清来源变了 |

**实验只验证了这个函数的检查范围。** B 通过局部检查，能否通过完整流程还取决于后续评审。[独立评审第 2 至 4 步](../../../teams/product-design/skills/volvra-prd-review/SKILL.md#L76)已明确要求查正文削弱承诺的情况。建议评审者留下能复查的输入和两个判定结果。下轮复核可以沿用同一组输入，也能检查评审是否误报了 A。

<details>
<summary>复现四种输入</summary>

在仓库根目录执行，仅读取本地示例。使用 Python 3.12，未启动交付流程。

```bash
python3.12 -B - <<'PY'
import json, re, sys
from pathlib import Path
sys.path.insert(0, "delivery-flow/scripts")
import requirement_coverage as coverage
import requirement_plan as plan

guide = Path(coverage.GUIDE).read_text(encoding="utf-8")
matrix = json.loads(re.findall(r"```json\n(.*?)\n```", guide, re.S)[1])
criteria = matrix["criteria"]
lines = plan.acceptance_lines(criteria)
cases = [
    ("A", "- **4.1.3** 指定测试主机处理 1000 条，连续三次从读入到输出均不超过 500 毫秒。", lines),
    ("B", "- **4.1.3** 指定测试主机处理 1000 条，连续三次从读入到输出的平均耗时不超过 500 毫秒。", lines),
    ("C", "", [s.replace("500", "600") for s in lines]),
    ("D", "", [s.replace("C-03", "C-02") for s in lines]),
]
for name, body, rows in cases:
    try:
        coverage._prd(body + "\n## 9. 验收要点\n" + "\n".join(rows), "full", criteria)
    except ValueError as error:
        print(name, error)
    else:
        print(name, "通过")
PY
```

</details>

### 2.2 分别评审 PRD 和 H5 会漏掉哪些问题

[PRD 撰写题 1](../../../teams/product-design/skills/volvra-prd-writing/eval/evals.json#L5)与 [H5 题 2](../../../teams/product-design/skills/volvra-h5-prototype/eval/evals.json#L25)使用相同纪要。H5 另有现状说明，PRD 题没有。两题分别允许从不同的异常集合中选两项，H5 题还允许注明“待 Spec 承接”。单独考查一种技能时，这样设计有用。合起来仍无法证明两份产物对同一场景给出相同结果。

将[故意包含问题的 PRD 样稿](../../../teams/product-design/skills/volvra-prd-review/eval/files/trash-cleanup-prd.md)与[现状说明](../../../teams/product-design/skills/volvra-h5-prototype/eval/files/current-trash-page.md)放在一起，能看见三个仅凭原题材料难以判断的问题。以下是补充材料后的人工对读，不据此扣原题的分。样稿也不能代表当前技能的生成结果。

| 场景 | 证据与判断 | 建议如何处理 |
| --- | --- | --- |
| 原相册已删，恢复一张照片 | 样稿 4.5.2 写“最近项目”，现状写“照片”标签时间线。两者是否同一位置缺乏依据 | 先核实名词与实际入口。若去向不同，标出行为变更。验收时要能再次找到该照片 |
| 显示视频剩余天数 | 样稿 4.4.2 把剩余天数放在所有项目右下角，现有视频时长已使用该位置。[纪要](../../../teams/product-design/skills/volvra-prd-writing/eval/files/trash-cleanup-notes.md)只明确提到每张照片的剩余天数 | 先核实视频是否同样显示。若适用，保留时长可读性，位置交体验处理。这里只能确认两项说明占用同一区域，尚未证明渲染会重叠 |
| 选中的最后一项在确认时到期 | 现状零选中提供“全部删除”，选中后为“删除”。到期改变选择集合的规则在原件中未明确 | 让 H5 模拟一项消失后再确认，检查未选中的另一项。不得凭空把单项授权扩大到全部，具体中止或重新确认方式要核实 |

第三个场景还说明了状态清单的局限。用户主动进入零选中状态，与后台事件使选择集合变空，结果可能相同，原操作的授权范围却不同。操作顺序应和状态一起核对。

### 2.3 样例与交付标准有不同口径

| 位置 | 已确认的差异 | 影响与处理建议 |
| --- | --- | --- |
| [PRD 评审题 3](../../../teams/product-design/skills/volvra-prd-review/eval/evals.json#L46)与[评审结论](../../../teams/product-design/skills/volvra-prd-review/SKILL.md#L119) | 题目要求最终可交付或修改后交付，又接受对混合字符计数和超时作出有依据的阻塞判断。评审技能规定有阻塞即不可交付 | 评审者若有依据地判阻塞，就无法同时满足题中两项要求。若考查建议项，补足“不改变关键结果”的前提。若保留开放判断，按证据核对最终结论是否一致 |
| [H5 题 1](../../../teams/product-design/skills/volvra-h5-prototype/eval/evals.json#L16)与[原型标准 B4、C3](../../../teams/product-design/standards/prototype-standard.md#L46) | 题目的一条期望接受“误判示例或错误率调节”，标准同时要求可调模拟和错误、纠正路径 | 只有滑块无法证明能识别并纠正误判。分开核对模拟配置和真实操作路径，固定一条可复现的误判样例 |
| [H5 自检](../../../teams/product-design/skills/volvra-h5-prototype/SKILL.md#L88)与[原型交付门槛](../../../teams/product-design/standards/prototype-standard.md#L14) | 无无头浏览器时技能允许最低限度的语法检查，阻塞项也可以列进待决。标准要求能在浏览器打开、任务走通、阻塞项全过 | 指令对缺证后交付状态的表述不够清楚。只有语法检查时写明“未验证交互”，阻塞项记录后仍须修复或解决才能交付 |
| [拍摄地点修订样稿](../../../teams/product-design/skills/volvra-prd-review/eval/files/photo-location-prd-clean.md#L72)与[流程入口](../../design/entry-materials.md#写规格前先核对需求) | 样稿的验收要点在第 8 节，现行完整规格按第 9 节的编号、预期和澄清引用读取 | 可继续用于独立内容评审。若用于全流程，需要另备符合当前协议的版本，避免把格式差异算作产品判断错误 |

## 3. 建议修改的顺序

顺序按潜在后果与证据强弱安排，尚未估算收益。以下均为候选改动。优先改现有材料如何使用，不新增强制文件，也不改变脚本当前识别的字段和章节。

### 第一批　先把判断依据对齐

| 建议 | 具体改在哪里 | 怎样看出有效 |
| --- | --- | --- |
| 统一阻塞、待决和未验证的含义 | 修正上表两处题目期望。对齐 [H5 技能第 8 步](../../../teams/product-design/skills/volvra-h5-prototype/SKILL.md#L88)、原型标准与 PRD 评审报告中的检查覆盖 | 同一问题的证据、严重性、最终结论一致。没有浏览器操作记录时不会宣称已走通 |
| 保留决定结果的条件 | 在 [PRD 第 4 节](../../../teams/product-design/skills/volvra-prd-writing/references/spec.md#L130)靠近规则写清对象、时机、例外、禁止后果。第 9 节仍按原格式引用。评审核对关键场景时，在现有验收用例草稿中保留能区分两种解释的一组输入 | 读者能根据正文和明确引用的资料识别“每次”和“平均”。正文改错时能说明谁会判错、为什么 |
| 验证 H5 的完整操作 | 复用 [页面原意](../../design/page-fidelity.md)中的入口、初态、步骤和条款。在原型说明第 6、8 节关联操作、观察结果及未验证部分。用可重置的数据模拟中断、失败和外部事件 | 从入口走完一次主任务和风险分支。面板可准备异常条件，不能替用户完成要验证的动作。结果须能在列表、目标页或反馈中核对 |

### 第二批　补强业务分析和规格表达

| 建议 | 改动位置和适用范围 | 用什么反例复查 |
| --- | --- | --- |
| 对重要术语补上对象关系和不得改变的事实 | [需求澄清](../../../teams/product-design/skills/volvra-requirement-analysis/references/clarification.md#L58)、PRD 第 3 至 5 节。仅在权限、归属、状态、操作范围或多副本有分歧时展开 | 一个文件被两个相册引用。移除一处引用，另一相册和云端副本会怎样？先查事实，不能假定三者同步删除 |
| 修订 B1 的措辞，区分易用性和服务可用性 | [Spec B1、B6](../../../teams/product-design/standards/spec-standard.md#L49)、[非功能分析](../../../teams/product-design/skills/volvra-requirement-analysis/references/nonfunctional.md#L19)和 [PRD 写作第 3 步](../../../teams/product-design/skills/volvra-prd-writing/references/spec.md#L51)。每条可判定，定量承诺再写阈值。沿用现有“可用性”键，分别核实两类条件 | 无 GPS 时不显示地点行，不需编数字。服务一直在线，用户却找不到恢复入口，服务可访问和用户能完成任务应分开判断 |
| 让跨功能质量要求容易找到 | 在完整 PRD 第 4 节下按现有编号集中列跨功能承诺及适用场景，单功能约束就近说明。简版只写受影响内容。测量细节可指向覆盖记录 | 读者能查到适用的网络限制、样本、统计口径和禁止后果。正文不重复整份 34 项检查表 |
| 为产品目标和关键依赖保留依据 | 目标段简述用户原做法、预期变化及最可能落空的前提。卡住承诺的能力交工程做[技术验证](../../../teams/product-engineering/skills/volvra-technical-spike/SKILL.md)，结论回到约束或待决项 | 离线地理编码在目标设备上不可用时，查得到受影响的功能和决定人。不得凭 H5 的成功示例承诺所有设备可用 |

### 暂缓

暂不新增通用访谈技能，不直接替换 PRD 模板，不把 17 类拆成更多协议字段，也不把正式视觉定稿纳入产品原型职责。现有[分流规则](../../design/entry-materials.md#同一份材料怎样处理界面)中，`design` 才准备新原型，`reuse` 核对旧版，无界面需求不补页面。旧单按原派发处理。确有协议变化再单独评估兼容性。

## 4. 这些结论有多可靠

**静态盘点。** 在 `teams/product-design/skills/` 下按一级子目录的 `SKILL.md` 计数，共 20 个技能。其中 13 个目录含 `eval/evals.json`，各文件 `evals` 数组共 29 项。逐项检查 `files`，没有一项把现成 HTML 列为输入。其余 7 个技能是产品 Owner、存量还原、独立挑战、需求澄清、非功能分析、验收标准和完整性评审。该统计只覆盖随技能附带的题目，不能推断其他测试不存在。仓库中未找到可按标准交付路径直接重放的成套 PRD 与产品 H5。

**本地验证。** 在 macOS、Python 3.12 下运行以下四个测试模块，合计 73 项通过。首次单跑需求覆盖模块时，macOS 临时目录的 `/var` 路径经解析变为 `/private/var`，[路径检查](../../../delivery-flow/scripts/document_history.py#L15)使 13 项报错。仅为测试进程指定解析后的临时目录，单模块 14 项及下列四模块合跑均通过。没有修改校验规则。

```bash
(
  export TMPDIR="$(python3.12 -B -c 'from pathlib import Path; from tempfile import gettempdir; print(Path(gettempdir()).resolve())')"
  cd delivery-flow/scripts && python3.12 -B -m unittest test_requirement_coverage test_requirement_plan test_page_fidelity test_entry_spec
)
```

这些测试能核对[示例、评审版本和原型附件变更](../../../delivery-flow/scripts/test_requirement_coverage.py#L103)等流程行为。它们没有测量模型写作质量、用户完成率或实际原型交互。后续最值得验证的假设是，同一份输入交给当前技能后，评审者能否发现正文弱化、操作范围扩大和恢复去向变化，同时放过有证据的正确版本。

[返回研究摘要](README.md) · [理论依据](01-spec-quality.md) · [开源技能对照](02-skill-comparison.md)
