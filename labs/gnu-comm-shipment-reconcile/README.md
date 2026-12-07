# GNU comm：发货对账分开报告漏扫、计划外和重复扫描

**解决什么问题：** 计划发货清单含 `000042` 和 `42` 两个不同运单。扫码枪重发 `000042` 时，它不能冒充一个计划外运单，也不能把前导零去掉后与另一单合并。计划与扫描来源的文件可能各自随到达顺序输出。

**怎么用：** 把每份合法明细投影成「一行一个运单 ID」，在同一个 `LC_ALL=C` 环境按文本排序。用 `uniq -d` 从实扫的已排序明细保留重复 ID，再分别去重，以 `comm --check-order` 比较集合。不要先转数字，也不要把退出码当业务结果：退出成功不代表两份清单相等。

```sh
sh labs/gnu-comm-shipment-reconcile/verify.sh
```

需要 GNU coreutils（`sort`、`uniq`、`comm` 等）及 POSIX shell。上游若交付 CSV 等有结构的报表，先用对应解析器校验列、空键和报表期，再提取 ID；这里约定行中没有分隔符、换行或空 ID，讨论的是同仓同批次。实际发布要等所有命令成功后再读取结果，失败时不消费可能写出的部分 stdout。

| 业务结果 | 命令或步骤 | 实测 |
| --- | --- | --- |
| 期望有、实扫无 | `comm --check-order -23 expected.set scanned.set` | `000070` |
| 实扫有、期望无 | `comm --check-order -13 expected.set scanned.set` | `9000` |
| 两边都有 | `comm --check-order -12 expected.set scanned.set` | `000042,42` |
| 同一运单重复扫描 | `uniq -d scanned.sorted` | `000042` |

Linux GNU coreutils 9.7 实测：直接比未去重行会把 `000042` 错放进实际独有的列表；两份相同但未排序的输入，在默认模式下可能输出空差集，显式检查则拒绝。这里只测试本地无业务数据的文本清单，不去重真实业务事件，不替代承运商侧签收状态。

[GNU comm 手册](https://www.gnu.org/software/coreutils/comm) · [GNU 9.7 comm 源码](https://github.com/coreutils/coreutils/blob/v9.7/src/comm.c)
