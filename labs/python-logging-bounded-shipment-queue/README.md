# Python QueueHandler：队列满时，区分“发货已完成”和“日志已写出”

## 这个组件在项目中解决什么问题

发货服务用异步日志隔离慢写入端。缓冲只有一格且暂时没人消费时，两个订单都已发货，但处理器只成功入队一条；生产设置 `logging.raiseExceptions=False` 后，另一条默认可以无声丢失。要分开核对业务结果、实际日志和缓冲丢弃计数。

## 怎么使用

1. 给非审计运行日志配可控的有界队列，明确过载处理策略。Python QueueHandler 默认用 put_nowait；队列满并不让业务日志调用等待写出。不要根据日志少一条就撤销或补做业务动作。
2. [示例](verify.py)在 enqueue 内只捕获 `queue.Full`，增加独立丢弃计数，保持非阻塞；不要把“队列满”的日志再打回同一队列。生产可用独立指标对计数增量发告警，按级别定义保护策略。合规审计或关键事件使用自己的可靠存储，不能只靠这条运行日志队列。
3. 正常停机先停止产生新记录并排空，再关监听；有界队列还满时 stop 的结束标记也要保证有空间。示例显式等唯一入队项被收走，再停止监听。

```sh
python3 -B labs/python-logging-bounded-shipment-queue/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 实跑：两条合成运单业务状态完成，默认处理器写入端只收到 000042，无丢弃计数；计数型处理器仍只收到 000042，但丢弃精确为 1。只验证单进程标准队列与真实 QueueListener，不代表磁盘写入成功、跨进程语义或崩溃耐久。

[Python QueueHandler / QueueListener](https://docs.python.org/3.12/library/logging.handlers.html#queuehandler) · [CPython 上游实现](https://github.com/python/cpython/blob/3.12/Lib/logging/handlers.py)
