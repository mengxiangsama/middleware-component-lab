# ClickHouse 保留发货流水的最新申报金额

## 在项目中解决什么问题

发货金额会更正，原事件还可能重投或迟到。报表按当前值汇总时，每家门店的同一发货编号应只计一次，并保留最大业务版本。ClickHouse 的 `ReplacingMergeTree` 用排序键识别同一业务记录，用版本列决定保留哪条。查询需要马上得到当前金额时，可用 `FINAL` 按引擎规则合并结果。[ReplacingMergeTree](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/replacingmergetree)

## 怎么使用

1. 用门店和发货编号组成稳定的排序键。由业务端为每次更正提供版本号，同一版本重投时保持金额一致。如果上游不保证这一点，先做[同版冲突门禁](#amount-conflict-gate)。

   ```sql
   CREATE TABLE shipment_value (
       shop_id UInt16,
       shipment_no String,
       event_version UInt64,
       amount_cents UInt64
   ) ENGINE = ReplacingMergeTree(event_version)
   ORDER BY (shop_id, shipment_no);
   ```

2. 每次更正插入一行。实验先写入门店 101 运单第 2 版和它的重投，再写入迟到的第 1 版。门店 202 使用相同运单号，按自己的业务键保留。
3. 查询用于当前报表的记录或金额时，在表上使用 `FINAL`。在合并尚未完成的情况下，核对普通查询与当前状态查询的差异。[查询去重](https://clickhouse.com/docs/concepts/features/operations/update/replacing-merge-tree)

   ```sql
   SELECT shop_id, sum(amount_cents)
   FROM shipment_value FINAL
   GROUP BY shop_id
   ORDER BY shop_id;
   ```

## 怎么运行和验证

准备 Python 3.13 和能安装 [chDB 4.0.2](https://github.com/chdb-io/chdb/releases/tag/v4.0.2) 的环境。在仓库根目录执行。chDB 在 Python 进程内运行真实 ClickHouse 引擎，实验结束后删除临时数据目录。

```sh
env_dir=$(mktemp -d)
trap 'rm -rf -- "$env_dir"' EXIT
python3.13 -m venv "$env_dir"
"$env_dir/bin/python" -m pip install -r labs/clickhouse-versioned-shipments/requirements.txt
"$env_dir/bin/python" labs/clickhouse-versioned-shipments/verify.py
```

| 查法 | 预期结果 |
| --- | --- |
| 暂停后台合并后执行普通查询 | 4 行，合计 4,800 分 |
| 对同一张表使用 `FINAL` | 2 行，合计 2,300 分。门店 101 保留第 2 版 1,500 分，门店 202 保留 800 分 |
| 恢复合并并执行一次实验用 `OPTIMIZE ... FINAL` | 普通查询也变为 2 行、2,300 分 |

2026-12-03 在 macOS 26.5 ARM64、Python 3.13.7 和 chDB 4.0.2 中实测通过，内置 ClickHouse 引擎版本为 25.8.2.1。

## 更正跨分区时的对照

[验证脚本](verify.py)另建一张按 `reported_day` 分区的表，故意把同一运单的第 1 版和第 2 版写进两天。执行实验合并后，普通查询仍有 2 行、2,500 分。用 `FINAL` 并设置 `do_not_merge_across_partitions_select_final = 0`，跨分区只保留第 2 版 1,500 分。将该设置改为 `1` 后，每个分区内独立去重，查询又得到 2 行、2,500 分。

使用分区内的 `FINAL` 优化前，确认同一业务键的所有版本都按稳定字段分到同一个分区，例如采用首次发货日期。生产查询成本需用实际排序键、分区与数据量验证。[ClickHouse 的 `FINAL` 与分区](https://clickhouse.com/resources/engineering/clickhouse-optimize-table-final)

<a id="amount-conflict-gate"></a>

## 同一版发货金额不一致，先拦住出账

**解决什么问题？** 101 门店的同一运单第 2 版上报 1,500 分，又以第 2 版上报 1,700 分。202 门店刚好也有这个运单号，金额 800 分。正常重投只能算一次；101 门店的矛盾版本不能任选一条，也不能把 202 门店卷进来。零元有效单和已取消单金额都可能是 0，但不是同一种业务状态。

**怎么使用？** 在对账数据接入处保留追加写入的明细，使用 [MergeTree 明细与最新修订视图](amount-audit.sql)。源系统按门店＋运单号给修订号，每版都传完整金额和取消状态。先按业务键＋修订号数不同的业务内容，再取最大修订号。不能先用 `FINAL` 或只取 `argMax(金额, 修订号)` 回头查冲突，那时同版的不同内容可能已经只剩一份。

1. 对要对账的整批明细执行[出账门禁](amount-report.sql)，同一条 SQL 返回状态、冲突键和金额。最新版本只有同内容重投时保留一个值；任一键最新版本冲突，整批 `total_cents` 为 NULL。完整金额经 `READY` 才能使用，`confirmed_active` 在冲突时只是无争议的有效单数，不是整批单数。无输入返回 `NO_INPUT`，不能当零单。
2. 根据门店、运单号与修订号查原始明细。由业务源核准后发严格更高的完整修订，再执行门禁；保留旧冲突供审计。历史版本冲突不会阻止已核准新版本的“当前值”报告。如果业务要求历史每版都一致，另查所有修订，不能只看本门禁。
3. 示例表就是一个合成批次。接入真实报表时先固定批次并按独立清单核对已到齐，再使用门禁。不要按更正上报日先过滤行，否则可能漏掉最新版本。导出与正式发布要绑定同一经核对的批次；本例不负责这两步。

Linux x86_64 准备 Python 3、curl、tar 和 sha512sum，在仓库根运行：

```sh
sh labs/clickhouse-versioned-shipments/verify-amount.sh
```

[实际断言](verify_amount.py)：ClickHouse Server 22.8.5.29，正常重投后 2,300 分；最高版本出现 1,500/1,700 分及“有效零元/取消”两种冲突后，金额不出账；相同数据的 `ReplacingMergeTree` 合并后仅剩一个版本内容，追加表合并后仍检出两条冲突键；补经核准的新版本后为 2,400 分，旧冲突仍可查。同机单节点、合成运单，不含 CDC、分布式查询、输入完整性及 BI 发布。

参考 [ReplacingMergeTree](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/replacingmergetree) 和 [uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact)。

<a id="tracking-clear"></a>

## 当前运单号已经撤销，导出不能回填旧单号

**这个组件在项目中解决什么问题？** 门店 7 的发货单先绑定 `000042`，随后业务撤销运单号，新发货单状态为 CLEARED，单号显式 NULL。分别用 `argMax(status, revision)` 与 `argMax(tracking, revision)` 会拼出「已撤销却仍有旧号」：Nullable 单号参数为 NULL 的行会被标量聚合跳过。

**怎么使用？** 已用 ClickHouse 做发货当前视图时，按门店和发货单稳定标识保存全量修订。运单号为字符串，保留前导零。源端用状态区分「未分配」「明确撤销」「已绑定」，只有完整快照才可直接聚合；若源事件只修改部分字段，须先根据原值和字段存在性归并，不能把字段省略当撤销。

1. 在追加明细中按业务键与 revision 用 `uniqExact(tuple(status, tracking))` 核对同版内容。最新同版冲突时标为 CONFLICT，不输出运单号。运单发出前由业务入口暂停这票，或按业务要求挡住整批，**不要**把隐去的单号当作正常未分配或正常撤销。
2. 使用[查询](current-tracking.sql)从同一个最新非空 Tuple 取状态与单号。Tuple 内的 nullable 单号保持 NULL；同版内容一致才用该行，旧版本不会补回旧号。22.8 查询中用 `latest_revision` 给聚合结果换名，避免覆盖输入 revision。
3. 列表和导出在返回时保留状态，不把 NULL 渲染成旧值。真实批量交付需要另做候选完整性、数据版本固定与发布门禁。若仅在事务数据库中查询单条最新发货记录，优先读权威行，不必新增分析库。

Linux x86_64、Python 3、curl、tar、sha512sum，从仓库根运行：

```sh
sh labs/clickhouse-versioned-shipments/verify-tracking.sh
```

[断言](verify_tracking.py)在 Debian 13.7 x86_64、CPython 3.12.16、ClickHouse Server 22.8.5.29 实际通过。门店 7 清掉 `000042`，门店 8 同号不受影响仍为 `000099`；未分配保留独立状态。确切重投不改变结果，最新同版冲突只标状态，不暴露号码。业务准备好更高修订后显示 `000088`，原冲突仍可查。未验证 CDC、真实运单外部接口、分布式聚合或 XLSX 生成。

参考：[argMax 与 NULL](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax) · [uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact)。
