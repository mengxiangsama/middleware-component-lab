# Python logging：多个发货 Worker 共用一个轮转写入端

## 这个组件在项目中解决什么问题

每个发货 Worker 都把日志写入同一个文件，遇到轮转就可能由多个进程分别改名和重新打开文件。希望 Worker 只提交日志事件，始终由一个写入端负责写文件和轮转。除了查当前文件，还要能拼回轮转后的记录且不漏单。

## 怎么使用

1. 父进程创建 `multiprocessing.Queue` 并传给 Worker。Worker 只安装 `QueueHandler`，发送结构化发货日志，不直接打开共用日志文件。
2. 单写入端用 `QueueListener` 持续收队列，再用 `RotatingFileHandler` 轮转 `.jsonl`。示例用较小的 420 字节触发轮转，并留足 16 份归档。生产保留量按流量、空间和采集延迟设置。
3. 正常停机先让 Worker 停止产生日志、结束并刷完自己的队列，再停止监听和关闭文件。多进程队列不是持久队列，进程被强杀或磁盘写满不能用本例推断日志仍完整。不要把这套运行日志作为退款审计唯一凭证。

仓库根目录运行，需 Python 3，无第三方依赖：

```sh
python3 -B labs/python-logging-worker-rotation/verify.py
```

实测：两个真实 spawn 子进程各写 20 条，其中包含仓库、请求号和序号。停止后按最旧归档到当前文件的顺序回放，40 条 JSON 均能解析，请求号无缺失或重复，每个 Worker 自己的序号保持 0–19。不同 Worker 的全局先后不保证。Debian 13 x86_64、CPython 3.12.16；未验证外部采集器的轮转跟踪、崩溃恢复、磁盘满和长时间并发压力。

参考：[Python 官方多进程日志配方](https://docs.python.org/3.12/howto/logging-cookbook.html#logging-to-a-single-file-from-multiple-processes) · [官方 QueueListener API](https://docs.python.org/3.12/library/logging.handlers.html#queuelistener) · [CPython 处理器源码](https://github.com/python/cpython/blob/3.12/Lib/logging/handlers.py)
