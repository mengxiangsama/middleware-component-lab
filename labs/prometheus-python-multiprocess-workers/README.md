# Prometheus Python Client：合并发货服务多个 Worker 的指标

## 这个组件在项目中解决什么问题

一个 Python 服务启动多个 Worker 处理发货事件，Prometheus 只抓一个 HTTP 指标端点。普通内存计数在各进程里互不相通，抓哪个进程就只看到哪个。多进程模式按 Worker 写入共享目录，再由采集端加总；Worker 退出时去掉它的“在途任务”值，却不丢已经处理的累计量。

## 怎么使用

1. 服务启动前创建一份新的、仅属于本实例这一轮运行的目录，并在父进程设置 `PROMETHEUS_MULTIPROC_DIR`。工作进程要在导入客户端库前继承该变量。滚动发布的不同实例不要复用同一目录，不要抹掉仍在运行的其他 Worker 的文件。
2. Worker 用 `Counter` 记录累计处理事件数，用 `Gauge(..., multiprocess_mode="livesum")` 汇总当前仍在运行进程的在途任务数。父进程在确认 Worker 退出后调用 `multiprocess.mark_process_dead(pid)`。用 Gunicorn 时把它放到 `child_exit` 钩子里；不是所有 Gauge 模式都会删除死进程数据。
3. 把 `MultiProcessCollector` 注册到单独的 `CollectorRegistry` 并给 `/metrics` 输出，不把相同指标实例重复注册到聚合器。Prometheus 配置按应用实例抓取；跨多个实例先算各自 Counter 增量再做聚合。

从仓库根目录执行，需能使用 Python 3 的虚拟环境：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/prometheus-python-multiprocess-workers/requirements.txt
.venv/bin/python -B labs/prometheus-python-multiprocess-workers/verify.py
```

| 真实 HTTP 抓取阶段 | 累计处理数 | 在途任务数 |
| --- | ---: | ---: |
| 两个 Worker 都运行 | 3+5=8 | 2+4=6 |
| 第一个 Worker 已退出，但钩子尚未登记 | 8 | 6（仍陈旧） |
| 调用 `mark_process_dead` | 8 | 4 |
| 新空目录开始下一轮、还没有事件 | 指标未出现 | 指标未出现 |

Debian 13 x86_64、CPython 3.12.16、官方客户端 0.23.1 源码实测。两个真实子进程写 mmap 文件，客户端从实际回环 HTTP 读取抓取文本。实验直调退出钩子的库函数，未运行 Gunicorn、Prometheus 服务端或重放业务事件；指标不用于业务去重或审计。

参考：[官方多进程指南](https://prometheus.github.io/client_python/multiprocess/) · [0.23.1 的官方测试](https://github.com/prometheus/client_python/blob/v0.23.1/tests/test_multiprocess.py)
