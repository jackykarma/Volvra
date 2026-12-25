# 请求：重写回收站列表 ViewModel

- 来源：开发 王强，2026/12/22
- 代码现状：见 `trash-codebase.md`

王强的消息：

> `TrashListViewModel` 写得太乱了，我想趁修 BUG-4730 的时候一起重写：改成 MVI 架构，加一个 `TrashIntent` / `TrashState` / `TrashReducer`，再抽一个 `BaseListViewModel` 基类，以后其他列表页也能复用。反正 BUG-4730 也要改到这附近。BUG-4730 是 P0，明天要出修复版本。

补充信息：

- 项目其他页面都使用当前这种 `StateFlow` + `ViewModel` 写法，没有页面使用 MVI。
- `TrashListViewModel` 在过去三个月只有一次修改（e10aa57）。
- 目前没有其他列表页计划复用这套逻辑。
