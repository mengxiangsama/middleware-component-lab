# Python gzip 为同一份发货清单生成可复核的压缩字节

## 这个组件在项目中解决什么问题

出库文件重跑后，CSV 内容可能完全相同，gzip 文件摘要却不同：压缩头还可能记录原始文件名和生成时间。若发货清单的重传检测直接比较压缩包摘要，容易把同样的业务内容误判为更新。

Python `gzip.GzipFile` 可以显式固定 gzip 头；预期同一运行环境、相同输入字节和压缩参数生成同一份压缩字节，而真实金额变化仍能识别。

## 怎么使用

1. 使用 Python 3.9+，无需额外依赖。先约定 CSV 的编码、行序和换行；gzip 参数不能替会计数据统一排序。 [代码](archive.py) 流式复制到 `GzipFile(filename="", mtime=0, compresslevel=6)`，省略原始文件名并固定头里的时间戳。
2. 在私有临时路径压缩，关闭流后计算完整文件摘要。需要跨运行时比较业务内容时，另外比较未压缩的规范字节或其可信摘要；不要把压缩字节当作跨 zlib 实现的长期协议。
3. 接收端解压到末尾才能验证 gzip CRC。CRC 是损坏检测，不是身份验证；不可信传输需核对独立取得的完整摘要，接收器也应设置文件和解压后大小上限。

```sh
python3 -B -m unittest discover -s labs/python-reproducible-gzip-export -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、zlib 1.3.2。测试读写真正压缩文件。

| 场景 | 实测 |
| --- | --- |
| 同一 CSV，但 gzip 头的时间、文件名不同 | 解压内容相同，两个 gzip 摘要不同 |
| 固定时间、去掉文件名，输入重命名再重跑 | 压缩字节和解压后的 CSV 都相同 |
| 第二笔运费从 80 变 81 分 | 压缩摘要变化，解压后的记录正确 |
| 修改 gzip 尾部 CRC | 完整解压时拒绝 |

仅核对当前运行时和固定参数，不测试跨版本压缩指纹或生产归档链路。

- [Python gzip 官方示例](https://docs.python.org/3.12/library/gzip.html) · [CPython gzip 官方源码](https://github.com/python/cpython/blob/3.12/Lib/gzip.py) · [gzip RFC 1952](https://www.rfc-editor.org/rfc/rfc1952)
