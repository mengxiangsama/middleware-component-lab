# PyArrow：首条没填运费，Parquet 仍保留整列

**解决什么问题：**发货对账接口返回一批字典，第一条尚未报价，字段不存在；后面的记录则有真实费用。用 `Table.from_pylist` 自动推断，第一条没有的字段可能整列消失，落盘后后续对账也找不回这些费用。预期三条运单保留“未知、1190 分、0 分”。

**怎么使用：**先校验允许的键和必填字段，再用显式 schema 构建 Arrow Table。用文本存运单号、可空整数分存运费；在写临时 Parquet 后读回列类型和数据。整个批次校验成功才替换发布文件。只传固定 schema 不会主动防止输入键拼错，仍需白名单。

1. 准备 Python 3.12，在独立环境运行 `python -m pip install -r labs/arrow-parquet-late-fee/requirements.txt`。
2. 在仓库根运行 `python3 -B labs/arrow-parquet-late-fee/verify.py`。首条无运费时，隐式推断文件只剩运单号；反序让费用列“出现”，说明列形状依赖顺序。
3. 显式 schema 的落盘/读回结果为 `NULL,1190,0`；`000021` 等前导零不丢。拼错键、非整数的运费分值和缺运单号被拒，之前正式文件逐字节不变。

Debian 13 / Python 3.12.16 / PyArrow 26.0.1。只测试同一临时文件系统上的合成内容、Parquet 写读及坏批次保留；不测试崩溃耐久、对象存储或真实费用。增加新字段先检查消费者和契约，不直接删掉未知列。

[Table.from_pylist](https://arrow.apache.org/docs/python/generated/pyarrow.Table.html#pyarrow.Table.from_pylist) · [PyArrow Parquet](https://arrow.apache.org/docs/python/parquet.html) · [上游 Table 测试](https://github.com/apache/arrow/blob/main/python/pyarrow/tests/test_table.py)
