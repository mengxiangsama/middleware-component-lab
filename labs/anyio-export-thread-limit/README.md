# AnyIO 同步导出的线程配额与请求取消

## 这个组件在项目中解决什么问题

异步仓库 API 把旧的同步导出函数放到工作线程里。页面断开后，调用方不再等待，但同步线程还能继续写文件；如果这时释放同一个限流器的名额，另一个导出线程也能启动。只看已取消的 HTTP 请求数，无法判断磁盘上有几个任务仍在工作。

AnyIO `to_thread.run_sync` 转交同步工作，`CapacityLimiter` 为同一进程内的调用设预算。本例验证两种取消配置对实际工作线程和文件结果的区别。

## 怎么使用

1. 准备 Python 3.9+，在自己的虚拟环境中安装固定依赖：`python -m pip install -r labs/anyio-export-thread-limit/requirements.txt`。为耗用同一资源的请求复用一个 `CapacityLimiter` 实例，不要为每个请求创建独立预算。
2. 在 [验证代码](verify.py) 中用 `await anyio.to_thread.run_sync(write_report, ..., limiter=limit)`。保留默认的 `abandon_on_cancel=False` 时，等待者的取消不会让工作线程未完成就提前放掉此次占用。设为 `True` 可以让等待者提前返回，但不会杀掉线程。
3. 核对实际导出和文件，不只测协程返回时间。若要立即响应客户端但严格控制后台工作，使用[由后台任务持有至真正退出的并发预算](#export-worker)，或把导出交给有明确超时、取消和结果存储的独立 Worker。

```sh
python3 -B labs/anyio-export-thread-limit/verify.py
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、AnyIO 4.14.2，实际使用 asyncio 后端和本机工作线程。第一份导出暂停在文件写入前，取消等待它的协程，再启动第二份。

| 设置 | 验证结果 |
| --- | --- |
| `abandon_on_cancel=False`（默认） | 第一份仍占用唯一名额，第二份排队。实际同时运行的线程峰值为 1 |
| `abandon_on_cancel=True` | 第二份在第一份线程未结束时开始。此次版本和后端测到峰值为 2 |

释放测试闸门后，两份实际临时文件都写出且内容正确。说明取消等待不等于停止业务副作用。未验证 Trio 后端、线程中止、跨进程或生产负载。

- [AnyIO 线程文档与示例](https://anyio.readthedocs.io/en/stable/threads.html) · [4.14.2 run_sync 源码](https://github.com/agronholm/anyio/blob/4.14.2/src/anyio/to_thread.py)

<a id="export-worker"></a>

## 发货导出不再等待时，怎样守住一个写盘名额？

**请求只等结果，应用持有任务。** 适合一个进程、一个 asyncio 循环、少量可在内存保留的报表。与[直接等待或弃等](verify.py)比较，代价是维护任务状态，满额的新请求也要处理忙响应。[场景选择](../../docs/scenarios/shipment-export-filter.md#export-worker)

1. 在应用启动时创建长期任务组，向 [Exports](verify_waiter.py) 传入该组及同步写入函数。组的生命周期覆盖所有请求。应用退出时先停止接单并排空任务。
2. 在授权后调用 `ticket = exports.submit(key)`。示例 A、B、C 分别代表固定导出，接入时键要包含租户、授权范围、冻结批次、筛选条件和格式。每次取结果重新鉴权。查重与借名额在同一事件循环内完成，中间不挂起。不同键满额抛 `anyio.WouldBlock`，可提示稍后重试，无排队。
3. 请求执行 `await ticket.done.wait()`。取消这段等待不会取消应用组。组内用默认不弃等的线程调用，结束后归还名额。只在完成且路径有效时交付。I/O 错误保留失败记录，同键不盲目重写。先检查已有文件和残留，再用新一代任务重试。未知异常交给任务组处理。

从仓库根使用 Python 3.13 虚拟环境运行：

```sh
python3 -m pip install -r labs/anyio-export-thread-limit/requirements.txt
python3 -B labs/anyio-export-thread-limit/verify.py
python3 -B labs/anyio-export-thread-limit/verify_waiter.py
```

2026-12-26，macOS 26.5 arm64、CPython 3.13.7、AnyIO 4.14.2。默认等待与直接弃等的线程峰值分别为 1、2。后台方案两次输出一致：

```text
A detached, B busy, A written once; B collision retained, C written; peak=1
```

取消 A 的等待时写入仍被测试闸门挡住。B 首次被拒，A 重连和完成后查询共用一次写入。B 再试撞到预置文件，原内容未变，C 能完成，最终借用数为零。实测临时 CSV 与取消作用域，未接 HTTP。独占创建不保证中途写坏时自动清理。示例没有记录淘汰、持久化或进程间互斥，长期服务需另定保留期，跨实例需共享任务状态和并发控制。

[任务组示例](https://anyio.readthedocs.io/en/stable/tasks.html) · [固定版本线程调用实现](https://raw.githubusercontent.com/agronholm/anyio/4.14.2/src/anyio/to_thread.py)
