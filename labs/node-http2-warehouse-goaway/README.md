# Node.js HTTP/2：滚动下线时保留正在读取的库存响应

## 这个组件在项目中解决什么问题

仓库查询服务要滚动发布，同一个 HTTP/2 连接上可能还有没传完的报表。如果直接断开连接，客户端会丢掉在途响应；如果还把新请求发给旧连接，服务又退不干净。HTTP/2 的 GOAWAY 告知会话不再接新流，同时保留已接收旧流的完成机会。

## 怎么使用

1. 应用先停止接收新业务流量。给已有 HTTP/2 会话发送 `goaway(NGHTTP2_NO_ERROR, lastStreamID)`，包含可能已处理的最后一个对端流 ID。不要把这一步当作关闭监听器或终止所有连接。
2. 客户端监听 `goaway`，立即停止把新查询选到旧会话，选择新实例上的会话；旧响应继续读取。不要靠捕获同步的 `request()` 异常判断是否已进入排空，也不要因为收到 GOAWAY 就把未知结果的写请求当成没执行。生产端应另有停机上限，超时才取消剩余连接。
3. 监控要分别核对旧流是否正常结束、新请求到哪里，以及有没有尚未确认结果的写入。此例用已分配的两个地址演示切换，不配置负载均衡器。

从仓库根目录执行，需要 Node.js，无第三方依赖：

```sh
node --test labs/node-http2-warehouse-goaway/verify.mjs
```

| 阶段 | 实测 |
| --- | --- |
| 旧流尚未完成 | 收到 `old:`，服务端只接收此一条 |
| 旧会话收到 GOAWAY | 对端报告已接到流 1，仍能继续读旧流 |
| 用新会话发起下一查询 | 旧流结束前已读到 `new:ready` |
| 放行旧响应 | 内容完整为 `old:finished`，旧服务没有新增请求 |

Debian 13 x86_64、Node.js 24.22.3；实际回环使用 HTTP/2 明文。未验证 TLS、各类代理的转发、连接超时后的写入重试或 Kubernetes 摘流。已有 [NGINX WebSocket 重载](../nginx-netty-websocket/README.md)则用于另一种长连接协议。

参考：[RFC 9113 §6.8 GOAWAY](https://www.rfc-editor.org/rfc/rfc9113.html#section-6.8) · [Node.js HTTP/2 API](https://nodejs.org/api/http2.html#http2sessiongoawaycode-laststreamid-opaquedata) · [Node.js 24 上游 HTTP/2 文档](https://github.com/nodejs/node/blob/v24.x/doc/api/http2.md)
