# ClickHouse FINAL 为什么仍会显示旧库存或已删除的商品？

**解决什么问题？** 商品 A 库存 7→2，商品 B 已删除，C 还有 3。同样的数据如果跨分片，把各片最新行加起来会得到 17 而不是 5。换表引擎本身不能同时修好身份键和写入路由。

**怎么用？** 查实际写往哪张本地表，再分别核对引擎、排序键、分片键、版本和删除语义。首次设计优先让同一业务行的所有版本同键同片。已经散片时，若底层仍保留可信源版本和删除记录，用全局对账验证当前结果；旧版本已被误删时回到权威源，不猜数据。

| 方案 | 适用条件 | 证据 |
| --- | --- | --- |
| 同稳定键、同片，分片本地选版本 | 能控制真正的写入路由、身份及版本；不能用来搬运以前散掉的行 | [真实两分片与可变键反例](../../labs/clickhouse-distributed-product-final/README.md) |
| 全局按身份和源版本核对，再滤删除 | 仍能读取两片及必要版本，源版本可比较；最高版本不同内容单列冲突 | [真实 Distributed 查询](../../labs/clickhouse-distributed-product-final/reconcile.sql)，17→5，删除前置会报 10；停掉一片则拒绝输出全量 |
| 普通表留存事件，物化视图写替换表 | 同片同版可能冲突，合并后仍需核对。为追溯多存一份输入 | [同片合并、异常隔离及更正重投](#retained-stock-evidence) |
| 分片或历史不完整，从权威源复核 | 缺分片、缺版本或已清理删除记录；需要同一水位，不直接改线上 | 设计边界，未实测在线重建或 DTS |

Linux x86_64 原生两片例程运行 `sh labs/clickhouse-distributed-product-final/verify.sh`。这里核对库存报表当前值。页面遇到旧库存消息请查[Redis 回源](stock-display-out-of-order.md)，历史订单统计请查[下单时类别](box-visit-sales-scope.md)。DTS 链路、业务字段及生产分片未验证。

<a id="retained-stock-evidence"></a>

## 同一 SKU 既在售又删除，为什么等一会儿库存冲突就查不到了？

**先确认输入有没有被替换。** 同一店铺、SKU 和源版本既有在售又有删除记录，即使库存值相同也属于冲突。两条记录在同一分片时，`ReplacingMergeTree` 物理合并可能只留下其中一条。此后再跨片查最大版本，也无法从剩下的行判断当时是否有争议。

**要事后复核，建议在入口保留原始事件。** 每片用普通 `MergeTree` 追加，物化视图把新输入写到供日常查询的替换表。对账时将下方 SQL 的 `FROM products_stable` 换为 `FROM products_history`，经 `Distributed` 读原始事件，按身份和源版本比较库存与删除标记，再选最高版本。[原始表和替换表](../../labs/clickhouse-distributed-product-final/local.sql) · [视图和分布式入口](../../labs/clickhouse-distributed-product-final/history.sql) · [状态判定 SQL](../../labs/clickhouse-distributed-product-final/reconcile.sql)。仅需要当前值且上游能保证同版同内容时，可省去这份历史的写入、存储和扫描成本。

在报表发布前，先确认来源齐全且水位一致。最高版同内容重放只计一次，内容不同记 `CONFLICT`，内容一致但删除标记既非 0 也非 1 时记 `INVALID`。两者都留待核对，不能填零或发布完整总数。向权威源确认后追加更高版本并重算。旧页或旧报表若需要重新发布，还要单独安排刷新。

2026-12-15 在 Mac ARM64 的本机 Docker 中，以两个 ClickHouse 22.8.21.38 实例验证。左片替换表从 8 行变成 4 行，原始表保留 8 行和两处冲突。已知 7 件时总数为空。更正批次重试、旧在售记录迟到后，已删除商品仍不计，两片合计 10 件。已有本地镜像时运行 `python3 -B labs/clickhouse-distributed-product-final/verify_container.py`。

[环境与输出](../../labs/clickhouse-distributed-product-final/README.md#retained-stock-evidence) · [两片启动入口](../../labs/clickhouse-distributed-product-final/verify_container.py) · [合并和报表断言](../../labs/clickhouse-distributed-product-final/verify_merge.py)。未验证实际采集端、线上水位、故障补写或历史迁移。若所有原始来源均已丢失，无法据此恢复被合并掉的明细。
