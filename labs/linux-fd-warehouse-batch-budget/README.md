# Linux RLIMIT_NOFILE：导入分片时别一次打开所有文件

## 这个组件在项目中解决什么问题

仓库日结要合并数十个对账分片。如果先把每个文件打开，再统一处理，就会和同一 Worker 的日志、连接等资源争抢文件描述符。系统限制耗尽时报 `EMFILE`；有足够磁盘空间也会失败。期望按有限批读取并关闭，最终仍收齐所有分片。

## 怎么使用

1. Linux 上先看该进程的 `RLIMIT_NOFILE` 软上限和打开描述符的趋势，例如用 `resource.getrlimit` 和 `/proc/进程PID/fd`。文件、套接字、管道共享进程额度；`EMFILE` 指本进程上限，和系统表耗尽的 `ENFILE` 不同。
2. 用 `with` 或 `ExitStack` 批量打开、处理和关闭；文件顺序由明确的分片顺序决定。这里每批 4 份，实际并发上限应给连接、日志和故障恢复预留余量。
3. 先确认是否泄漏再考虑提升部署限额。实验只降低一次性子进程的软上限，不改系统或父进程，不应该在生产进程里执行此对照。

从仓库根目录运行（Linux + Python 3，无额外安装）：

```sh
python3 -B labs/linux-fd-warehouse-batch-budget/verify.py
```

| 独立子进程读同样 96 份分片 | 实测 |
| --- | --- |
| 全部保持打开 | 软上限为 32 时提前收到 EMFILE；错误后恢复文件句柄基线 |
| 每次处理 4 份，随批关闭 | 相对基线最多多 4 个句柄，96 份按原顺序收齐 |
| 父进程 | 软、硬上限未改变 |

Debian 13 x86_64、Linux 6.18.64、CPython 3.12.16。真实文件与系统错误码，未连接数据库或生产存储，未验证整个系统的容量。枚举 `/proc/self/fd` 也可能短暂打开一个描述符，因此实验只比较同一方法在前后的差值。

参考：[Python resource 官方 API](https://docs.python.org/3.12/library/resource.html#resource.RLIMIT_NOFILE) · [Linux getrlimit](https://man7.org/linux/man-pages/man2/getrlimit.2.html) · [CPython resource 上游实现](https://github.com/python/cpython/blob/3.12/Modules/resource.c)
