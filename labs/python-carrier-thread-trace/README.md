# Python asyncio.to_thread：调用旧承运商 SDK 时保留对应订单的追踪号

**解决什么问题？** 异步发货服务把阻塞式承运商调用移到线程。东仓和西仓并发发货时，调用还能完成，但若直接用 `run_in_executor`，线程里的日志可能丢掉请求追踪号，排查失败时无法判断是哪一单。

**怎么使用？** 在处理请求的任务中用 `ContextVar` 保存日志追踪号，使用 `await asyncio.to_thread(...)` 执行同步 I/O，最后按 token 恢复。订单和件数仍显式传给 SDK，追踪上下文只用来关联日志，不作为授权依据。

```python
token = trace.set(trace_id)
try:
    receipt = await asyncio.to_thread(carrier_api, shipment, units)
finally:
    trace.reset(token)
```

`to_thread` 会在协程开始执行时复制当前上下文，不是创建协程对象时。如果调用由别的任务启动，要明确它应该捕获哪个上下文。需自定义线程池时，可以为每次调用单独 `copy_context()`，再让 executor 运行该副本的 `run(...)`；不要并发共用一个 Context。取消等待不意味着同步 SDK 的线程已经停止，应另外设置 SDK 自身超时。

## 验证

Python 3.12 标准库，无需服务、凭证或依赖：

```sh
python3 labs/python-carrier-thread-trace/verify.py
```

用 barrier 确保两次线程调用重叠。普通 executor 的两份结果都没有追踪号；`to_thread` 分别保留 `east-42` 与 `west-57`，两张运单依然是 2 件和 5 件，合计 7 件；线程内临时修改、结束后的任务上下文均未串号。另将同一个待运行协程推迟到新上下文中执行，核对它读的是执行时的追踪号。仅验证真实 Python 线程隔离和内存数据，不联网调用承运商，不测试进程池、取消或生产日志管道。

[asyncio.to_thread](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.to_thread) · [contextvars](https://docs.python.org/3.12/library/contextvars.html) · [CPython 回归测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_asyncio/test_threads.py)
