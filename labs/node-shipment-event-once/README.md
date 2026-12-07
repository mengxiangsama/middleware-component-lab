# Node.js events.once：等齐同一轮发出的发货确认

## 这个组件在项目中解决什么问题

一次发货报表要同时收到清点结果和暂存完成信号，然后才发布。一个回调可以紧接着发两条事件。按顺序各写一次 `await once(...)` 时，第二个监听器可能在第二条已经发完后才装上。不是清点了就可以发布，也不能一直挂着等已经错过的确认。

## 怎么使用

1. 每个作业有自己的一次事件作用域。**先**创建两项等待，然后启动可能立即发事件的生产者。对实际作业提供截止或取消信号；本例正常上限 1 秒，并在失败或结束时清理本次等待。
2. 等到两个结果后，比较运单和件数。暂存事件只证明示例中的回调已发生；真实业务应从写入端的完成或持久化回执发出，而不是接受任务时就发。
3. 如果要反复接收同一种事件，需持续监听或用有界队列，不要用多个 `once` 同时等同名事件来代表多份结果。这里用一次两种不同事件，不替代跨进程可靠消息。

独立作业的关键顺序：

```js
const opts = { signal };
const waiting = Promise.all([
  once(bus, 'counted', opts),
  once(bus, 'stored', opts),
]);
const [[[counted], [stored]]] =
  await Promise.all([waiting, Promise.resolve().then(start)]);
```

仓库根目录运行，建议 Node.js 24，不安装 npm 包：

```sh
node --test labs/node-shipment-event-once/shipment.test.cjs
```

实测 Node.js v24.22.3 / Debian 13 x86_64：同一个 `nextTick` 先后触发两次真实 `emit`，逐个等待的第二个事件无监听器、发货报表未发布；先挂好两项等待后发布运单 `000021` 共 7 件。只有 4 件、暂存报错、启动失败或明确取消均不发布，并移除剩余监听。这里的暂存是进程内合成事件，不证明有文件或数据库提交。

参考：[Node.js 官方 events 文档](https://nodejs.org/api/events.html#eventsonceemitter-name-options) · [Node.js v24 官方 once 测试](https://github.com/nodejs/node/blob/v24.x/test/parallel/test-events-once.js)
