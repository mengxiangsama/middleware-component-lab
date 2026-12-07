# Node.js：异步报表校验为什么会拖慢库存文件读取？

**解决什么问题？** 想用异步函数避免卡住 Node.js 主线程，但 CPU 密集的 `crypto.pbkdf2` 和常见异步文件系统 API 仍可能共用 libuv 线程池。事件循环可以在工作，短小的库存文件读取却在队列里等前面的重任务。

**怎么使用？** 测试时先观察线程池操作与事件循环的完成顺序。对确实占用 CPU 的受控工作，要隔离时可把同步实现放到独立的 `Worker` 线程（不要放主线程），并用固定大小的工作池、有界队列和超时。若在 Worker 里继续跑使用同一个 libuv 池的异步函数，仅搬调用位置并不能提供这份隔离。调整 `UV_THREADPOOL_SIZE` 要在 Node 启动时设置，且不是无条件增大。

## 场景与接入

给仓库报表生成端安排一个计算工作，同时前台页面读现有的库存快照。本例用合成的定长派生计算代表耗时 CPU 工作，无真实凭据。库存读取始终用 `readFile`，只改变 CPU 解法：

1. 受控设置线程池只有一个槽，先提交异步计算，再发文件读取；用 `setImmediate` 单独确认事件循环可处理事件。
2. 在专用 JS Worker 里运行相同的同步计算。工作人员发出开始信号后，主线程读取同一个库存快照；核对文件内容和计算输出都一致。
3. 上线前测实际负载和 CPU 资源，避免过多 Worker 跟事件循环争抢 CPU。本例为明白起见只创建一个短命 Worker，生产不建议每次请求都新建线程。

## 实际运行

需 Node.js 24 和 shell，不安装 npm 依赖。读取本次临时文件，不访问真实库存。运行：

```sh
UV_THREADPOOL_SIZE=1 node labs/node-inventory-libuv-contention/verify.mjs
```

| 对照 | 观察到的完成顺序 |
| --- | --- |
| 异步 CPU 任务和文件读取共用线程池 | 事件循环 → CPU → 文件 |
| 同一计算放入独立 Worker | 文件 → 完全相同的 CPU 输出 |

只测试受控的一槽线程池和此机器，未测试生产默认值、QPS、线程池容量、CPU 核竞争、替换报表程序或服务 SLA。参见 [Node.js UV_THREADPOOL_SIZE](https://nodejs.org/api/cli.html#uv_threadpool_sizesize)、[worker_threads](https://nodejs.org/api/worker_threads.html) 和 [Node.js 密码学 API](https://nodejs.org/api/crypto.html#cryptopbkdf2password-salt-iterations-keylen-digest-callback)。
