# Node.js Worker Threads 移交发货清单字节

## 这个组件在项目中解决什么问题

导出服务下载发货清单后，需要做解析、重复运单检查和 SHA-256 核对。主线程若还负责处理其他请求，可以把解析交给 Worker。若主线程不再需要这段字节，可以移交独占的 `ArrayBuffer`；若还要用原字节重试或留存，则选择复制或保留可重新读取的源。

预期是 Worker 返回相同的运单明细、运费和文件指纹；移交后主线程的原视图和别名都不可继续读取，复制时它们仍能读取。重复运单不能变成一个貌似正确的运费汇总。

## 怎么使用

1. 准备 Node.js 24，无 npm 依赖。用 `new Worker(new URL('./report-worker.mjs', import.meta.url))` 启动 [解析 Worker](report-worker.mjs)。真实服务应复用有限数量的 Worker，并对队列和文件限制大小。
2. 收到文件字节后明确所有权。本例用 `Uint8Array.from(downloaded)` 从来源不明的 `Buffer` 制作独占副本，再用 `worker.postMessage({ bytes }, [bytes.buffer])` 移交。这个副本本身有一次复制成本；若上游已经写进独占缓冲区，可跳过此步。不要直接转移可能共用内存池的 Buffer。省略 transfer list 则进行结构化克隆。
3. 主线程等 Worker 返回明细、整数分、指纹或错误，核对结果后才使用汇总。移交后如需重试，应重新读取文件或用预先保留的副本。示例用固定 ASCII CSV 结构，不替代通用 CSV 库。

```sh
node --test labs/node-worker-shipment-bytes/report.test.mjs
```

## 实测结果

Debian 13 x86_64 云电脑、Node.js 24.22.3。 [测试](report.test.mjs) 启动真实 Worker 并在每项结束后终止它。

| 场景 | 核对结果 |
| --- | --- |
| 移交 42 字节的独占缓冲区 | 发送线程的缓冲区视图及同底层别名长度都变为 0；Worker 读到两单、200 分及正确的 SHA-256 |
| 不传 transfer list | 主线程仍可读写原缓冲区；随后清零也不改变 Worker 已收到的快照 |
| 两行用了同一个运单号 | Worker 返回重复运单错误，不返回可误用的金额 |

只验证跨线程字节所有权和业务结果，不据此推断生产吞吐、内存收益或服务压测结果。

- [Node.js 24.22.3 官方 Worker Threads 文档](https://nodejs.org/download/release/v24.22.3/docs/api/worker_threads.html#portpostmessagevalue-transferlist) · [Node.js 官方源码](https://github.com/nodejs/node/blob/v24.22.3/lib/worker_threads.js)
