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

Debian 13 x86_64、CPython 3.12.16、官方客户端 0.23.1 源码实测。两个真实子进程写 mmap 文件，客户端从实际回环 HTTP 读取抓取文本。上述基础实验直调退出钩子的库函数，未运行 Gunicorn、Prometheus 服务端或重放业务事件；指标不用于业务去重或审计。

参考：[官方多进程指南](https://prometheus.github.io/client_python/multiprocess/) · [0.23.1 的官方测试](https://github.com/prometheus/client_python/blob/v0.23.1/tests/test_multiprocess.py)

<a id="worker-exit"></a>

## 请求断了，为什么成功率还是满分，在途也不归零？

**解决什么业务问题？** 第一票返回成功，第二次发货请求已开始，处理进程却在记录结局前退出。新进程能接请求，指标端点也能返回 200。只看已分类结果仍是 1/1，无法证明两次请求都成功。见[发货成功率与采集完整性](../../docs/scenarios/shipment-success-ratio.md#worker-exit)。

**建议怎么使用？** 多个 Gunicorn Worker 共享一个抓取端点时，按上文在启动主进程之前设置独立的 `PROMETHEUS_MULTIPROC_DIR`。在 [Gunicorn 配置](worker_hooks.py) 中接入主进程的 `child_exit`，根据已退出子进程的 PID 清理存活进程的 Gauge。不要删除仍服务的主进程目录或退出者的累计量。单进程可用普通内存指标，省去共享目录和生命周期管理。

1. 在业务入口使用 [handle](shipment_app.py) 包住一次操作。只把已明确成功的结果正常返回，明确失败抛异常。若渠道超时后结果未知，须单独建模并查原单，不能直接当成明确失败。示例仅区分正常返回、显式异常和进程退出。
2. 将同文件的 `metrics` 挂到 WSGI 的 `/metrics`。使用独立收集器，每个实例抓一份汇总。不要再把其中的进程当成独立抓取目标。若需要逐进程定位，应另保留进程生命周期记录。
3. 在同一主进程生命周期、已静止且采集完整的前提下，比较开始数与成功、失败之和。差额只是待查线索。并发采样、仍在执行、跨窗口或主进程重启都可能影响判断。退出钩子不能补齐丢失的结果。按请求号核对业务流水，确认是否需要补偿，禁止根据指标直接重发。

### 在本地复现

从仓库根在独立 Python 环境运行。使用 [固定依赖](restart-requirements.txt)，无需 Docker、外部队列或 Prometheus 服务端。

```sh
python3 -m pip install --no-cache-dir -r labs/prometheus-python-multiprocess-workers/restart-requirements.txt
python3 -B labs/prometheus-python-multiprocess-workers/verify_restart.py
python3 -B labs/prometheus-python-multiprocess-workers/verify.py
```

[测试程序](verify_restart.py)仅供本机使用。两组分别启动一个 Gunicorn 主进程和一个同步 Worker，继承已绑定到回环随机端口的套接字。测试先请求成功，再让处理第二个请求的 Worker 以退出码 17 中断，预期每组各一条退出错误日志。客户端观察到断连后从替换进程抓取指标，再提交一次明确失败的请求。主进程和临时目录由脚本回收。

2026-12-24，macOS 26.5 arm64、CPython 3.13.7、Gunicorn 27.0.1、prometheus-client 0.23.1。两次普通运行与一次主测试脚本优化模式结果一致。四列依次是开始、成功、明确失败、在途。

```text
hook=False after exit=(2, 1, 0, 1) after explicit failure=(3, 1, 1, 1)
hook=True after exit=(2, 1, 0, 0) after explicit failure=(3, 1, 1, 0)
PASS started=3 classified=2 unresolved=1
```

未配钩子时死进程留下一条在途。配置后在途归零，累计量没有消失，第三次请求后仍有一次未分类。基础脚本另验两个存活进程合计 8/6，登记退出后 8/4。实测覆盖本机 HTTP、真实进程替换和 mmap 聚合。发货操作为测试函数，未连接承运商，未验证告警投递、整机崩溃或自动补单。

官方参考　[多进程](https://prometheus.github.io/client_python/multiprocess/) · [示例](https://raw.githubusercontent.com/prometheus/client_python/v0.23.1/tests/test_multiprocess.py) · [实现](https://raw.githubusercontent.com/prometheus/client_python/v0.23.1/prometheus_client/multiprocess.py) · [退出钩子](https://raw.githubusercontent.com/benoitc/gunicorn/27.0.1/gunicorn/config.py) · [主进程](https://raw.githubusercontent.com/benoitc/gunicorn/27.0.1/gunicorn/arbiter.py)
