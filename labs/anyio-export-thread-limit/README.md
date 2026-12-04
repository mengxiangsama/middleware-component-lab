# AnyIO 同步导出的线程配额与请求取消

## 这个组件在项目中解决什么问题

异步仓库 API 把旧的同步导出函数放到工作线程里。页面断开后，调用方不再等待，但同步线程还能继续写文件；如果这时释放同一个限流器的名额，另一个导出线程也能启动。只看已取消的 HTTP 请求数，无法判断磁盘上有几个任务仍在工作。

AnyIO `to_thread.run_sync` 转交同步工作，`CapacityLimiter` 为同一进程内的调用设预算。本例验证两种取消配置对实际工作线程和文件结果的区别。

## 怎么使用

1. 准备 Python 3.9+，在自己的虚拟环境中安装固定依赖：`python -m pip install -r labs/anyio-export-thread-limit/requirements.txt`。为耗用同一资源的请求复用一个 `CapacityLimiter` 实例，不要为每个请求创建独立预算。
2. 在 [验证代码](verify.py) 中用 `await anyio.to_thread.run_sync(write_report, ..., limiter=limit)`。保留默认的 `abandon_on_cancel=False` 时，等待者的取消不会让工作线程未完成就提前放掉此次占用。设为 `True` 可以让等待者提前返回，但不会杀掉线程。
3. 核对实际导出和文件，不只测协程返回时间。若要立即响应客户端但严格控制后台工作，另设由后台任务持有至真正退出的并发预算，或把导出交给有明确超时、取消和结果存储的独立 Worker。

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
