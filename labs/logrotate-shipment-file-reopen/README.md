# logrotate：轮转发货日志后确认程序写进了新文件

## 这个组件在项目中解决什么问题

发货服务长期开着一个日志文件。每天归档时，系统把它改名并创建同名新文件；服务若仍持有旧文件描述符，新的发货记录会写进归档，盯着当前文件的采集器就可能看不到这些记录。要同时核对当前文件和归档中的发货请求号。

## 怎么使用

1. 文件和归档由 logrotate 管理；在 Linux 上由 Python 服务使用 `WatchedFileHandler`。它在写入前观察路径对应的设备和 inode 变化，变化时重新打开文件。如果服务自行轮转，不要再让外部任务轮转同一个文件。
2. 在**专用测试目录**建一份绝对路径配置，按运行用户确定权限。下面这个目录是假设的专用目录；例程自行生成等效配置，不读系统配置。

```conf
"/path/to/staging/shipment.log" {
    rotate 2
    nocompress
    create 0600
}
```

```python
from logging.handlers import WatchedFileHandler
handler = WatchedFileHandler("/path/to/staging/shipment.log", encoding="utf-8")
logger.addHandler(handler)
```

3. 在测试中先写一条，再执行 `logrotate -f -s /path/to/staging/rotate.state /path/to/staging/rotate.conf`，写另一条，核对两份文件。没有重新打开能力的程序可能用 `copytruncate` 保持原 inode，但官方手册指出复制与截断之间存在丢日志窗口。本实验不把它当无损方案，也不模拟竞争写入。

从仓库根目录执行，需要 Linux、真实 logrotate 和 Python 3，无第三方 Python 依赖：

```sh
LOGROTATE_BIN=logrotate python3 -B labs/logrotate-shipment-file-reopen/verify.py
```

| 对照 | 归档 | 当前文件 |
| --- | --- | --- |
| `create` + 普通 FileHandler | `000021`、`000042` | 空 |
| `create` + WatchedFileHandler | `000021` | `000042` |
| `copytruncate` + 普通 FileHandler | `000021` | `000042`（原 inode） |

实际用 Debian 13 x86_64、logrotate 3.22.0、CPython 3.12.16。每组均调用独立进程，并核对路径和写入端文件描述符指向的 inode。未验证压缩、跨文件系统轮转、权限切换、采集器状态或轮转过程中并发写入。运行日志不是发货审计的唯一凭证。

参考：[logrotate 3.22.0 官方手册源码](https://github.com/logrotate/logrotate/blob/3.22.0/logrotate.8.in) · [Python WatchedFileHandler](https://docs.python.org/3.12/library/logging.handlers.html#watchedfilehandler)
