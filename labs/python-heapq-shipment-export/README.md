# Python heapq.merge 流式合并多仓发货清单

## 这个组件在项目中解决什么问题

各仓按发货时间分别导出有序清单，汇总时既要保留同一秒的多笔运单，又不想把全部明细读入内存重新排序。`heapq.merge` 从多路有序迭代器取当前最小项。Python `csv` 负责读取和写出，`os.replace` 在本例中只发布已经完整生成的文件。

预期是多个仓的清单按完整键 `(shipped_at, shipment_id)` 排成一份；遇到迟到的逆序行或相同完整键时，已有合格报表不被未完成输出覆盖。

## 怎么使用

1. 准备 Python 3.9+，只用标准库。要求每个源文件有一致表头，按 UTC epoch 秒及文本运单 ID 升序导出。比较规则要一致（本例 ID 按 Python 字符串序比较）；时间相同不等于重复。
2. 利用 [代码](merge_shipments.py) 的 `sorted_rows` 逐行检查各输入是否按完整键严格增加，再用 `heapq.merge(*inputs, key=...)` 归并。不把所有输入拼成列表，归并堆随来源数量增长；所有输入文件在本例中同时打开。
3. 写到目标目录的独立临时文件，合并成功并关闭文件后用 `os.replace` 更新此报表路径，失败时删除中间文件。如果不存在可发布版本，不留下半份报表。同一目标应由单一作业发布；示例不承诺断电持久性、并发发布隔离或跨文件系统的原子性。

从仓库根目录运行：

```sh
python3 -B -m unittest discover -s labs/python-heapq-shipment-export -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16。用临时目录运行真实 CSV 文件读写与归并。

| 场景 | 结果 |
| --- | --- |
| 两仓时间戳有并列，另一个仓无明细 | 输出按 S-101、S-102、S-103、S-104 排序，共 4 行、320 分 |
| 一个仓在第三行出现逆序，且已有报表 | 报错，旧报表内容不变，且无临时输出文件 |
| 两仓出现相同的完整键 | 报错，未发布报表，也无临时输出文件 |

这里只拒绝相同的完整排序键，不将「同一个 ID 在不同时间出现」判定为重复。如果业务要查跨时间的重复单据，应另用有唯一约束的存储或其他可核对的去重流程。没有跑生产数据或内存基准。

- [heapq.merge 官方文档](https://docs.python.org/3.12/library/heapq.html#heapq.merge) · [CPython 官方源码](https://github.com/python/cpython/blob/3.12/Lib/heapq.py)
- [csv 官方文档](https://docs.python.org/3.12/library/csv.html) · [os.replace 官方文档](https://docs.python.org/3.12/library/os.html#os.replace)
