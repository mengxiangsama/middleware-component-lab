# DuckDB：承运商运费表换行顺序，不能按行位置对账

## 这个组件在项目中解决什么问题

仓库出库清单与承运商账单各有 3 票。承运商按自己的顺序导出，按行位置拼接后总运费仍是 2400 分，东仓却成了 2100 分而非 1500，西仓少记 600 分。两个承运账户可同时有 `000042`，同一账户的 `000042` 和 `42` 也可能是两票。

## 怎么使用

1. 使用 Python 3 和固定的 DuckDB 1.5.0。只接同一账期、同币种、按账户每票恰好一条运费的两份独立 CSV。先确认输入批次和约定模板；样例按固定列模式读取，账户与运单从文件读为 VARCHAR，费用列已采用整数分，不依据顺序、金额或相似号补匹配。
2. 导入任务先暂存完整的两份文件。运行 [reconcile.sql](reconcile.sql) 对两侧分别按「承运账户＋文本运单」分组计数，再检查每个键两侧都恰好一次。示例也拒绝必填字段空值及负费用。错键、漏票、重复或缺值，当前批返回待核对，不进入下游发布。
3. 核对通过后用同一批暂存表按组合键连接，再归集仓库。若账单同票多收费项，先核实费用项 ID、费种和合同，然后汇总到相同粒度；不要任意丢重复。只有裸金额或文件顺序，没有权威关联键时不能证明逐票正确。
4. `POSITIONAL JOIN` 用于两侧物理顺序本身就是有保证的对应关系；它不会核对业务键，输入不同长度还能得到补 NULL 的行。现实上游可独立排序时不能用它做账。仅有两个全空文件也不能证明账期成功，应另用独立封账回执。

在独立 Python 环境，从仓库根目录运行：

```sh
python3 -m pip install --no-cache-dir -r labs/duckdb-freight-positional-join/requirements.txt
python3 -B labs/duckdb-freight-positional-join/verify.py -v
```

**2026-12-20 实测**：Debian 13 x86_64 / Python 3.12.16 / DuckDB 1.5.0；普通和优化模式各通过 2 个测试。读取真实临时 CSV：位置拼接得到东 2100、西 300，按键是东 1500、西 900，总额都 2400。核对同号跨账户及前导零；以一张重复票或不认识的票替换另一票时，即使仍是 3 行也拒绝；空金额拒绝，没有补零。

合成 CSV 和单进程读侧示例，不含真实承运账单、计费、输入版本证明、并发发布或会计落账。两边共同错漏也不能靠此检测。

参考：[DuckDB POSITIONAL JOIN](https://duckdb.org/docs/sql/query_syntax/from#positional-joins) · [v1.5.0 官方执行实现](https://github.com/duckdb/duckdb/blob/v1.5.0/src/execution/operator/join/physical_positional_join.cpp)。
