# 技术方案：回收站中显示原相册名（轻量，已确认）

- 定级：轻量；状态：已确认（2026/12/22）
- 对应 Spec：PRD v1.2 新增 4.1.6“回收站中每张照片下方显示它原来所在的相册名称”
- 代码现状：见 `trash-codebase.md`

## 范围

在 `TrashUi` 中增加 `albumName` 字段，由 `TrashListViewModel` 通过 `AlbumStore.getName(item.originalAlbumId)` 获取，列表项显示在剩余天数下方。

## 影响

只涉及 `TrashListViewModel`、`TrashUi` 和列表项布局。

## 验证

`TrashListViewModel` 单元测试：给定相册 ID，`albumName` 为对应相册名。

## 补充信息（来自代码）

- `AlbumStore.getName(id: Long): String?`，相册不存在时返回 `null`。
- `TrashItem.originalAlbumId` 可以为空。
- 云端删除事件写入的 `albumId` 是删除操作所在设备上的相册 ID，在本机可能不存在或对应另一个相册。
