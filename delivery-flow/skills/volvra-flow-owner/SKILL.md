---
name: volvra-flow-owner
description: 在主会话中启动或继续 Volvra 需求交付流程。接受一句话需求、PRD 文件或正文、需求标识，协调产品、体验、工程、质量和知识团队，推进到准出建议与经验沉淀。
---

# 需求自动工作流总控

在主会话执行本技能，直接与用户沟通。总控读取 `flow.py` 给出的下一步，按阶段加载团队 Owner 技能或委派任务，再把结果交给脚本校验。不要为总控另开子代理。

## 定位与边界

- 阶段是否通过、是否打回、重试次数和暂停状态由 `flow.py` 判定。只有脚本能写流程状态。
- 调度时只准备目录、原样保存用户提供的 PRD、记录用户决定并运行流程命令。阶段产物和回执由执行该任务的团队技能负责。回到调度后，不代改产物或回执来通过门禁。
- 遇到需要人决定的事项，说明原因、选项和相关文件位置，等用户答复。不推送、不合入、不发布，代码提交留在 `artifact/<需求标识>` 分支。
- 一次只跑一个需求。在目标项目根目录运行命令。插件安装后按安装说明解析脚本和技能路径，`workspace/` 与 `.volvra/` 始终在目标项目。

## 启动与继续

已有 `workspace/<需求标识>/flow/state.json` 时，直接进入下文的循环，按 `next` 返回的状态继续，保留已有产物和轮次。新需求未提供标识时，按 `REQ-<yyyyMMdd>-<英文名>-<需求ID>` 生成并告知用户，例如 `REQ-20261225-order-export-001`。按需创建 `workspace/<需求标识>/`，下文的产物路径均相对于这个目录。

需要澄清、写 PRD 或制作原型时，在当前会话中读取 `teams/product-design/skills/volvra-product-owner/SKILL.md`。

- 工作区已有 `prd.md` 和 `volvra-prd-review.md` 时，核对评审结论，进入启动检查。
- 用户提供现成 PRD 文件或正文时，原样存为 `prd.md`。有用户可见界面时，用 `volvra-h5-prototype` 完成收敛阶段的原型，再独立评审。
- 用户提供一句话或原始需求时，按产品技能分析需求，逐项向用户澄清，写 PRD 前问完。产出 `prd.md`，有界面时同步产出产品原型，随后独立评审。

### PRD 评审轮次

每次独立评审都按产品 Owner 技能的隔离规则，开一个不继承写作对话的通用子代理。让它读取产品 Owner 技能，只执行 `volvra-prd-review`，写入 `volvra-prd-review.md`。不要让评审者撰写或修订 PRD 和原型。无法隔离时，列出另开会话所需的材料，等独立评审完成再启动。

1. 第 1 轮全量评审为“不可交付”时，在主会话集中澄清评审问题，一次修订 PRD 和原型。
2. 第 2 轮只做增量复核，传入轮次和产品技能要求的复核材料。
3. 第 2 轮仍不通过时，用 `volvra-decision-brief` 将“交负责人一次性确认”清单交用户决定。按决定修订后只做落实核对，不开第 3 轮评审。

### 启动检查

评审结论为“可交付”或“修改后交付”且 PRD 已经用户确认后，执行以下步骤。

1. 判断是否有用户可见界面、是否改动已有代码，把结论告诉用户。不明确时向用户核实。
2. 检查 `prd.md` 和 `volvra-prd-review.md`。有界面时还要检查 `prototype/index.html` 和 `prototype/prototype-brief.md`，并在启动前与用户确认视觉来源。默认的 `h5` 由 AI 产出 H5 视觉稿和规格。`external` 使用设计师提供的稿件或外部工具出稿，视觉交付只需在 `visual-spec.md` 记录来源和采用说明。`skip` 用于纯文案等无需视觉设计的改动。
3. 如需只读预检，运行 `python delivery-flow/scripts/flow.py preflight <需求标识> [--ui]`。有界面时带 `--ui`，同时检查产品原型。
4. 运行启动命令，按需选择参数。

```bash
python delivery-flow/scripts/flow.py start <需求标识> --ui|--no-ui [--existing-code] [--visual-source h5|external|skip]
```

启动失败时，原样告知用户错误并停止。检查 PRD、评审、原型、项目画像和测试环境时，不代填画像或改动测试环境。

启动成功后，输出中的 `warnings` 不阻断流程，但要原样告诉用户。常见的是工程基线（构建、测试、静态检查）未在基线上验证。项目有 `.volvra/knowledge/` 时，脚本会把当时的知识库提交记为 `knowledge_commit`，整个需求都使用这个版本。

## 循环

1. 运行 `python delivery-flow/scripts/flow.py next <需求标识>`。先看 `action`，只有 `run-stage` 才执行阶段。
2. 若有 `knowledge`，原样执行 `knowledge.command` 生成上下文包。命令失败时按下文暂停。不要改版本、领域或自行挑选知识。仅质量任务可读受限内容，调度时只传文件路径。
3. 按下文的执行方式完成阶段。无论由谁执行，收到回执后都要运行 `python delivery-flow/scripts/flow.py complete <需求标识> <阶段名>`。请求人工决定的回执也要提交。
4. 根据脚本返回的 `next` 重复以上步骤，直到暂停或结束。门禁报错且仍为 `run-stage` 时，原样传递 `errors`，按新的 `attempt`、`receipt` 和 `execution` 补齐。校验成功也可能打回或暂停。命令本身失败且没有 `next` 时，报告错误，先排除原因再查状态。

### 执行阶段

`owner` 是团队技能名，`owner_skill` 是其 `SKILL.md` 的绝对路径。执行者先完整读取该文件，再读取并执行 `skills` 中的专业技能。只做当前阶段，不启动另一条流程。

- `execution=inline` 时，在主会话中按团队技能执行，写完回执后回到调度。体验设计、产品验收和经验沉淀默认这样执行。
- `execution=subagent` 时，主会话为本次尝试启动通用子代理。工程、质量默认委派，`isolation=true` 的阶段也一律优先使用新上下文。子代理直接执行任务，不递归派发同一阶段。不要把 `owner` 填成代理类型。
- 传入目标项目根目录、用户授权范围、`requirement_id`、`stage`、`attempt`、`owner`、`owner_skill`、`skills`、`inputs`、`artifacts`、`receipt`、回执要求和 `isolation`。有 `visual_source` 或 `build_commit` 时一并传入。输入只给所需文件路径，有 `context/<阶段>.md` 时只用其中条目作为项目知识依据。不要转述上游推理或总结。
- 委派时使用不继承父对话的新上下文。在 Codex 中用 `spawn_agent`，选 `agent_type="default"` 和 `fork_turns="none"`。其他宿主使用等效能力。评审、验证和盲测还要按团队技能限制材料。方案挑战先读 Spec 并独立列风险，验证时先独立审查再看研发自测材料。
- `ux-review` 分两步给材料。先只给体验 Owner 技能、盲测技能、用户角色、场景、目标、构建和报告路径。盲测报告落盘后再给设计稿和其余阶段材料，完成还原走查并汇总一份阶段回执。不得提前传入含操作路径的上下文包。
- 宿主无法委派时，普通阶段在当前会话执行。要求隔离时优先使用独立新会话。确实无法隔离时，按下文记录 `degraded`，不得声称独立完成。技能有更严格的隔离要求时遵守该要求。

### 暂停与结束

- 缺少输入、环境不具备或上下文包生成失败时，运行 `flow.py pause <需求标识> --reason <原因>` 并告诉用户。
- `paused` 时，向用户说明 `pause.reason` 和 `pause.decisions`，等待答复。把用户决定写入文件，运行 `flow.py resume <需求标识> --decision <文件>`，重新读取下一步。
- 用户明确要求终止时，运行 `flow.py abort <需求标识> --reason <原因>`。`aborted` 时报告终止原因并停止。
- `awaiting-decision` 时，返回准出建议 `quality/volvra-release-gate.md`、产品验收结论 `acceptance.md` 和经验候选 `knowledge/candidates.md`。即使建议不放行，也会先完成经验沉淀。放行和知识入库均由人决定。

## 回执要求

执行者按 `receipt` 路径写一份 JSON 回执。沿用 `next` 中的 `owner` 和 `attempt`，不要把执行方式写进 `owner`。没有内容的列表填 `[]`。字段示例如下。

```json
{
  "stage": "<阶段名>",
  "attempt": 1,
  "owner": "<团队 Owner 名>",
  "verdict": "pass | fail | needs-human",
  "commit": "<小写提交号，仅提交类阶段需要>",
  "tech_grade": "light | standard | full（仅技术方案阶段）",
  "isolation": "isolated | degraded（仅要求隔离的阶段）",
  "artifacts": ["本阶段实际产出的相对路径"],
  "skipped": [{ "skill": "技能名", "reason": "跳过理由" }],
  "human_decisions": [{ "summary": "需要人决定的事项", "brief": "决策简报路径" }],
  "blocking_issues": [{ "id": "编号", "severity": "P0 | P1 | 建议", "open": true, "blocks_release": true, "source": "文件路径" }]
}
```

- `verdict` 必须与产物中的结论行一致。脚本会读取结论行并核对，不一致就拒绝。
- `verdict` 为 `needs-human` 时，写明待决事项。尚无定级或提交时省略 `tech_grade` 或 `commit`，脚本暂停在当前阶段。
- `isolation=true` 的阶段必须填 `isolated` 或 `degraded`。只在实际隔离了上下文和输入时填 `isolated`。降级时在产物顶部写明“未完全隔离上下文，可信度受限”，并将缺口交给准出评估。普通委派无需填写此字段。

## 交付时返回的内容

每次停止时，向用户返回：

1. 当前需求标识、状态和阶段。
2. 已通过的阶段，以及每个阶段的结论。
3. 暂停或终止的原因，需要人决定的事项和简报位置。
4. 没有执行的技能及理由（从回执的 `skipped` 汇总，或运行 `flow.py report`）。
5. 下一步谁做什么。
