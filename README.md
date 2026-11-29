# Volvra

个人 **Cursor / Agent Skills** 收集与存放仓库：把常用技能集中版本化管理，在任意工作区打开本仓或复制路径即可复用同一套能力说明。

## 目录结构

| 路径 | 用途 |
|------|------|
| [`.agents/skills/`](.agents/skills/) | 从外部仓库安装、拷贝进来的技能（体量较大、含脚本与资源） |
| [`.cursor/skills/`](.cursor/skills/) | 本仓自维护技能（如与 archify 配套的绘图选型 `diagramming`） |
| [`skills-lock.json`](skills-lock.json) | 已锁定技能的来源仓库、commit、路径与哈希，便于对照升级 |

每个技能目录内以 **`SKILL.md`** 为准（含 YAML frontmatter 的 `name` / `description`），Agent 在会话中按描述自动选用。

## 当前技能清单

### 外部来源（见 `skills-lock.json`）

| 技能 | 来源 | 简要说明 |
|------|------|----------|
| `archify` | [tt-a1i/archify](https://github.com/tt-a1i/archify) | 高保真架构/流程/时序等图（HTML → PNG） |
| `domain-modeling` | [mattpocock/skills](https://github.com/mattpocock/skills) | 领域模型、术语表与 ADR |
| `frontend-design` | [anthropics/skills](https://github.com/anthropics/skills) | 前端/UI 视觉与排版取向 |
| `grilling` / `grill-me` / `grill-with-docs` | [mattpocock/skills](https://github.com/mattpocock/skills) | 方案拷问与文档辅助审视 |

### 本仓维护

| 技能 | 路径 |
|------|------|
| `diagramming` | [`.cursor/skills/diagramming/`](.cursor/skills/diagramming/) — Archify / draw.io / Mermaid 选型与产出约定 |
| `android-automated-testing` | [`.cursor/skills/android-automated-testing/`](.cursor/skills/android-automated-testing/) — Android 自动化测试基础能力（profile 分层跑测、中性 TestRunResult；供 verify 点名调用） |

## 使用方式

1. **在本仓内对话**：直接在此仓库打开 Cursor，技能路径会随工作区被索引。
2. **在其他项目里引用**：将 `.agents/skills`、`.cursor/skills` 链到本仓，或把整个 Volvra 加为工作区文件夹；确保目标项目的 Agent 技能配置包含上述路径（与 Cursor 当前「Skills」设置一致即可）。
3. **选型习惯**：任务触发词写在各 `SKILL.md` 的 `description` 里；新增技能时保持描述短、可匹配、写清「何时必须用」。

## 新增与更新技能

- **自写技能**：在 `.cursor/skills/<name>/SKILL.md` 新建，遵循 [Cursor 技能格式](https://cursor.com/docs)（frontmatter + 正文流程）。
- **从 GitHub 拷贝**：安装到 `.agents/skills/<name>/`，在 `skills-lock.json` 中记录 `source`、`commit`、`skillPath`、`computedHash`，便于日后 diff 与升级。
- **大技能包**（如 `archify`）：保留上游目录结构，本仓自定义能力（例如 `diagramming`）在文档中指向 `.agents/skills/archify/`，避免重复拷贝。

## 命名

**Volvra** 在此仓库中的含义：个人技能军火库（vol + 收纳），与具体业务项目解耦，只服务「能力沉淀与复用」。

## License

各子目录技能遵循其上游许可证；本仓自有文件（如 `diagramming`、`skills-lock.json`、本 README）待定（TBD）。