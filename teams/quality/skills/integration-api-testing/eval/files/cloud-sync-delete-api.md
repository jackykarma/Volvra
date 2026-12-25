# 云相册删除相关接口与客户端实现（联调材料）

## 一、接口文档（云服务团队，v2.3）

### DELETE /v2/media/{mediaId}

将云端媒体移入云端回收站。云端回收站 7 天后自动清空。

- 请求头：`Authorization`
- 响应：
  - `200`：`{ "mediaId": "...", "trashedAt": 1766800000 }`，`trashedAt` 单位为秒
  - `404`：媒体不存在
  - `409`：媒体已在云端回收站
  - `5xx`：服务端错误，客户端可重试

### POST /v2/media/batch-delete

批量移入云端回收站，单次最多 100 条。

- 请求体：`{ "mediaIds": ["...", "..."] }`
- 响应 `200`：`{ "succeeded": ["..."], "failed": [{ "mediaId": "...", "code": 409 }] }`
- 文档未说明是否支持幂等键。

### POST /v2/media/{mediaId}/restore

从云端回收站恢复。7 天后已清空的无法恢复，返回 `410`。

## 二、客户端实现摘录（相册 build 2058）

```kotlin
// sync/SyncEngine.kt
@Subscribe
fun onMediaDeleted(e: MediaDeleted) {
    if (!account.isCloudSyncOn) return
    queue.enqueue(CloudOp.Delete(e.mediaId))      // e.reason（USER / PURGE）未使用
}

// sync/CloudOpQueue.kt
suspend fun flush() {
    val batch = pending.take(100)
    val resp = retry(times = 3, onStatus = { it >= 500 || it == -1 /* 超时 */ }) {
        api.batchDelete(batch.map { it.mediaId })
    }
    resp.failed.forEach { if (it.code != 409) pending.markFailed(it.mediaId) }
    pending.removeAll(batch)                        // 整批移出队列
}

// sync/CloudMediaMapper.kt
fun toLocal(r: DeleteResponse) = LocalTrashInfo(
    mediaId = r.mediaId,
    trashedAtMillis = r.trashedAt                   // 直接赋值
)
```

## 三、PRD 相关约定

- 回收站自动清理 PRD v1.0 第 3.2 节：本地照片适用本 PRD，本版不处理云端副本（待决事项 D1）。
- 现有产品行为：用户在相册中手动删除照片时，云端副本同步移入云端回收站。
