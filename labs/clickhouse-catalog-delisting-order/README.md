# ClickHouse：先选商品最新版本，再过滤下架

## 解决什么问题，怎么使用

门店 1 的商品 A 在版本 3 下架，旧版本 2 却迟到。如果先过滤「在售」，下架行会消失，旧价 189 元可能重新进入列表。应先按门店与 SKU 选出最大版本，再判断这个版本是否在售。门店 2 即使有同名 SKU，也必须独立处理。

准备 Python 3.12、pip 和可安装 chDB 二进制 wheel 的 Linux x86_64 环境。在仓库根目录运行：

```sh
sh labs/clickhouse-catalog-delisting-order/verify.sh
```

脚本临时安装 chDB 4.5.1 和固定的 chdb-core 26.11.1，由其运行真实 ClickHouse 引擎。只读写临时数据库，结束删除，不用 Docker 或线上 ClickHouse。

## 接入步骤

1. `ReplacingMergeTree(rev) ORDER BY (shop, sku)` 的排序键是稳定业务标识，不把价格、在售状态、版本或可变时间加进排序键。由上游提供可比较、不会冲突的版本；同版本重投必须保有相同内容。下架写入更高版本（`listed=0`），不能提前把它从查询输入移除。
2. 查询当前在售列表时，用 `FINAL` 先确定要保留的版本，再在 `WHERE` 判断最新行；本例明确关闭自动移动到 PREWHERE 的优化以控制顺序：

   ```sql
   SELECT shop, sku, rev, cents
   FROM catalog FINAL
   WHERE listed = 1
   ORDER BY shop, sku
   SETTINGS optimize_move_to_prewhere = 0;
   ```

3. 不把可变状态写成显式 `PREWHERE listed=1`。本机真实反例在 FINAL 前过滤掉下架行，导致旧版本复活。另一个可读的写法是先按键 `argMax(tuple(rev,cents,listed), rev)` 保留一整行内容，再以外层 WHERE 过滤；版本相同时要提前解决业务冲突，不能指望任意一条胜出。稳定门店等条件的裁剪与可变状态过滤要分开。
4. 重新上架要有明确的新版本，并使用该版本的价格。这里的「下架」是业务状态更新，不是 ClickHouse 物理删除；不执行生产合并、删除或全局会话设置。

## 如何核对

| 输入 | 实际结果 |
| --- | --- |
| 门店 1 商品 A 的 v3 下架、v2 在售迟到 | 先选最新：只显示 B；显式提前过滤：错误出现 A/v2，18900 分 |
| 门店 2 的同名 A 始终在售 | 正确保持独立，不受门店 1 下架影响 |
| 门店 1 追加 A/v4，21900 分 | FINAL 后过滤与 tuple argMax 都显示新的 A |

暂停合并只是为了让这三条版本在测试里同时存在。验证范围是 chDB 中的 26.11.1.1 引擎，不推断其他 ClickHouse 版本的优化或生产执行计划；不存在性和未采集也不是一个口径。

[ClickHouse PREWHERE](https://clickhouse.com/docs/reference/statements/select/prewhere) · [ReplacingMergeTree](https://clickhouse.com/docs/en/engines/table-engines/mergetree-family/replacingmergetree) · [argMax](https://clickhouse.com/docs/en/sql-reference/aggregate-functions/reference/argmax) · [chDB 官方仓库](https://github.com/chdb-io/chdb)
