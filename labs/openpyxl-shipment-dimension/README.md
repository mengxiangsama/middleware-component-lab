# openpyxl：工作表范围写错时，不要把发货批次当空

**解决什么问题：** 发货表的 XLSX 制作者只写了 `A1:A1` 的使用范围，文件里其实有表头两列和三条运单。只读模式按该元数据迭代，可能只看到一个单元格；一旦把它当空批放行，这三条便没入账。

**怎么使用：** 用 `load_workbook(path, read_only=True, data_only=False)` 打开已约定来源的批次。通过 `calculate_dimension()` 观察声明范围，发现与可信清单和预期表头冲突时，在独立扫描前调用 `sheet.reset_dimensions()`；它只改变读取边界，不改原表、更不能补出实际缺失的数据。按表头、类型、条数和件数进行确认，成功才让导入进入后续业务步骤。用 `finally` 关闭只读工作簿。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/openpyxl-shipment-dimension/requirements.txt
.venv/bin/python -B labs/openpyxl-shipment-dimension/verify.py
```

| 输入 | 实测结果 |
| --- | --- |
| 正常声明 `A1:B4` | 三条运单、八件 |
| 声明 `A1:A1`、实际仍完整，直接依赖原范围 | 只读到 `运单` 一个表头单元格 |
| 同一文件重扫 | `000042,42,000070`，三条八件，前导零保留 |
| 声明也为 `A1:A1`，但文件真少一条 | 重扫只得两条七件，清单校验拒绝 |

样例用当前进程生成真实 XLSX，随后只改测试副本的尺寸元数据，未访问业务工作簿。Linux CPython 3.12.16、openpyxl 3.1.5 实测。大批接入要对可信输入设置文件与行数上限，产物先暂存再提交；不要以重扫代替清单、重复键或账目核对。样例不覆盖所有设备的坏尺寸类型，不接数据库，也未实测网络导入。

当声明看起来正常却漏掉末行，或总数相同但运单被替换时，见[按文本运单号和件数逐项核对](../openpyxl-shipment-text-ids/README.md#batch-integrity)。该入口在读取前统一重置范围，本页例程只针对 `A1:A1` 演示。

[openpyxl 只读模式与使用范围](https://openpyxl.readthedocs.io/en/stable/optimized.html) · [openpyxl 上游](https://foss.heptapod.net/openpyxl/openpyxl)
