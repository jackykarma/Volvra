# 相册应用接入 Volvra

- 项目：Android 相册应用，Kotlin，单仓多模块（app、feature-album、feature-trash、core-data、core-ui）。
- 基线：主干最新提交 `4f2a9c1`。
- 负责人：张工（工程）、李经理（产品）。
- 首批覆盖：回收站（feature-trash）及其依赖的 core-data。

## 现有资料

- 产品：Confluence 上有一份 2024 年的《相册功能说明》，部分章节已经和线上不一致，没有版本号。
- 业务：没有成文的业务规则，回收站保留 30 天的规则只在代码常量 `TRASH_RETENTION_DAYS` 里。
- UX：没有成文规范。
- UI：设计团队维护一个 Figma 设计系统库，有版本号（当前 v3.2），可以通过 Figma MCP 读取。

## 已知情况

- 工程师说“回收站删除时间只在 TrashRepository 里写”，但定时清理任务 `TrashCleanupWorker` 也会改这个字段。
- CI 跑单元测试需要内网 Maven 镜像，本机没有配置。
- 团队愿意试用 code-review-graph，已经用 pip 安装。
