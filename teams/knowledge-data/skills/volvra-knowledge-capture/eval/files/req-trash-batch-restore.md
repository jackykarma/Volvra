# 需求 REQ-0042 回收站批量恢复：产物摘要

- knowledge_commit：`9b31e07`
- 上下文包投递了 `KB-code-0003`：“回收站条目的删除时间只在 TrashRepository.moveToTrash 中写入。”

## 存量代码调查（investigation.md）

发现删除时间有两个写入点：`TrashRepository.moveToTrash` 和 `TrashCleanupWorker.doWork`（清理前会重写为当前时间做标记）。

## 缺陷单 BUG-17（bugs/BUG-17.md）

批量恢复 200 张时，若恰好遇上定时清理，部分照片恢复后又被永久删除。根因：清理任务先读列表再逐个删除，期间恢复的照片仍在它的待删列表里。修复：删除前按 ID 再查一次状态（提交 `c81d2aa`）。复验：在测试环境人为把清理间隔调到 5 秒，连续 50 次批量恢复未复现。

## 复验记录（bugs/BUG-17-retest.md）

同 BUG-17，复验通过。

## 准出报告（release-gate.md）

带条件放行：BUG-17 只在测试环境验证，真机上未复现原场景。提到 BUG-17 的修复。

## 验证（verification.md）

受保护用例 TC-RESTORE-09：在清理任务运行期间批量恢复，预期恢复的照片全部保留。
