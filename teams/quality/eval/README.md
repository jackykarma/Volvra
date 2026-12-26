# 质量专业技能盲测

这套题检查判断能力。每项技能有正例、反例、边界和迷惑性错误各一题。答题时只依据题面，判断给定结论或处置能否成立。若不成立，选择最直接的原因并写出关键事实。实际环境中的执行能力需另用注入实验和独立抽检验证。

## 执行

在仓库根目录导出空白答卷。命令不会覆盖已有文件。

```powershell
python teams/quality/eval/evaluate.py export questions.json
```

1. 固定同一题集、模型、工具权限和时间预算，记录被测提交号。比较不同版本时只更换技能版本。导出文件保留题号与版本摘要，隐藏题型、参考答案和依据。
2. 让未接触题库的执行者在隔离上下文中加载对应的 `volvra-<skill>`。只给对应技能材料、选项和题面。不要给出题库目录、评分器、上轮答案或不同执行者的解释。每轮重新开会话。
3. 在原答卷各题的 `answer` 填 `choices` 的一个键，`reason` 填判断依据。不改其他字段。分别保存为 `before-1.json`、`after-1.json` 等独立答卷。比较稳定性至少做两轮。

```powershell
python teams/quality/eval/evaluate.py score after-1.json
python teams/quality/eval/evaluate.py score after-1.json after-2.json --before before-1.json before-2.json
```

## 解释结果

`overall` 为全部答卷合计，`by_skill` 和 `by_type` 分专业和题型给出同一口径。对比时 `delta` 为更改后减去更改前。不同版本题集、漏答、重复题号、题面变化或两组轮数不一致都会拒绝评分。

| 字段 | 含义 |
| --- | --- |
| `recall`、`missed` | 风险题中指出问题的比例，以及误判为通过的次数 |
| `false_alarm_rate`、`false_alarms` | 合格题中被误报的比例和次数 |
| `wrong_reason` | 发现有问题，但选错主因的次数，计入召回，不计入答对 |
| `accuracy` | 所选类别与参考答案完全相同的比例 |
| `stability`、`unstable` | 各轮答案一致的题目占比和出现分歧的题数，一轮时为 `null` |

按 `errors` 复核具体错题和依据。脚本只校验解释非空，解释是否可靠由独立评审者复核。每类仅少量题，单题变化应回到原始答卷分析。线上漏检或误报可脱敏后补入题库。更新题集后用同一新版题集重跑两组，保留原结果。
