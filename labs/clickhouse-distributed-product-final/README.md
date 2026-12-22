# ClickHouse：库存改过、商品删了，为什么 FINAL 还有旧行？

**解决什么问题？** A 库存从 7 变 2，B 原有 5 后来删除，C 还有 3。应统计 5 件。如果排序键包含库存，A 的两个版本在同一分片里也不算同一个键；就算排序键修对，旧行与新行分在不同分片，各分片 `FINAL` 后加总仍可能得到 17 件。

**怎么用？** 先分别检查本地引擎、完整 `ORDER BY` 和实际写入路由。若要让分片内替换成立，同一业务行必须使用同一个稳定排序键和固定分片路由。已经散到各片的历史行不能靠改入口表达式搬家；在版本和删除记录都还可读时，可先全局核对，再决定是否重建。

## 接入步骤

1. **找到实际落表。** 从读写入口和各分片的 `SHOW CREATE TABLE` 对照实际引擎、排序键、分片数和写入客户端的目标。普通 `MergeTree` 不提供这种版本替换；在本例 22.8 对普通表执行 `SELECT ... FINAL` 报错。仅看到 Distributed 用 `rand()` 不能证明 DTS 等采集端经过它，直写本地表会绕过 Distributed 的路由。
2. **让同一行认同一个键。** [本地表 DDL](local.sql) 使用 `ReplacingMergeTree(event_version) ORDER BY (shop_id,sku_id)`，库存、名称、价格、版本、删除标记都不要放进稳定标识；实际业务如果按仓库分别存库存，仓库号应纳入完整身份。本例的删除记录是独立字段 `deleted=1`，由应用在选完最新版本后检查，不假定是实际 DTS 某个字段，也不依赖新版引擎的删除参数。
3. **让未来写入落到固定分片。** 两个权重相同的实验分片用 `Distributed('fixture','default','product_local',sku_id)`；正式系统可对完整稳定身份做稳定映射或哈希，且要核实采集端真的走它。确认相同 SKU 的后续版本同片，再用分片本地查询检查；分片数量或权重变化、历史版本迁移都是独立工作。例程用显式本地写入构造已散片的历史，不靠随机路由碰运气。
4. **历史尚有完整来源时先做全局对账。** [对账 SQL](reconcile.sql) 默认读取两片替换表中仍可见的版本。原例暂停了合并，同片同版冲突需要[保留输入再对账](#retained-stock-evidence)。不要预先筛掉删除行，在 `(shop_id,sku_id,event_version)` 先核对行内容，再按稳定键取最大源版本。只用确认是同一行的库存和删除状态；来源版本并列且内容不同标 `CONFLICT`（待核对），不能靠 `argMax` 随意取一个。相同版本相同字段的重复件不再计数。本例只用库存和删除两列，正式对账纳入所有决定业务结果的字段。不要把跨片聚合改回各片先求和，不要跳过不可达分片。
5. **把已知合计与待核对分开。** 最后按状态只合计 LIVE；有冲突、删除标记非法或读取范围不完整时，不对外标成准确完整库存。若本地合并或清理已删掉必要的版本/删除记录，对账 SQL 找不回；用权威 MySQL 源或完整回放来源按同一水位重对。不要用报表结果替代交易库存扣减。分片在线且没有争议时也要检查[查询超限与清单是否完整](#report-limits)。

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

<a id="retained-stock-evidence"></a>

## 同一分片发生同版冲突，物理合并后还能复核吗？

**问题**　某店 SKU 501 的源版本 7 有两种说法，库存都是 11，一条在售，一条已删除。SKU 502 同一版的库存分别为 4 和 6。即使不写 `SELECT FINAL`，后台合并后，替换表也可能每个键只剩一条记录。此时仅扫描替换表会漏报两处冲突。

**建议**　若业务需要追责或阻止有争议的库存进入报表，先保存可对账的输入，再派生当前表。已能从权威系统按相同水位完整回放时，可以复用它。若上游能确保同一业务键、同一版本绝无不同内容，只查当前值可沿用同键同片的替换表。保留原始事件会增加写放大、存储和对账扫描成本。

### 接口与接入顺序

1. 每个分片用[本地表定义](local.sql)中的 `plain_local` 保存原始事件，`product_local` 供当前值查询。只取所需的建表语句。停止合并、强制合并和构造错误键都是隔离实验操作，不要作为线上修复命令。
2. 首次写入前，在每片创建 [history.sql](history.sql) 第一条语句中的物化视图，把新插入块同步写到替换表。协调节点再执行第二条，建立 `products_history`。采集入口改为写这个分布式表或按固定路由写各片 `plain_local`。仍直写 `product_local` 会绕过留存。既有记录需从可信来源另行回填和核对，建视图不会找回旧版本。
3. 报表端复用 [reconcile.sql](reconcile.sql)，把 `FROM products_stable` 换为 `FROM products_history`，按授权范围绑定 `shop_id`。见 [reconcile(history=True)](verify_shards.py)。同版比较完整的 `(stock, deleted)`，只需保留两种不同取值就能判定存在争议。先按版本分组，再选最高版本。最高版有两种内容记 `CONFLICT`，只有一种但删除标记非法记 `INVALID`，删除为 1 时不计库存。原查询会把标记 2 返回为 `LIVE` 且库存为空，下游需识别新增的 `INVALID`。
4. 发布服务先确认所有分片读取成功、输入齐全且截止水位一致，再调用 [report_stock](verify_merge.py) 取得已知件数、可发布总数和待核对 SKU。存在争议或非法记录时只显示已知数量，完整总数返回 `None`。不能仅凭空查询或缺失数据认定库存为零。例程使用已知的合成输入，没有自动验证采集完整性。
5. 冲突时回查权威源，确认后追加更高版本。更正批次重复到达时，按同一版本相同内容计一次，迟到的较低版本不能覆盖更正。若提交结果不明，先核对各片原始数据和替换表，再按相同源标识补齐。下方合并实验只验证成功写入后的重投与乱序。视图失败见[按片补写](#projection-repair)。两项实验都不保证跨表或跨片原子性。

### 复现和核对

需要 Python 3.9+、本机 Docker Unix socket 和已有的 `clickhouse/clickhouse-server:22.8` 镜像。仓库根目录执行以下命令。

```sh
python3 -B labs/clickhouse-distributed-product-final/verify_container.py
```

[容器入口](verify_container.py)复用[本地镜像运行器](../clickhouse-visit-pv-uv/verify_docker.py)，按镜像 ID 创建独立容器，无外部网络、不发布端口，数据和日志放在临时文件系统。两个不同服务进程在容器回环地址组成两个单副本分片，先回归可变键、跨片旧库存、同键路由与重投，再运行[物理合并对照](verify_merge.py)。退出码应为 0，并打印本次容器的移除记录。

2026-12-15，macOS 26.5 arm64、Docker Desktop 27.3.1、Linux arm64 容器、CPython 3.13.7、ClickHouse Server 22.8.21.38。此前的 22.8.5.29 Linux 原生停片测试独立保留，本次没有复测停片。

```text
PASS before merge: delete tie=CONFLICT, stock tie=CONFLICT, deleted=2 INVALID, known stock=7, total=NULL
PASS after merge: left projection 8 -> 4, history 8 -> 8, conflicts 2 -> 0 vs 2 -> 2
PASS correction replay + late v7: SKU 501 DELETED, 502=2, 503=3, 504=1, 505=4, total=10, old variants=2
```

| 核对位置 | 观察到的结果 |
| --- | --- |
| 合并前 | 店铺 8 的 501、502 冲突，504 的删除标记 2 非法。503 的重复记录只计 3，另一片 505 计 4。已知 7，完整总数为空。其他店同 SKU 不串入。 |
| 左片物理合并后 | 两张表分别执行实验用 `OPTIMIZE TABLE … FINAL`，检查 `system.parts` 中各表只有一个活跃数据片段且 `level > 0`。直接查左片店铺 8 的物理行，替换表 8 → 4，普通表 8 → 8。替换表丢掉两处争议，不依赖具体哪个值胜出。 |
| 更正与迟到重放 | 通过分布式入口两次写入相同更正，随后往另一片重放 501 的旧在售记录。501 仍按版本 8 删除，502、503、504、505 合计 10。原始表仍能查到 501 版本 7 的两种内容。 |

[22.8 替换规则](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/engines/table-engines/mergetree-family/replacingmergetree.md) · [物化视图](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/statements/create/view.md) · [groupUniqArray](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/aggregate-functions/reference/groupuniqarray.md) · [数据片段](https://clickhouse.com/docs/operations/system-tables/parts) · [返回场景](../../docs/scenarios/clickhouse-product-current-version.md#retained-stock-evidence)

<a id="projection-repair"></a>

## 商品库存视图写失败，重试时怎样只补漏掉的版本？

**解决什么问题？** 库存更新、下架和新品一起写入，客户端收到异常。此时原始表可能已有全部或部分数据，日常查询的替换表仍是旧数。希望在恢复查询前核清每个商品，重试时保留已完成的工作。

**建议怎么使用？** 只查一次报表，可以用 [reconcile(history=True)](verify_shards.py) 将[版本查询](reconcile.sql)的来源换成 `products_history`，对留存事件选最新版本并核对争议。需要恢复本例的一对一物化视图目标表时，在停写窗口内逐片补当前值，避免往原始表重复投递。缺历史、依赖聚合增量或多表关联时不能照用此法，需要另行核实输入和重建方式。

### 接入到报表发布之前

1. 暂停该店铺的写入、重放、清理和发布，等在途写入结束。确认只有一个修复者，两个单副本分片与协调节点配置一致，原始表在同一截止点输入齐全。按权威批次核实，不要把收到异常当成全批失败。两台服务 UUID 不同只能排除重复连接同一实例。脚本不负责停写、校验上游水位或加分布式锁。
2. 用[逐片 SQL](latest_local.sql)读每片的 `plain_local` 和 `product_local`，无需先做 `FINAL`。用店铺和 SKU 定位商品，先对每个源版本保留至多两种不同的 `(stock, deleted)`，再取最高版。重复的相同行只算一种。删除行也要保留库存原值，报表展示层的空值不能用来回写。
3. 调用 [audit](projection_repair.py) 检查两片，再排除目标写入故障。出现本片最高版本冲突、非法标记、跨片源最高版冲突、目标无本片来源、目标超前或同版内容不符时，在首笔写入前停止。核实原始凭证和写入路由，不能自行抬高版本。此检查只覆盖当前仍可读的每片最高版，已经被合并抹去的目标争议或更早版本不在范围内。
4. 调用同一模块的 `repair` 重查两片，只向原片的 `product_local` 直接插入缺失或低版的最新原始行。对照[表结构](local.sql)和[视图定义](history.sql)，该路径只用于修复。异常或回执丢失时继续暂停发布，查明原因后从头再审，不复用旧清单。没有跨片回滚。成功返回前重新检查两片最新输入、差异及两条 [Distributed 对账查询](verify_shards.py) 的逐项结果，再确认新写入能正常传播。外部发布流程还需单独恢复。

在实验目录的 Python 模块中，`left` 为协调节点兼第一片，`right` 为第二片。使用[现有查询封装](verify_container.py)的 `query(sql, format=None, params=None)` 接口，关闭 64 位整数 JSON 引号。调用时用已经授权的整数店铺号。每片每表限 500 个 SKU，限制返回键数和补写量，历史扫描、分组和排序成本仍随数据量增长。两片原始输入都为空时先核查范围。

```python
from projection_repair import audit, repair

plan = audit(left, right, shop_id=21)
print(tuple(map(len, plan.missing)))
# 确认故障解除、停写条件仍成立后再执行
print(repair(left, right, shop_id=21))
```

### 运行与核对

在仓库根执行以下命令。依赖 Python 3.9+、本机 Docker Unix socket 和已有镜像 `clickhouse/clickhouse-server:22.8`。沿用本页的双实例回环配置，无宿主机端口。只在隔离容器内给目标表临时加约束制造异常。不要在线上执行故障注入、停合并或强制合并语句。

```sh
python3 -B labs/clickhouse-distributed-product-final/verify_container.py --repair
```

2026-12-18 北京时间，macOS 26.5 arm64、CPython 3.13.7、Docker Desktop 27.3.1、Linux arm64、ClickHouse Server 22.8.21.38。先回归原跨片与合并实验，再核对[故障与恢复断言](verify_repair.py)。应退出 0，以下输出之后还有容器移除记录。

```text
PASS view error 469: history rows=6/4, target rows=2/2, stock=16 vs 24, gaps=3/2
PASS second shard failed: both totals=16 but SKU 104 stale and 106 absent, gaps=0/2
PASS retry=0/2, repeat=0/0, deleted SKU 102 retains stock field 9, history unchanged
PASS new event through restored view: stock=17 on both paths
PASS global rows match but local gap detected and repaired=1/0
PASS preflight blocked 7 shops before first write: ties, invalid, ahead, mismatch, orphan
PASS duplicate server, empty source and 501 keys rejected
PASS after physical merge: rows 5/5 -> 3/3, retry=0/0, stock=17, deletion preserved
```

- 店铺 21 原有 24 件。两片目标约束都报 469，原始表仍有本批事件，按最新版本计 16 件。左片的新品 103 在原始表重复两次，只补一行。102 下架，保留原始库存字段 9，合计不计这 9 件。
- 先让左片恢复，右片写入仍失败。右片 104 实为 1 件却显示 7 件，漏掉的 106 恰好有 6 件，两处差错在总数中相抵。第二次只补右片，第三次零写入。检查原始行未变、其他店同 SKU 不受影响。随后新版本经视图正常写入，合计 17 件。目标表物理合并后两片各从 5 行变为 3 行，再次运行无差异。
- 店铺 40 的同一条记录在另一片也存在，全局逐项一致仍掩盖本地缺行。店铺 41 至 47 分别验证跨片冲突、源冲突、非法标记、目标超前、同版删除行原值不同、孤立目标、目标冲突。第二片有问题时第一片均未补写。
- 仅验证上述单写者、受控输入与错误类型。未验证实时采集、复制、在线并发补写、业务权限或跨片事务。若输入水位或拓扑不可信，先停止发布并核对源数据。

[物化视图写入机制](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/statements/create/view.md) · [约束语法](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/statements/alter/constraint.md) · [写入链实现](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/src/Processors/Transforms/buildPushingToViewsChain.cpp) · [返回业务场景](../../docs/scenarios/clickhouse-product-current-version.md#projection-repair)

<a id="report-limits"></a>
## 两片都在线，库存从 71 件少算成 23 件，为什么没报错？

**解决什么业务问题？** 报表账号为控制资源给分组数设了上限，还允许超限后只聚合一部分键。两片数据都齐全，查询返回成功，没有任何冲突行，仍可能漏掉商品。下游只对返回的行求和，看不到根本没返回的 SKU。

**建议怎么用？** 对外发布准确库存时，在[全局对账 SQL](reconcile.sql)中指定超限抛错，并在发布前与独立、同一截止时点的 SKU 版本清单比对。查错或试算可以看部分数据，不能把试算当作完整报表。若问题出在物化视图漏写，先查[逐片修复](#projection-repair)。若同版冲突已被合并掩盖，先查[原始事件](#retained-stock-evidence)。

### 从配置到发布

1. 冻结店铺本批输入。由权威来源给出 `(shop_id, sku_id, highest_event_version)` 列表，包含售罄商品和删除记录。同一 SKU 只能有一项。不能从本次受限查询再生成一份清单自证完整。仅有件数或行数同样不够。
2. 原始事件经本地 `MergeTree` 留存，物化视图派生 `ReplacingMergeTree`。协调端用 `Distributed` 跨片选版本。[查询封装](verify_shards.py)默认的替换表适合能保证同版同内容的场合。[发布入口](publication.py)则默认 `history=True`，从原始记录检查同版争议。清单只核对身份和版本，不能发现同版本被改了内容。
3. 查询保留账号原有数值上限，显式把读取、叶节点读取、分组、排序、结果和超时的溢出策略设为 `throw`。避免 `group_by_overflow_mode=any` 丢弃后续新键，或 `break` 提前结束。若用户配置禁止覆盖设置或服务器拒绝执行，应暂停发布并核对配置。
4. 在报表作业完成查询和校验后再调用发布接口。需要支持 `query(sql, format, params)` 的客户端，按[双实例入口](verify_container.py)关闭 JSON 的 64 位整数引号。下面代码从实验目录导入，`left` 是协调端，`sealed_rows` 来自独立封账清单。

```python
from publication import stock_for_publication

total = stock_for_publication(left, shop_id=73, manifest=sealed_rows)
# 正常返回后才能交付。total 可以为 0。
```

清单错店、重复、空白、缺键、多键、版本不符、同版冲突或非法状态均阻止发布。无商品的空批次必须另有完整性证据，本入口拒绝直接当零。非空清单中确认在售的数量为零、其余均删除时，可返回 0。

调用方要处理查询失败、传输异常以及输入和清单校验错误。禁止将失败转为 0、使用已收到的前半段或覆盖上一版。保留上一版时要标注旧时点和本次失败。核实分片、水位、报错设置和资源预算后，从头读同一批。若已切换到新水位，重新取配套清单。读操作可以重试，外部发布的幂等和并发控制另行实现。

### 复现命令与证据

使用 Python 3.9+、本机 Docker Unix socket 和已有 `clickhouse/clickhouse-server:22.8` 镜像。从仓库根目录执行。每条命令独立创建随机名称的隔离容器，内有两个真实服务实例，各一片单副本，仅用容器内回环，无宿主端口。`--limits` 先跑原来的版本和合并用例，再用独立的店铺数据验证限额。第二条回归物化视图修复。故障设置只随实验客户端进程传入。

```sh
python3 -B labs/clickhouse-distributed-product-final/verify_container.py --limits
python3 -B labs/clickhouse-distributed-product-final/verify_container.py --repair
```

2026-12-22，macOS 26.5 arm64、Docker Desktop 27.3.1、Linux arm64 容器、ClickHouse 22.8.21.38、Python 3.13.7。[数据、两片断言与接收表](verify_limits.py)的第一批包含 64 个各有 1 件的商品及一个真零商品。第二批把 SKU 1 改为 7，删除 SKU 2，把 SKU 3 改为 3，总数应为 `64 + 6 - 1 + 2 = 71`。核对 `--limits` 退出码为 0，并查看以下输出节选。

```text
PASS baseline: 65 SKUs, batch 1=64, batch 2=71 including a deletion and a live zero
CONTROL any: query succeeded, SKUs=17/65, total=23, pending=0
PASS manifest: partial, stale, missing zero/delete, empty, duplicate and wrong shop blocked
PASS projection: group/read/leaf=158 sort/result=396, only batch 1 retained
PASS history: group/read/leaf=158 sort/result=396, only batch 1 retained
PASS recovery: SKU 2 deleted, SKU 65 live zero, full reread=71, receipts=1:64,2:71
PASS same-version deletion conflict blocked, confirmed live zero + deleted=0
```

- 反例用旧 SQL、`max_rows_to_group_by=2` 和 `group_by_overflow_mode=any`。本次得到 17 个 SKU、23 件，`pending=0`。ClickHouse 按块检查，实际截断位置会变化。用例要求旧查询确实漏行且总数错误，不要求每次恰好 17 行。
- 同样的小额度下，原始表与替换表的分布式入口都拒绝近似结果。分组、读取、叶节点读取各报 158，排序和结果行数各报 396。错误码只对应本次版本和设置，排查要看具体错误信息。超时策略同样已设为抛错，本次未注入超时。
- 在本例把分组数预算设为 200 后，逐 SKU 核对两条路径，确认删除和真零，重读仍为 71。再追加同版删除冲突，即使版本清单匹配，也没有交付第三批。`Memory` 接收表只证明本次成功交付的批次和件数，未验证持久发布、故障切换或外部看板。
- 只使用受控输入。清单由测试数据独立给定，未接真实 DTS 或生成上游水位证明。逐项比较需要相应内存，大店铺分段与并发更新尚未验证。

官方资料见 [22.8 限额定义](https://raw.githubusercontent.com/ClickHouse/ClickHouse/v22.8.21.38-lts/docs/en/operations/settings/query-complexity.md)、[聚合超限处理](https://raw.githubusercontent.com/ClickHouse/ClickHouse/v22.8.21.38-lts/src/Interpreters/Aggregator.cpp)和[分布式聚合对照用例](https://raw.githubusercontent.com/ClickHouse/ClickHouse/v22.8.21.38-lts/tests/queries/0_stateless/00224_shard_distributed_aggregation_memory_efficient_and_overflows.sql)。

<a id="segmented-watermark"></a>

## 分段读库存时源批次推进，怎样避免拼出从未存在过的总数？

**解决什么问题？** 店铺按 SKU 范围分两段核对库存。第一段读到旧批次，第二段读到新批次，两个 SQL 都正常却拼出 16 件。实际旧批次是 12 件，新批次是 11 件。

**怎么使用？** 如果一个查询在资源预算内，优先用单次全局查询，同样按批准水位核对。需要分段时，从独立来源冻结发布批次和全量逐 SKU 清单，把同一个批次参数传给每段 SQL；全部通过后才换报表，任一段失败保留上一版。不要把任一片的最大序号当成到齐凭证。

1. 原始表保留来源批准的批次号 `batch_seq`、稳定店铺/SKU、业务版本、库存及删除标记。例程每片使用普通 MergeTree 留存，Distributed 每段仍扫所有片，同一 SKU 的两个版本可分属不同片。生产来源若是每个分区独立偏移，需保存各来源的截止向量，不能把局部序号直接当作本例全局批次。
2. 每段只添加两个条件：`batch_seq <= {seq:UInt64}` 和 SKU 半开范围。它们必须加在[全局取最高版本](reconcile.sql)之前。批次号是可见输入边界，业务版本决定同一 SKU 的先后；删标先参与最高版本比较。不能用只保留当前行的替换表复算旧批次。
3. 调用 [验证例程中的 candidate](verify_watermark.py)：按同一已批准清单核对每段键、版本、数量和状态。重复相同输入不加件数；同版冲突、漏行、查询超限或不可用均不发布。真实系统需确认 <= 水位的数据已持久可读且不会再变，清单与数据库查询不能同源复制；本例的清单是独立合成的固定预期，未接入审批或 CDC。若迟到数据违反封账承诺，暂停该批次并重对，不改历史版本。
4. 把所有通过的段作为一份草稿。在生产端用单次切换发布指针，不逐段对外显示；例程以进程内变量保留旧版，不提供持久化或多发布者保证。

从仓库根目录在 Linux x86_64 上运行，需 Python 3、curl、tar、sha512sum：

```sh
sh labs/clickhouse-distributed-product-final/verify-watermark.sh
```

2026-12-22，OpenAI 云端 Linux x86_64、ClickHouse 22.8.5.29、两个回环进程/分片。旧批次 10：7+5=12；批次 11 分段间写入，实时混读 7+9=16；固定批次 10 仍为 12。批次 11 只到一笔时拒发，补齐并重复投递一条后为 2+9=11。之后人为制造同版冲突，拒出候选，保留先前通过的 11。未测试真实 DTS、跨片原子快照、复制、持久化发布、保留期或生产性能。

[Distributed 官方文档](https://clickhouse.com/docs/engines/table-engines/special/distributed) · [MergeTree 官方文档](https://clickhouse.com/docs/engines/table-engines/mergetree-family/mergetree) · [22.8.5.29 发行版](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)
