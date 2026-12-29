# Python zipfile：发货包里有两个同名报表时拒绝导入

**解决什么问题？** 供应商重打包时把两版文件都追加到同一个 ZIP，两份都叫 `shipment.csv`，一份 2 件、一份 7 件。只按文件名取内容，可能读到一份，也看不出归档里另有不同内容。

**怎么用？** 用 `ZipFile.infolist()` 取得所有目录成员，再按既定文件清单检查每个成员恰好出现一次。通过后按已核准的 `ZipInfo` 对象读内容，不先把归档解包进工作目录。对账元数据也要和实际行数对齐。

## 最小接入

1. 导入契约明确约定成员文件名、编码、大小、CSV 表头与批次信息。例程只接受 `shipment.csv`、`batch.json` 各一个。
2. 由网关或收件任务先限制整体输入大小。读出目录后拒绝同名、缺失和额外成员；这一步不是原文件签名或来源验证。
3. 读入已选成员，按字符串保留运单号，检查行数与件数。只有全部通过才把这个批次提交给下游。示例不提供通用解压器。

## 运行和验证

只需 Python 3.9+ 标准库：

```sh
python3 -B labs/python-zip-shipment-members/verify.py
```

实测单报表有 000021 和 000038，共 7 件；重新打包保留两份时，按名读取返回后一个 7 件版本，用成员对象分别读出 2 件和 7 件，严格导入拒绝。缺清单或多出评审附件也拒绝，没有发布部分结果。只验证本机合成小文件、目录枚举与报表，不涉及生产文件、签名或网络。

参考 [Python zipfile](https://docs.python.org/3.12/library/zipfile.html) · [CPython 3.12 实现](https://github.com/python/cpython/blob/3.12/Lib/zipfile/__init__.py)。

<a id="manifest-rows"></a>
## 清单写了两次行数，后一项正好对得上，能收吗？

拒收整包。即便 ZIP 只有一个 `batch.json`，默认解码也可能只留下末项。单行报表用 `true` 或 `1.0` 同样能通过旧版字典相等判断。本例约定行数必须是 JSON 整数字面量。

在 [import_batch](verify.py) 读取成员后，用 `object_pairs_hook` 按解码后的字段名查重，再检查 `type(rows) is int`，最后与 CSV 去重校验通过的运单数比对。这里固定批次 B-01，接入时从可信收件记录取得预期批次。遇错隔离原件，请上游更正并整包重传。只有函数成功返回后才交付下游，多个消费者仍需在入库事务里按供货方和批次防重。

2026-12-29，macOS 26.5 arm64、CPython 3.13.7 标准库。仓库根目录执行以下[回归](verify_contract.py)：

```sh
python3 -B labs/python-zip-shipment-members/verify.py
python3 -B labs/python-zip-shipment-members/verify_contract.py
python3 -B -O labs/python-zip-shipment-members/verify_contract.py
```

修复前单行 000021 的清单分别写 `"rows":2,"rows":1`、`"rows":true`、`"rows":1.0` 均误收 2 件。修复后首条命令仍输出 PASS（两票 7 件），后两条各 3 项 OK。重复键（含转义同名）、非整数及数目不符均被拒，改回单个整数 1 得到 `corrected batch: (['000021'], 2)`。仅测本地临时 ZIP，未联调网关、并发入库或签名。

[JSON 重名字段](https://docs.python.org/3.13/library/json.html#repeated-names-within-an-object) · [布尔类型](https://docs.python.org/3.13/library/stdtypes.html#boolean-type-bool) · [CPython 解码用例](https://github.com/python/cpython/blob/v3.13.7/Lib/test/test_json/test_decode.py)
