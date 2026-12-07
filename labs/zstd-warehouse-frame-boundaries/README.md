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
