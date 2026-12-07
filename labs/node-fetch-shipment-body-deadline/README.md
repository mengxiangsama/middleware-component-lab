# Node.js fetch：收到 200 后，还要把读取正文算进总超时

**解决什么问题？** 仓库查询承运商发货回执，HTTP 很快返回 200，随后正文一直没发完。如果任务在 `await fetch()` 返回时就清除定时器，后续 `response.json()` 可能超出请求预算；更不能仅凭响应头就覆盖旧回执。

**怎么使用？** 在发请求前开启整份响应的截止计时，并把同一个 `AbortSignal` 传给 fetch，直到状态确认、正文读取和字段核对完成才关闭计时。只有拿到有效回执才替换旧状态；非 2xx、超时或不符合业务字段时仍保留旧状态。

```js
const controller = new AbortController();
const timer = setTimeout(() => controller.abort(), remainingMs);
try {
  const response = await fetch(url, {signal: controller.signal});
  if (!response.ok) {
    await response.body?.cancel();
    throw new Error(`upstream status ${response.status}`);
  }
  const receipt = await response.json();
  // 各字段核验通过后才可更新已有回执。
} finally {
  clearTimeout(timer);
}
```

如果外层已有更短的截止，取剩余预算，不在每次重试时无限续时。这个方案不能硬中断占用 JS 主线程的同步计算；大响应还需分块和资源限制。对订单修改类请求，取消本地等待不证明对方没有执行，需要业务幂等或状态核对。

## 最小运行

Node.js 24，无额外 npm 依赖：

```sh
node labs/node-fetch-shipment-body-deadline/verify.mjs
```

本机 HTTP 的第一条测试已观察到 200，但正文故意停在半条 JSON，超过 2 秒即失败且旧回执仍为 1 件。即使 503 返回像成功的 JSON 也不发布，完整 200 回执才把件数改成 7，运单仍为文本 `000021`。无真实承运商、跨网代理、吞吐或巨大响应测试。

[Node.js fetch](https://nodejs.org/download/release/v24.22.0/docs/api/globals.html#fetch) · [Fetch 中止和正文流](https://fetch.spec.whatwg.org/#abort-fetch) · [Undici 回归测试](https://github.com/nodejs/undici/blob/main/test/fetch/response.js)
