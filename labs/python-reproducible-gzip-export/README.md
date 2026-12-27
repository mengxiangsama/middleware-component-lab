# Python gzip 为同一份发货清单生成可复核的压缩字节

## 这个组件在项目中解决什么问题

出库文件重跑后，CSV 内容可能完全相同，gzip 文件摘要却不同：压缩头还可能记录原始文件名和生成时间。若发货清单的重传检测直接比较压缩包摘要，容易把同样的业务内容误判为更新。

Python `gzip.GzipFile` 可以显式固定 gzip 头；预期同一运行环境、相同输入字节和压缩参数生成同一份压缩字节，而真实金额变化仍能识别。

## 怎么使用

1. 使用 Python 3.9+，无需额外依赖。先约定 CSV 的编码、行序和换行；gzip 参数不能替会计数据统一排序。 [代码](archive.py) 流式复制到 `GzipFile(filename="", mtime=0, compresslevel=6)`，省略原始文件名并固定头里的时间戳。
2. 在私有临时路径压缩，成功关闭后[发布正式文件](#gzip-publish)。调用方可再计算完整文件摘要。需要跨运行时比较业务内容时，另外比较未压缩的规范字节或其可信摘要；不要把压缩字节当作跨 zlib 实现的长期协议。
3. 接收端解压到末尾才能验证 gzip CRC。CRC 是损坏检测，不是身份验证；不可信传输需核对独立取得的完整摘要，接收器也应设置文件和解压后大小上限。

```sh
python3 -B -m unittest discover -s labs/python-reproducible-gzip-export -v
```

## 怎么核对结果

2026-12-04 原版验证，Debian 13 x86_64 云电脑、CPython 3.12.16、zlib 1.3.2。测试读写真正压缩文件。

| 场景 | 实测 |
| --- | --- |
| 同一 CSV，但 gzip 头的时间、文件名不同 | 解压内容相同，两个 gzip 摘要不同 |
| 固定时间、去掉文件名，输入重命名再重跑 | 压缩字节和解压后的 CSV 都相同 |
| 第二笔运费从 80 变 81 分 | 压缩摘要变化，解压后的记录正确 |
| 修改 gzip 尾部 CRC | 完整解压时拒绝 |

仅核对当前运行时和固定参数，不测试跨版本压缩指纹或生产归档链路。

- [Python gzip 官方示例](https://docs.python.org/3.12/library/gzip.html) · [CPython gzip 官方源码](https://github.com/python/cpython/blob/3.12/Lib/gzip.py) · [gzip RFC 1952](https://www.rfc-editor.org/rfc/rfc1952)

<a id="gzip-publish"></a>

## 清单写到一半失败，怎样避免仓库拿到可解压的残件？

[发货导出](../../docs/scenarios/shipment-header-pagination.md#gzip-publish)要在源批次封存后才开始压缩。旧代码直接打开成品名，写完 S-101 时若读下一单失败，关闭压缩流可能生成一份仅含 S-101 的合法 gzip。修复后，同一异常不会创建成品名。

1. 在导出 Worker 调用 [compress_report](archive.py)，传入稳定源 CSV 和批次专属目标路径。需要 Python 3.9+、可写的受信目录及支持硬链接的本地文件系统。下游按正式路径取件，不递归扫描临时目录。
2. 函数在目标目录下建立独立临时目录。源文件、压缩流和底层文件都成功关闭后，用 os.link 创建成品名，再清理临时目录。无需先检查文件是否存在。两个任务争用同名时，只有一个能成功创建，不支持硬链接时应停止交付。
3. 失败后先查成品。若不存在，修复读写错误后从同一封存源重试。若已存在，包括链接成功但清理或应答失败的情况，先核对批次、完整解压内容与可信清单。相同才视作重传，差异要隔离并另发更正版本。不能靠覆盖或删除获胜文件恢复。

仓库根运行[测试](test_archive.py)，仅用标准库。

~~~sh
python3 -B -m unittest discover -s labs/python-reproducible-gzip-export -v
~~~

2026-12-28，macOS 26.5 arm64、CPython 3.13.7、zlib 1.2.12，三次各五项通过。

    interrupted=absent retry=S-101,S-102
    same_name=1 published, 1 conflict, winner intact

故障用例向真实压缩流写入首单后注入 OSError，旧版可解压出首单，修复后无正式文件，重跑读回两单。竞争用例用屏障让两份末行运费不同的归档同时调用系统硬链接，核对成品属于获胜者且没有临时目录残留。原文件头、金额变化与 CRC 回归通过。未模拟实际介质损坏、强杀、断电、网络盘或对象存储。源文件提前正常结束仍须另查批次完整性。

[gzip 实现](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/gzip.py) · [CPython 测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_gzip.py) · [os.link](https://docs.python.org/3.13/library/os.html) · [POSIX 同名冲突](https://pubs.opengroup.org/onlinepubs/9799919799/functions/link.html)
