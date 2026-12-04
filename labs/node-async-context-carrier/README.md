# Node.js AsyncLocalStorage 保持承运商请求日志的上下文

## 这个组件在项目中解决什么问题

同一个 Node.js 服务并行处理两个承运商回调时，一条请求可能在等 I/O，另一条已经返回错误。如果日志只从模块级变量读取请求号，先来的请求恢复后可能写成后来的请求号。用 `AsyncLocalStorage` 在 HTTP 入口建立请求作用域，让日志在 `await`、定时器和异常路径中仍能读到本次标识。

预期是东仓成功日志仍标东仓，西仓返回 503 的日志仍标西仓，请求外没有当前标识。

## 怎么使用

1. 准备 Node.js 24，不需要 npm 依赖。启动时创建一个 `AsyncLocalStorage`，在回调入口为每个请求生成内部 ID，再用 `storage.run({ id }, handler)` 进入作用域。本例的 ID 来自测试路由，生产环境不要把未经校验的用户内容直接当内部 ID。
2. 在 [上下文模块](carrier-context.mjs) 通过 `getStore()` 读请求号，并在结构化日志中统一写这个字段。入口外的日志应能处理没有 ID 的情况。不使用共享变量保存「当前请求」。
3. [测试](carrier-context.test.mjs) 走真实回环 HTTP，先让东仓进入等待，等西仓返回失败再放行东仓。检查 HTTP 状态之外，再核对日志里的请求号。跨进程、消息队列和 Worker 线程需要显式传递业务标识；本示例不跨这些边界。

```sh
node --test labs/node-async-context-carrier/carrier-context.test.mjs
```

## 怎么核对结果

Debian 13 x86_64 云电脑、Node.js 24.22.3。测试绑定临时回环端口，结束后关闭 HTTP 服务器和连接，无真实承运商请求。

| 方式 | 东仓响应/末条日志 | 西仓响应/末条日志 |
| --- | --- | --- |
| AsyncLocalStorage | 200 / internal-east | 503 / internal-west |
| 模块共享变量对照 | 200 / **internal-west，标错** | 503 / internal-west |

请求外的 `getStore()` 返回 `undefined`。只验证示例里的 Promise、异步等待和 HTTP 处理，不宣称所有第三方回调都自动保留上下文。遇到第三方边界丢失时，优先定位丢失点，再按官方文档评估 `AsyncResource`。

- [Node.js 24.22.3 异步上下文文档与 HTTP 示例](https://nodejs.org/download/release/v24.22.3/docs/api/async_context.html) · [Node.js 官方实现入口](https://github.com/nodejs/node/blob/v24.22.3/lib/async_hooks.js)
