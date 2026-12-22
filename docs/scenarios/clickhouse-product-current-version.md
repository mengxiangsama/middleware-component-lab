# ClickHouse FINAL 为什么仍会显示旧库存或已删除的商品？

**解决什么问题？** 商品 A 库存 7→2，商品 B 已删除，C 还有 3。同样的数据如果跨分片，把各片最新行加起来会得到 17 而不是 5。换表引擎本身不能同时修好身份键和写入路由。

**怎么用？** 查实际写往哪张本地表，再分别核对引擎、排序键、分片键、版本和删除语义。首次设计优先让同一业务行的所有版本同键同片。已经散片时，若底层仍保留可信源版本和删除记录，用全局对账验证当前结果；旧版本已被误删时回到权威源，不猜数据。

| 方案 | 适用条件 | 证据 |
| --- | --- | --- |
| 同稳定键、同片，分片本地选版本 | 能控制真正的写入路由、身份及版本；不能用来搬运以前散掉的行 | [真实两分片与可变键反例](../../labs/clickhouse-distributed-product-final/README.md) |
| 全局按身份和源版本核对，再滤删除 | 仍能读取两片及必要版本，源版本可比较；最高版本不同内容单列冲突 | [真实 Distributed 查询](../../labs/clickhouse-distributed-product-final/reconcile.sql)，17→5，删除前置会报 10；停掉一片则拒绝输出全量 |
| 普通表留存事件，物化视图写替换表 | 同片同版可能冲突，合并后仍需核对。为追溯多存一份输入 | [同片合并、异常隔离及更正重投](#retained-stock-evidence) |
| 原始事件已入库，物化视图的目标表漏写 | 能暂停写入和发布、原始事件齐全、只补当前值。按片核对可以找到被另一片掩盖的缺口 | [两片补写及部分失败重试](#projection-repair) |
| 两片在线，报表受限账号查询成功却漏商品 | 发布时超限抛错，按独立清单核对身份和最高版本。清单和查询须同一截止点 | [资源限制、版本清单与重新发布](#report-limits) |
| 分片或历史不完整，从权威源复核 | 缺分片、缺版本或已清理删除记录；需要同一水位，不直接改线上 | 设计边界，未实测在线重建或 DTS |

Linux x86_64 原生两片例程运行 `sh labs/clickhouse-distributed-product-final/verify.sh`。这里核对库存报表当前值。页面遇到旧库存消息请查[Redis 回源](stock-display-out-of-order.md)，历史订单统计请查[下单时类别](box-visit-sales-scope.md)。DTS 链路、业务字段及生产分片未验证。

<a id="retained-stock-evidence"></a>

## 同一 SKU 既在售又删除，为什么等一会儿库存冲突就查不到了？

**先确认输入有没有被替换。** 同一店铺、SKU 和源版本既有在售又有删除记录，即使库存值相同也属于冲突。两条记录在同一分片时，`ReplacingMergeTree` 物理合并可能只留下其中一条。此后再跨片查最大版本，也无法从剩下的行判断当时是否有争议。

**要事后复核，建议在入口保留原始事件。** 每片用普通 `MergeTree` 追加，物化视图把新输入写到供日常查询的替换表。对账时将下方 SQL 的 `FROM products_stable` 换为 `FROM products_history`，经 `Distributed` 读原始事件，按身份和源版本比较库存与删除标记，再选最高版本。[原始表和替换表](../../labs/clickhouse-distributed-product-final/local.sql) · [视图和分布式入口](../../labs/clickhouse-distributed-product-final/history.sql) · [状态判定 SQL](../../labs/clickhouse-distributed-product-final/reconcile.sql)。仅需要当前值且上游能保证同版同内容时，可省去这份历史的写入、存储和扫描成本。

在报表发布前，先确认来源齐全且水位一致。最高版同内容重放只计一次，内容不同记 `CONFLICT`，内容一致但删除标记既非 0 也非 1 时记 `INVALID`。两者都留待核对，不能填零或发布完整总数。向权威源确认后追加更高版本并重算。旧页或旧报表若需要重新发布，还要单独安排刷新。

2026-12-15 在 Mac ARM64 的本机 Docker 中，以两个 ClickHouse 22.8.21.38 实例验证。左片替换表从 8 行变成 4 行，原始表保留 8 行和两处冲突。已知 7 件时总数为空。更正批次重试、旧在售记录迟到后，已删除商品仍不计，两片合计 10 件。已有本地镜像时运行 `python3 -B labs/clickhouse-distributed-product-final/verify_container.py`。

[环境与输出](../../labs/clickhouse-distributed-product-final/README.md#retained-stock-evidence) · [两片启动入口](../../labs/clickhouse-distributed-product-final/verify_container.py) · [合并和报表断言](../../labs/clickhouse-distributed-product-final/verify_merge.py)。该次未验证实际采集端、线上水位、故障补写或历史迁移。若所有原始来源均已丢失，无法据此恢复被合并掉的明细。

<a id="projection-repair"></a>

## 库存写入报错，原始表已有商品，报表为何仍显示旧数？

**解决什么问题？** 物化视图的目标表写入失败后，原始表可能已经保留本批事件。只修好视图不会自动重放这些事件。只补好其中一片后，即使库存合计相等，也可能有商品漏报。

**建议怎么使用？** 如果只需核对当前报表，原始事件齐全时可以先走[全局按版本对账](#retained-stock-evidence)，代价是每次读历史。还需恢复日常查询时，先暂停相关写入和发布，核实分片与截止水位。由单个修复者对比每片每个 SKU 的最新版本、数量与删除标记，只在原片补写缺失或落后的当前行。另一片写失败时保留已写内容，排除错误后重查差异。发现冲突、目标超前或来源不全时停止，回到权威源核实。缺原始证据时不能据替换表反推。

[逐片查询](../../labs/clickhouse-distributed-product-final/latest_local.sql) · [补写及复核](../../labs/clickhouse-distributed-product-final/projection_repair.py) · [故障断言](../../labs/clickhouse-distributed-product-final/verify_repair.py) · [两片入口](../../labs/clickhouse-distributed-product-final/verify_container.py) · [依赖、接入和证据](../../labs/clickhouse-distributed-product-final/README.md#projection-repair)

在仓库根运行 `python3 -B labs/clickhouse-distributed-product-final/verify_container.py --repair`。2026-12-18，Mac arm64、本机 Docker、ClickHouse 22.8.21.38 两个单副本分片。写入报错后，原始表和目标表算出的库存分别为 16 和 24。只补左片后两边都是 16，右片仍有两处差异。重试只补右片两行，再跑两片均补零行。未验证在线并发修复、跨片事务、DTS 或副本故障切换。

<a id="report-limits"></a>
## 两个分片都在线，库存报表为什么少了商品还没报警？

**解决什么业务问题？** 店铺有 65 个 SKU，合计应为 71 件。报表账号允许分组超限后忽略新键，旧查询成功返回 17 个 SKU、23 件，没有一行标记冲突。只监控分片连通和冲突数会漏掉这次少报。

**建议怎么使用？** 先确认报表要求的是准确全量还是探索性估算。正式发布时采用[超限直接失败的全局查询](../../labs/clickhouse-distributed-product-final/reconcile.sql)，在发布前再用[独立清单校验](../../labs/clickhouse-distributed-product-final/publication.py)。保留账号的资源上限。代价是资源不足时晚出报表，且要额外维护同一批次的版本清单。

- 按店铺、SKU 及最高源版本逐项比对。真零商品与已删除行都要有记录。即使总数没变或刚好都是 65 项，缺键或旧版本也应拦截。清单不能从同一次受限查询复制。
- 同版内容也要检查。默认从原始事件查，发现同版在售与删除冲突时停发。替换表已合并掉的冲突无法靠版本清单恢复。目标表写入失败、实收数量不全时，另查[逐片修复](#projection-repair)。
- 读取或分组触发 158、排序或结果行数触发 396 时，本例保留第 1 批的 64 件。先核对具体设置、分片和水位，调整到足够且有界的预算，再从头重算。第 2 批完整读取为 71 件，再次读取也是 71。真实看板展示旧版要标注时间。

在仓库根目录运行 `python3 -B labs/clickhouse-distributed-product-final/verify_container.py --limits`。需 Python 3.9+、本机 Docker 和已有 22.8 镜像。[运行入口](../../labs/clickhouse-distributed-product-final/verify_container.py) · [逐项断言](../../labs/clickhouse-distributed-product-final/verify_limits.py) · [配置、输出与官方资料](../../labs/clickhouse-distributed-product-final/README.md#report-limits)。

2026-12-22，macOS 26.5 arm64、Python 3.13.7、本机 Docker Desktop 27.3.1，两个 ClickHouse 22.8.21.38 实例。原始表与替换表各验五种超限。反例所漏行数随块和处理顺序变化。清单为独立合成输入，接收表为实验用 Memory 表。未验证真实 DTS 到齐、线上并发发布、超时触发或持久回执。

<a id="segmented-watermark"></a>

## 全量对账拆成多段后，为什么出现旧报表和新报表都没有的库存数？

**解决什么业务问题？** 每段都成功但查询时点不同，两段相加会拼出一份不存在的已发布库存。本例旧版 12 件、新版 11 件，按实时当前值分段却算出 16 件。

**建议怎么使用？** 先固定上游批准的批次和独立清单，每段从原始历史读取同一个截止点，再跨片比较各 SKU 的最高版本，最后一次性发布。未到齐、同版内容冲突或任一段失败时保留旧版。不把运行中看见的最大序号当已封账，也不从只留最新行的表回算旧版。 [接入与运行](../../labs/clickhouse-distributed-product-final/README.md#segmented-watermark) · [真实两片验证](../../labs/clickhouse-distributed-product-final/verify_watermark.py) · [运行入口](../../labs/clickhouse-distributed-product-final/verify-watermark.sh)。未验证实际 DTS、跨片原子快照或持久发布。
