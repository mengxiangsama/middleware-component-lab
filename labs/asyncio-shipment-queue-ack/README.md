# asyncio Queue：队列处理完，不等于发货对账成功

**解决什么问题：**对账工作者拿走一条坏数据后，如果忘记 `task_done()`，队列即使空了，批次仍不能结束。即使正确确认这条已处理的坏数据，负责发布报表的一方也不能把 `join()` 返回当成全批成功。

**怎么使用：**每次 `get()` 后用 `finally` 对应一次 `task_done()`，包括停止标记。业务结果另记成功和拒绝；工作者清空队列后，只有结果完整且没有拒绝才替换已发布值。对未知异常继续失败退出，不能把异常吞成业务成功。

1. 准备 Python 3.12（不需第三方依赖），仓库根执行 `python3 -B labs/asyncio-shipment-queue-ack/verify.py`。
2. 反例中队列空却等不到 join；修正后两个真实 asyncio 工作者跑有界队列，坏单 `000022` 虽已从待处理计数中扣除，却保留旧报表 1 件。
3. 改正坏单，重新处理合成批次，成功发布 3 张不同运单、10 件。实际部署应另加批次 ID、业务幂等及进程终止后的恢复；内存 Queue 的确认不是数据库提交或消息 Broker ACK。

Debian 13 / CPython 3.12.16；只测试一个进程、合成负件数和本地结果，不测试持久化、进程崩溃或被取消时的自动重放。

[asyncio Queue 官方 API](https://docs.python.org/3.12/library/asyncio-queue.html) · [CPython 3.12 Queue 实现](https://github.com/python/cpython/blob/3.12/Lib/asyncio/queues.py)
