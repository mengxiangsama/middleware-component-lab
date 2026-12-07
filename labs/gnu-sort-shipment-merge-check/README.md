# GNU sort：合并仓库分片前先验证排序

## 这个组件在项目中解决什么问题

东仓和西仓分别导出按运单排好序的发货明细。合并后，同一运单要连续出现，才能按组算件数。西仓有一份旧导出顺序不对，此时 `sort -m` 仍可能返回 0，但同一运单被拆成两组。若把组结果按运单写入映射，后写的 7 件会覆盖前面的 2 件，实际应为 9 件。

## 怎么使用

1. 例如使用无表头 TSV，列为运单、事件、件数。把它们固定为本轮独占、写完即不再修改的快照；把运单当文本，保留前导零。这里的键规则是第一列字节顺序，`-s` 取消整行的末级比较。
2. 合并前用**同样的** locale、分隔符和键对每个分片运行 `sort -c`；返回 1 表示发现失序，其他非零也应该终止。成功后才 `sort -m`；产物落临时文件，核对顺序及业务数据后再替换旧结果。
3. 如果生产方不保证已排序，先在隔离快照中用正常的 `sort` 排序，再进入合并流程。排序检查不验证运单是否重复投递、分片是否缺失，也不解析带引号或内嵌换行的 CSV。

GNU sort 的最小调用（Bash）：

```bash
export LC_ALL=C
options=(-s -t $'\t' -k1,1)
sort "${options[@]}" -c -- east.tsv &&
sort "${options[@]}" -c -- west.tsv &&
sort "${options[@]}" -m -- east.tsv west.tsv > merged.tsv &&
sort "${options[@]}" -c -- merged.tsv
```

上面的 `merged.tsv` 是本轮中间文件，不是正式发布地址。从仓库根目录运行独立验收，需 GNU coreutils 和 Python 3：

```sh
python3 -B labs/gnu-sort-shipment-merge-check/verify.py
```

实测 GNU coreutils 9.7、Debian 13 x86_64、CPython 3.12.16：无检查时真实命令退出 0，`000021` 两组2/7件且最后只剩7；检查拦下西仓并保留旧发布字节。重新排序后得到运单 `000021/000042/000057` 各 9/4/3 件，共 16 件。例程按小数据读入，生产大批应流式聚合并另做事件完整性和并发发布校验。

参考：[GNU sort 手册](https://www.gnu.org/software/coreutils/manual/html_node/sort-invocation.html) · [GNU coreutils 9.7 实现](https://github.com/coreutils/coreutils/blob/v9.7/src/sort.c)
