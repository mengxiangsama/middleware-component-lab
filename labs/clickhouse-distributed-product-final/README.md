# ClickHouse：库存改过、商品删了，为什么 FINAL 还有旧行？

**解决什么问题？** A 库存从 7 变 2，B 原有 5 后来删除，C 还有 3。应统计 5 件。如果排序键包含库存，A 的两个版本在同一分片里也不算同一个键；就算排序键修对，旧行与新行分在不同分片，各分片 `FINAL` 后加总仍可能得到 17 件。

**怎么用？** 先分别检查本地引擎、完整 `ORDER BY` 和实际写入路由。若要让分片内替换成立，同一业务行必须使用同一个稳定排序键和固定分片路由。已经散到各片的历史行不能靠改入口表达式搬家；在版本和删除记录都还可读时，可先全局核对，再决定是否重建。

## 接入步骤

1. **找到实际落表。** 从读写入口和各分片的 `SHOW CREATE TABLE` 对照实际引擎、排序键、分片数和写入客户端的目标。普通 `MergeTree` 不提供这种版本替换；在本例 22.8 对普通表执行 `SELECT ... FINAL` 报错。仅看到 Distributed 用 `rand()` 不能证明 DTS 等采集端经过它，直写本地表会绕过 Distributed 的路由。
2. **让同一行认同一个键。** [本地表 DDL](local.sql) 使用 `ReplacingMergeTree(event_version) ORDER BY (shop_id,sku_id)`，库存、名称、价格、版本、删除标记都不要放进稳定标识；实际业务如果按仓库分别存库存，仓库号应纳入完整身份。本例的删除记录是独立字段 `deleted=1`，由应用在选完最新版本后检查，不假定是实际 DTS 某个字段，也不依赖新版引擎的删除参数。
3. **让未来写入落到固定分片。** 两个权重相同的实验分片用 `Distributed('fixture','default','product_local',sku_id)`；正式系统可对完整稳定身份做稳定映射或哈希，且要核实采集端真的走它。确认相同 SKU 的后续版本同片，再用分片本地查询检查；分片数量或权重变化、历史版本迁移都是独立工作。例程用显式本地写入构造已散片的历史，不靠随机路由碰运气。
4. **历史尚有完整来源时先做全局对账。** [对账 SQL](reconcile.sql) 从原始可读版本而不是剔除删除的当前视图读两片，在 `(shop_id,sku_id,event_version)` 先核对行内容，再按稳定键取最大源版本。只用确认是同一行的库存和删除状态；来源版本并列且内容不同标 `CONFLICT`（待核对），不能靠 `argMax` 随意取一个。相同版本相同字段的重复件不再计数。本例只用库存和删除两列，正式对账纳入所有决定业务结果的字段。不要把跨片聚合改回各片先求和，不要跳过不可达分片。
5. **把已知合计与待核对分开。** 最后按状态只合计 LIVE；有冲突或读取范围不完整时，不对外标成准确完整库存。若本地合并或清理已删掉必要的版本/删除记录，对账 SQL 找不回；用权威 MySQL 源或完整回放来源按同一水位重对。不要用报表结果替代交易库存扣减。

## 运行与核对

```sh
sh labs/clickhouse-distributed-product-final/verify.sh
```

需要 Linux x86_64、Python 3、curl、tar、sha512sum。脚本校验官方 ClickHouse 22.8.5.29 发行包，起两个回环实例（两分片、各一个实例）；不需要 Docker 或 Keeper。2026-12-11 托管 Debian 13 Linux x86_64 / Python 3.12.16 实测。[分片配置与断言](verify_shards.py)。

| 实测 | 结果 |
| --- | --- |
| 同片，A 从 7 变 2 | `ORDER BY` 含库存时 `FINAL` 仍有两行合计 9；稳定键只留 2。 |
| A（7→2）和 B（5→删除）跨片，C=3 | 各分片本地 `FINAL` 后过滤为 17；先全局去掉删除再取最新误算 10；先全局比版本再滤删除，A=2、B 不计、C=3，合计 5。 |
| 改用稳定入口写一个新的 SKU | 两个版本进入同一片，最新库存为 4；原先散片的库存仍需要对账。 |
| 最新版本重复或冲突 | C 同内容重投仍只计 3；D 的最高版本同时出现 5 和 6，单列待核对，不填 0。 |
| 停掉一个实验分片 | 对账拒绝给出全量结果；为了对照若开启跳过不可达分片，会误显示 21 且不再发现 D 的冲突。 |

[ReplacingMergeTree](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/replacingmergetree) · [Distributed 写入路由](https://clickhouse.com/docs/reference/engines/table-engines/special/distributed#writing-data) · [argMax 并列限制](https://clickhouse.com/docs/reference/functions/aggregate-functions/argmax) · [22.8.5.29 发行版](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)。

**验证边界：** 真实两进程、合成记录与单副本，不连接 DTS、真实 MySQL、看板或集群；没验证分片不可用的恢复、复制、分区迁移、生产性能、在线重建或已经丢失的历史。与[单节点下架对照](../clickhouse-catalog-delisting-order/README.md)是独立试验。
