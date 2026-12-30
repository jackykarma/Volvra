# 交付门禁离线回放

[replay.py](replay.py) 从验证阶段开始，在独立临时目录中运行当前仓库的交付脚本。修改门禁后，可以先回放对应问题，再核对同组对照。全程不用模型、设备或外部项目。

## 运行

在 Volvra 源码仓库根目录执行。第一条回放全部场景，第二条只检查产品阻塞，第三条测试回放程序本身。

```powershell
python -B -X utf8 eval/replay.py
python -B -X utf8 eval/replay.py --case product-blocker --out eval/workspace/replays/blocker-r1
python -B -X utf8 -m unittest discover -s eval -p test_replay.py
```

默认结果目录为 `eval/workspace/replays/<随机编号>/`。指定 `--out` 时要用新目录。程序拒绝覆盖旧报告，终端输出一行 JSON，列出报告路径、各状态的条数和退出码。用浏览器打开 `report.html`，可按组查看结果，展开表格下方的回执和证据记录。

| `--case` | 要复现的故障 | 正确对照 |
| --- | --- | --- |
| `product-blocker` | 同一构建上，暂停前验证已被拒。仅备注“设备已重启”，或两项中仅解除 P-1，验证仍应受未结问题阻塞。 | QA 将 P-1 登记为 BUG-01 后，流程应保留缺陷来源并转入修复。 |
| `release-conflict` | 产品写明不准出或放行条件尚未满足，回执却填通过且没有阻塞项。应拦住无条件放行建议。 | 产品明确可准出，且质量评审通过时，准出建议可以为通过。 |
| `evidence-links` | 验证报告引用设计参考图，准出报告引用工程日志，两份文件都存在。两次引用应通过。 | 同版 QA 截图应通过。删除原件或引用另一构建已归档的截图时，门禁应拒绝。 |

## 判读结果

[场景清单](replays/cases.json) 的 `expected` 是期望行为，`baseline` 是 14.1.0 在这些场景下的观察值。`report.json` 保存每条回放的实际结果 `actual` 和执行过程 `trace`。程序从这份 JSON 生成只读 HTML。组内只要一条对照退化，就不能把整组标为已修复。

| 退出码 | 如何处理 |
| --- | --- |
| 0 | 全部符合期望。原有故障在本次输入下已消失（`fixed`），正确对照仍正常（`passed`）。 |
| 1 | 至少一条已知故障仍能复现（`reproduced`）。检查该条首次偏离预期的步骤。 |
| 2 | 结果偏离期望和历史行为（`regression`），或执行异常（`error`）。先核对报错、协议变化和对照。参数或输出路径无效也返回 2，此时可能没有报告。 |

例如，在 14.1.0 上回放这 11 条，6 条复现了已知偏差，5 条对照符合预期，退出码为 1。回放程序的单元测试可以同时通过。修改产品逻辑后再跑相同命令，比较两次报告中相同编号的结果。

## 核对快照

[起始状态](replays/verification.json) 固定需求、构建、修订、交付版本 6 和回执版本 2。[流程测试夹具](../delivery-flow/scripts/test_flow.py) 提供模拟 Git、合成照片清理用例、报告模板和回执写入。程序导入本地证据，再调用 [Flow](../delivery-flow/scripts/flow.py) 的实际暂停、恢复和阶段完成逻辑。验证和准出会由 [qa_evidence.py](../delivery-flow/scripts/qa_evidence.py) 重新核验原件和报告。

- `report.json` 的 `source` 记录当前版本、Git 提交和脚本、配置摘要。缺少 Git 时提交号为空。核对本地未提交的改动要看文件摘要。
- `snapshots.zip` 的 `inputs/` 保留本轮输入。每条结果的 `snapshot` 指向压缩包内的场景目录，`before/` 保存导入证据后的现场，`after/` 保存回放结束时的现场。压缩包摘要见报告的 `archive.sha256`。
- 例如，检查 `release-conflict/no-go/after/` 下的 `acceptance.md`、`flow/receipts/`、`quality/volvra-release-gate.md` 和 `flow/state.json`，可核对原文、回执、准出建议和实际流转。若门禁提前拦截，后续报告可能尚未生成。

产品问题取自 14.1.0 审查记录，另补部分裁定和有条件准出等场景。证据问题沿用 13.0.0 订单试跑的报告名和链接，附件由临时项目重建。原始试跑目录不随仓库分发，回放不依赖它。这里检查特定输入下的门禁行为，未覆盖入口分流、真实构建、设备或模型交付，结果不计入 A/B 胜负或发布评分。
