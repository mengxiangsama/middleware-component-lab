# Python asyncio.TaskGroup：仓库有一份导出失败时，收完尾再返回

**解决什么问题：** 东、西仓并发生成清单，东仓表头出错后直接返回失败，西仓仍可能在写临时文件，撞上下一轮重试。默认 `asyncio.gather` 把第一个异常交给调用方，不会因为这类错误自动取消并等待其余任务。

**怎么使用：** Python 3.11+ 用 `async with asyncio.TaskGroup() as group` 收纳同一批次的协程，协程在 `finally` 关闭自己的资源或删除自己的暂存文件。整组正常退出后才能从各任务取结果、核对总数并替换旧报表。异常分组用 `except*` 按类型处理；取消要传播，不能吞掉 `CancelledError`。线程、子进程和已经提交的外部副作用需要另行停止或补偿，不由取消自动撤销。

```sh
python3 -B labs/python-taskgroup-warehouse-export/verify.py
```

只有标准库。CPython 3.12.16 / Linux 用事件同步时序，无需依赖 sleep 猜测：旧做法收到东仓异常时西仓仍在运行且有临时文件；TaskGroup 返回异常时西仓已取消并删除临时文件、旧报表 1 不变；两仓都成功后才发布 2+5=7。只测本机协程和文件，未接真实仓库、线程或生产系统。

[Python TaskGroup](https://docs.python.org/3.12/library/asyncio-task.html#task-groups) · [Python gather](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.gather) · [CPython 上游测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_asyncio/test_taskgroups.py)
