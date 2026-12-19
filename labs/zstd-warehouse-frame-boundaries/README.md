# Zstandard：合并两份压缩发货单后，不能只解到第一帧

**解决什么问题？** 两个仓各自压缩一份发货增量，再把两帧交给对账程序。只用 Python 的一次性 `decompress()`，示例版本按默认设置可能安静返回第一帧。第一仓的行和内容都有效，但第二仓整份没进入报表。

**怎么使用？** 只有单帧的接口给 `decompress(..., allow_extra_data=False)`，把多余压缩数据当输入错误。确实允许拼接时，用多帧流式读取；发布报表还要根据可信清单确认帧结束、帧数、摘要和业务行数。成功读到内容不等于帧和整批完整。

```python
with zstandard.ZstdDecompressor().stream_reader(
    source, read_across_frames=True
) as reader:
    # 真实大文件分块处理，累计输出字节、摘要和业务行，校验后发布。
    consume(reader)
```

本例用每帧 `decompressobj().eof` 检查结束，`unused_data` 交给下一帧，并与独立清单比较。一份小的内部固定样例可以留在内存；量大或来自外部时需要分块、限制压缩和展开大小并暂存；这段教学代码没有实现通用的尺寸限额或上线发布。

## 最小实测

需 Python 3.12 和 `zstandard==0.25.0`。已安装依赖时从仓库根运行：

```sh
python3 -B labs/zstd-warehouse-frame-boundaries/verify.py
```

- 默认一次性解码：1 行 2 件；完整两帧：2 行 7 件，保留文本运单号。
- 单帧严格接口拒绝第二帧。双帧业务契约遇到截去最后两字节的帧或意外第三帧时，保留旧报表 1 件。
- 只验证合成的内存压缩帧及清单，不调用承运商、文件存储或报表发布系统。和 [整份 CSV 的 Go 流式校验](../zstd-warehouse-csv-export/README.md)相比，这里专门复现 Python 一次性解码只读第一帧的差异。

[python-zstandard 解压接口](https://python-zstandard.readthedocs.io/en/0.25.0/decompressor.html) · [上游测试](https://github.com/indygreg/python-zstandard/blob/main/tests/test_decompressor.py) · [RFC 8878 格式](https://www.rfc-editor.org/rfc/rfc8878#section-3.1)

<a id="cli-publication-gate"></a>

## 解压管道退出 0、合计也对，就能发布仓库报表吗？

**不能。** 最后一帧少了校验尾时，zstd 可能已经写出两条 CSV 和正确的 7 件合计，最后才报错。Bash 默认返回最后一段统计命令的退出码，可能仍是 0。加 `pipefail` 会让整条管道失败，但不能撤销命令已经写出的内容。另一方面，`zstd -t` 成功也只证明压缩格式可解，不能证明运单归属正确。

**怎么使用？** 使用 Python 调度 zstd CLI，输出只写同目录暂存，等解压进程成功退出后，才逐票核对来自批准批次的独立清单。缺票、错票、重复、格式异常都不发布。核对通过才替换本机现行文件；任何失败保留旧版。压缩成功、CSV 可读和业务完整是三个不同的检查。

1. 依赖 Python 3.12、zstd CLI 1.5.7；Bash 只用于对照。输入为本机已授权、稳定的两帧文件，第一帧带唯一表头 `tracking_no,units`，仅支持一票一行及六位文本号。
2. 调用 [publish](publish_csv.py)，传入源路径、现行 CSV 路径与服务端已批准的运单件数映射，例如 `{"000021": 2, "000042": 5}`；不得从同一待验文件反推清单。示例限制压缩和展开各 128 KiB，不能当作通用上传安全限制。在线系统还须限制并发、解压窗口和总耗时。
3. 单发布者在本地同一文件系统切换。收到失败先查解压退出状态或账单差异，等原批次修好再跑；不要在管道里直接覆盖现行文件。本例不处理共享挂载、断电持久化或并发发布。

```sh
python3 -B labs/zstd-warehouse-frame-boundaries/test_publish_csv.py
```

2026-12-19 北京时间 14:00，OpenAI 托管 Debian 13 x86_64，Python 3.12.16、zstd CLI 1.5.7。两次实际压缩、截尾、管道解码与对照。坏尾场景：普通 Bash 管道退出 0，启用 pipefail 后退出 1，但两条命令仍都输出 7。发布校验保持上版 1 件。另一份文件帧完好、总量也为 7，但把 `000042` 换成 `000099`，因此拒收。更正件成功切换为两票 7 件，未留暂存文件。[测试](test_publish_csv.py)

上游：[zstd 1.5.7 CLI 手册及多文件示例](https://github.com/meta/zstd/blob/v1.5.7/programs/zstd.1.md)、[帧格式](https://github.com/meta/zstd/blob/v1.5.7/doc/zstd_compression_format.md)和 [Bash 管道退出语义](https://www.gnu.org/software/bash/manual/bash.html#Pipelines)。
