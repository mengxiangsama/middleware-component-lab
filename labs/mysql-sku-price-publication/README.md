# MySQL：商城未定价的 SKU 别混进最低价

**解决什么问题？** 历史礼品 SKU 被关联到商城商品，新增字段读到默认的 0 元和上架；推荐查询把这个 0 当成真价。

**怎么用？** 为商城价单独加发布状态。使用真实、已核准的商城报价进行回填；不拿礼品价当商城价。发布和回填由 MySQL 校验版本，原子更新 SPU、价格、状态与版本。推荐 SQL 只看已发布上架的 SKU。需要缓存公开推荐列表时，另见[按列表版本隔离旧回填](#price-cache)。

1. **迁移和切换。** [夹具](schema.sql)先写旧行，后跑 [扩列](migrate.sql)。旧字段为兼容保留原默认，新状态默认为 PENDING。上线应先盘点所有读写方，确认实际在售老价的来源，填好这些老价的发布状态；启用有门禁的读路径，再允许新老 SKU 的待定迁移扩量。否则旧查询仍可能暴露零价，或新查询因老价未标记而短暂无价。在生产先验证表限制、元数据锁与版本，不能把夹具的 INSTANT 成功视为无阻塞承诺。
2. **查询。** 检查 [READ 查询](verify_price.py)，将 `mall_status` 和 `price_state` 条件都写在 LEFT JOIN 的 ON 中，保留没有可展示价的 SPU。非空零价是合法示例，不要用 `COALESCE(MIN(...),0)` 混淆。
3. **更新。** [LIVE 与 BACKFILL](verify_price.py)都按 SKU 和预期版本更新。回填额外检查 PENDING，只做首次初始化。先由业务确认回填来源和批次；SQL 不自动判断数据是否可信。写入 0 行代表当前操作未写入，按原 SKU 查状态、版本、实际售价；已发布就跳过或核对，不放开条件覆盖。

```sh
sh labs/mysql-sku-price-publication/verify.sh
```

原验证使用非 root Linux x86_64、Python 3.12、pip、curl、dpkg-deb。新版脚本也支持 [macOS arm64](#price-cache)。临时回环实例，无实际商城凭据。2026-12-14 在 OpenAI 托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB／回环 TLS 独立实测：

| 对照 | 三个 SPU 的最低价或更新结果 |
| --- | --- |
| 旧的仅按上架规则（旧行扩列后关联） | 0.00 / 0.00 / 0.00 |
| 对照：过滤价格 ≤0 | 19.99 / 25.99 / NULL，错误排除明确发布的零价 |
| 已发布且上架 | 19.99 / 0.00 / NULL；已发布但下架的 3.50 不参加 |
| 当前发布事务持锁，旧回填确实等待 | 独立连接提交前仍读 19.99；提交后读 17.49；旧回填与重跑都更新 0 行 |
| 第三个 SPU 获得真实价格 | NULL → 29.90 一次；回填重试不改，原礼品价 80.00 不变 |

只验小表扩列、数据库查询和同库并发；不含生产 DDL 负载、完整发布流程、缓存、真实 Mapper 或 Java 空值映射。参见 [InnoDB 在线 DDL](https://dev.mysql.com/doc/refman/8.0/en/innodb-online-ddl-operations.html) 与 [MySQL MIN](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html#function_min)。

<a id="nullable-price-page"></a>

## 有意发布的 0 元排前面，未定价放最后，怎样续页？

**解决什么问题？** 价格升序直接排序时，MySQL 先放 NULL。改用 `COALESCE` 会把未定价伪装成零价；按通常的「价格＋ID」续页又跨不过 NULL 区域。

**怎么用？** 先按 SPU 聚合已发布的价格，再按「是否无价、价格、SPU ID」排序。游标区分「当前页最后一项无价」和「没有游标」：游标存在且价格为零，要按有价分支。若产品明确要求隐藏未定价，直接滤掉该类商品即可，无需在游标里跨分组。

1. [聚合与分页 SQL](verify_page.py)保留真正的 `DECIMAL` 与 SQL NULL。使用 `ORDER BY price IS NULL, price, id`。同价时，以唯一 SPU ID 排出稳定顺序；无价项之间只比较 ID。
2. 后端生成游标时带「是否无价＋价格＋SPU ID」，以及筛选条件的版本或标识，不把客户端的缺省 0 当成有效游标。最后一项有价时，下一页取「更贵、同价且更大 ID、或无价」；最后一项无价时只取「无价且更大 ID」。API 响应保留 `null`，展示为暂无价格。对外 API 的编码、校验和签名并不在例程内。
3. **会变价的列表**：实时游标只能给当前数据一个排序，不保证跨页不重不漏。必须固定浏览结果时，让各请求使用同一已发布快照版本；版本已回收就提示刷新，别悄悄换到新版本。这里的同一只读事务仅用于证明一致快照语义，不建议让一个连接跨用户多次翻页长时间开着。另见[已发布报价版本分页](../../docs/scenarios/box-list-price-view.md#versioned-price-cursor)。

```sh
sh labs/mysql-sku-price-publication/verify.sh --page
```

2026-12-14，OpenAI 托管 Debian 13 x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB／回环 TLS。每页两条：第一段 [2,1] 含真正的零价，第二段 [4,3] 由同价 ¥19.99 进入无价区，第三段 [5,6] 只续无价。变价后，同一游标在实时读重复 2、漏掉新发布 ¥1 的 5；同一 REPEATABLE READ 只读快照保留原来三页。无实际快照发布任务、Redis、MyBatis 或分页性能验证。参见 [MySQL NULL 处理](https://dev.mysql.com/doc/refman/8.0/en/working-with-null.html) 与 [LIMIT 优化和同值排序](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html)。

<a id="nullable-price-dto"></a>

## SQL 无价正确，Java 接口却给「0 元」

**解决什么问题？** 查询中未定价的商品是 SQL NULL，但推荐接口若用 `double` 或把空值兜底成 0，会把「没有可发布价格」显示为免费；全局省略空字段也可能让客户端没法确认状态。

**建议怎么使用？** MySQL 只取已发布且仍上架的最小价；Java DAO 通过 `getBigDecimal` 保留 NULL 和精确金额，不做 `orElse(0)`。在 API 的展示 DTO 明确区分 `PRICED` 与 `UNPRICED`，只在这个必须显式空值的字段覆盖 Jackson 的全局 `NON_NULL`。可在新接口使用下述十进制字符串契约；已有客户端依赖 JSON number 时保留原类型，用可空 `BigDecimal` 和明确状态做兼容升级，不把已有字段直接改成字符串。

1. 用 [SQL](display-price.sql) 从 SPU 左连合格 SKU；过滤条件放在连接上，无价 SPU 仍能留在列表。
2. Java repository 用可空 BigDecimal 栏位，映射到 [展示 DTO](PriceResponse.java)。新接口例：`{"spuId":"2","priceState":"PRICED","displayPrice":"0.00"}` 对比 `{"spuId":"3","priceState":"UNPRICED","displayPrice":null}`。客户端先判状态，再决定是否展示金额；结算应重新核价，不信展示 DTO。
3. 运行：`sh labs/mysql-sku-price-publication/verify.sh --dto`。原验证使用 x86_64 Linux、JDK 21（含 keytool）、Python 3、MySQL 8.0.46、Connector/J 8.4.0、Jackson Databind/Core 3.3.0 与 annotations 2.23。脚本用隔离 MySQL、回环 TLS；复用[依赖清单](../mysql-jackson-box-drilldown/artifacts.txt)并验 SHA-256，无需 Maven 缓存。

2026-12-15：真实 MySQL → Connector/J → DTO → Jackson，再读取实际 JSON 核对字段类型及是否存在。负对照 `getDouble` 将真零、SQL NULL 都读成 0，只有 `wasNull()` 区分。好路径读到 “19.99”、合法 “0.00” 与显式 JSON null；另一个连接尚未提交价格时仍为空，提交后是 “17.49”，下架后又为 null，独立免费商品始终保留 “0.00”。未验证 HTTP、MyBatis 映射、旧前端兼容、缓存和真实结算。

[JDBC ResultSet](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/ResultSet.html) · [Connector/J 类型转换](https://dev.mysql.com/doc/connector-j/en/connector-j-reference-type-conversions.html) · [Jackson 3.3](https://github.com/FasterXML/jackson/wiki/Jackson-Release-3.3)

<a id="price-cache"></a>
## 推荐列表的旧查询晚回来，会盖掉刚发布的新价格吗？

**解决什么问题？** SPU 3 还没定价时，旧请求已开始读库。运营发布 17.49 元，服务清除缓存，新请求也已写回 17.49。若所有结果共用一个键，晚完成的旧查询仍会把价格改回空值。这个例子还保留一个确实免费的商品，方便检查接口有没有把空值当成零。

**建议怎么使用？** 对读多写少、聚合比查一行版本昂贵的固定公开列表，可以用 MySQL 确定读取哪一版，用 Caffeine 复用该版聚合。若不能统一改造写入方或数据库聚合很便宜，直接用[原查询](display-price.sql)更简单。允许短时旧价的展示也可以考虑[提交后失效](../spring-cache-caffeine/README.md)，但需另处理在途查询。本次只对照手工清键与按版本缓存。

### 接到发布与推荐服务

- **写端**　在[原表](schema.sql)和[价格字段](migrate.sql)之外，给这份公开列表建立[版本行](generation.sql)。[PriceCache.publish](PriceCache.java) 在同一事务中按 SKU 预期版本更新，成功才执行 `generation=generation+1`。行锁让不同 SKU 的两个发布者依次推进版本。若把 `MAX(price_version)` 当列表版本，SKU 301 首次发布时自己的版本从 0 变成 1，SKU 102 已是第 1 版，全表最大值不变。
- **读端**　每个请求使用独立主库连接，关闭自动提交，隔离级别为 `REPEATABLE READ`。首次普通读版本建立一致快照，命中直接复用。未命中时将同一连接传给 [PriceResponse.read](PriceResponse.java) 执行聚合，提交后再按该版本写入 Caffeine。换连接、使用另一条读副本或改成逐语句快照都可能混入不同版本的数据。
- **接口**　在同一 JVM 复用下面的 `prices` 实例。配置 `maximumSize(4)` 限制缓存条目数，读旧版的请求可以返回旧版。API 应明确这个观察时点。金额为十进制字符串，未定价仍带 `displayPrice: null`。不要让展示价格直接决定付款金额。

```java
// 初始化一次，query 为 display-price.sql 的内容
var prices = new PriceCache(connection -> PriceResponse.read(connection, query));
// 每次请求读取一次
PriceCache.Page page = prices.read();
String body = PriceResponse.JSON.writeValueAsString(page.cards());
```

本例沿用[夹具](verify_dto.py)的回环 TLS 连接。项目中将 `PriceResponse.db()` 换成业务数据源，用最小权限账户。当前只有一个固定查询，版本号即缓存键。店铺、币种、可见范围、过滤、排序或分页参数不同时应隔离对应结果。访客权益另见[按访客报价](../../docs/scenarios/box-list-price-view.md)。

### 如何运行并核对

2026-12-16 在 macOS 26.5 arm64，OpenJDK 21.0.5、Python 3.13.7、PyMySQL 1.1.2、MySQL Community 8.0.46 InnoDB、Connector/J 8.4.0、Caffeine 3.3.1、Jackson Databind/Core 3.3.0 与 annotations 2.23 上实测。非 root 用户准备包含 javac 和 keytool 的 JDK 21、Python 3 和 pip、curl、tar、shasum 与下载网络。从仓库根运行下列命令。

```sh
sh labs/mysql-sku-price-publication/verify.sh --cache
```

[启动脚本](verify.sh)默认下载并校验 MySQL 发行包、[四个 JDBC 与 JSON 依赖](../mysql-jackson-box-drilldown/artifacts.txt)及 Caffeine JAR。也可把 `LAB_MYSQL_MAC_ROOT`、`LAB_PYMYSQL_DIR`、`LAB_PRICE_JARS` 分别指向同版本 MySQL 程序根目录、Python 驱动目录与五个 JAR 所在目录。仍使用新建的隔离实例。核对退出码 0 和以下输出。

```text
PASS MAX(price_version) stays 1; single key: null -> evict -> 17.49 -> late null
PASS late v1 reads null after v2 commit; new request keeps 17.49; aggregates=2
PASS stale edit rejected; staged 3.50 invisible; rollback keeps v2 and 19.99
PASS unlisting v3: 19.99 / 0.00 / explicit null; repeated read hits v3
PASS missing revision blocks warm read and rolls back SKU; repaired v4, v5 minimum=3.50
PASS second SKU writer waits on revision row; v5 during wait, v7 = 6.75 / 0.00 / 17.49
temporary instance removed
```

同日回归默认模式、`--page` 和 `--dto`，原查询、分页与 JSON 断言通过。上文历史记录保留各自原验证日期。

[并发测试](VerifyPriceCache.java)让第一个读者拿到 v1 后暂停，等第二个读者取得已提交的 v2 才继续执行旧聚合。单键对照在清除后写回新值，再被同一份迟到的旧结果覆盖。按版本读取时 v1、v2 各聚合一次，其后再读 v2 无需第三次聚合。这里统计缓存加载次数，另有独立核对查询。每次读取都经过版本查询，命中也会访问主库。

| 业务操作 | 核对结果 |
| --- | --- |
| 旧编辑再次提交，另一笔降价写入后回滚 | 旧编辑影响 0 行。写者看到 3.50，其他读者仍为 v2 的 19.99，回滚后查库一致。 |
| SKU 301 下架 | v3 第三个商品没有价格，第二个商品保持 0.00。实际序列化并解析 JSON 核对，第二次读取仍能命中整页。 |
| 故意移除版本行 | 已缓存 v3 也拒绝读取。更新 SKU 103 后找不到版本行，整笔回滚。核对原表后人为设置 v4，重新发布得到 v5。 |
| 同时改两个 SKU | 通过 InnoDB 锁等待记录确认第二个写者在版本行的主键上等待。等待中读 v5，两个事务提交后读 v7，三个商品依次是 6.75、0.00 和 17.49。 |

### 失败与限制

同一预期版本重试影响 0 行时，重新核对 SKU 和原操作，不能直接推定上一次成功。死锁或超时要退出整笔事务再做有限重试。提交结果不明时先查可信业务回执。本例没有实现回执、自动重试或重复回源合并。并发冷读可能重复做聚合。单行版本也会让写者排队。

只演示已关联 SKU 改价与上下架。迁移前须让关联改变、批量回填、增删商品等所有影响结果的写入同事务更新版本。若将上面的旧示例直接当成另一条写入路径，会漏更新。版本丢失时停止依赖缓存，先查清已提交状态和已用版本上界。示例已知旧上界为 3，才手工恢复到 4。主库回档后无法证明版本未复用时，应先隔离旧缓存及在途回填，切换可信的新命名空间。未验证回档、多 JVM、跨库、实际前端、生产容量或 Linux 上的新增模式。

[InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [事务隔离](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html) · [锁等待](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html) · [Caffeine 3.3.1 Cache](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/Cache.java) · [返回价格发布场景](../../docs/scenarios/catalog-sku-price-publication.md#price-cache)

<a id="atomic-spu-move"></a>

## 批量调整 SKU 的 SPU 归属，最低价不能显示半批

两件 SKU 互换所属 SPU 且同时改价。旧版 SPU 1/2 最低价为 5.00/7.00，新版应为 8.00/9.00。逐件提交时，第一件先移走就会短暂显示 20.00/7.00；即使每件都单独推进列表版本，半成品仍会被视为已发布。

**接入**：在后台批量发布入口，把每件的 SKU ID、旧版本、目标 SPU 与已确认价格组成一批。单库小批量用一个 InnoDB 事务：先锁公开列表版本行，再按 SKU ID 顺序按旧版本更新归属和价格。任一 SKU 不存在、已下架、版本过期或更新出错，整单回滚；全部成功才将列表版本加一并提交。所有写端统一取锁顺序和推进版本的规则。失败后重读全部待发布记录并让业务重新确认，不能直接换版本盲重试。提交结果不明需查原请求回执；示例仅拒绝旧版本重放，不提供持久回执。大批量不宜长时间锁住同一列表，考虑先建独立版本并在验证后切换指针；此替代未实测。

读端单条最低价 SQL 能保证一条语句内一致。若分别读取版本和聚合，要在同一连接的可重复读只读事务内完成，避免版本与价格来自两次提交。参见[官方一致性读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)和[原最低价 SQL](display-price.sql)。

非 root 的 Linux x86_64 下需 Python 3 / pip、curl、dpkg-deb、sha256sum 及发行件下载网络：

```sh
sh labs/mysql-sku-price-publication/verify-batch.sh
```

**2026-12-17 实测**：隔离 MySQL 8.0.46/InnoDB、PyMySQL 1.1.2、OpenAI 托管 Linux x86_64。[测试](verify_batch.py)对比逐件提交 20.00/7.00、第二件版本过期导致全部回滚（第 1 版 5.00/7.00）、正常提交一次（第 2 版 8.00/9.00）。另一连接在提交前只看到旧价，旧可重复读事务在提交后仍保留旧价；重放不改归属、不升版。未测生产批次大小、并行写者、请求回执、读副本、缓存或结算。

<a id="staged-listing-release"></a>

## SKU 太多想分批准备，如何一次切换推荐页最低价？

**可以分批提交草稿，不要分批修改当前可见版本。** 先用权威全量目录生成预期行数和内容摘要，只有整版核对一致才能按原发布基线切换。小批次能一次事务完成时，用[原表整批发布](#atomic-spu-move)更简单，无需额外持有版本副本。

1. 用 [DDL](staged-release.sql) 建草稿、明细与唯一公开指针。独立可信的目录导出记录预期版号、基线、行数及 SHA-256（按数值 SKU 升序，每行 JSON 数组 `[sku,spu,整数分或null]`，紧凑无空格，ASCII，末尾 LF）。该完整版本含所有可见 SKU，不能把局部更新当全量；摘要不是授权或签名。
2. 后台按小批调用 [stage](staged_release.py)，相同 SKU 与内容可重放，同键异值整批回滚。未封版前可以续交缺行；若误交内容，应弃用该草稿重新构建，不在本例中覆盖。封版在草稿锁下逐页核对行数和摘要，所以相同行数但混入另一 SKU 也不通过。所有写入都必须遵循草稿锁，不能绕开服务直接写已封明细。例程未验证角色与封版数据的长期留存。
3. 在 [publish](staged_release.py) 中锁指针，只有已封草稿且当前版仍等于记录的基线才推进。上一版有并发变更须根据新权威快照重建，不能临时改 expected_active 强发。已成功发布的请求重试不把它重新切回来。假如源价能独立于该发布指针修改，应另外校验源快照或让所有发布共用一次基线约束。
4. [listing](staged_release.py) 单 SQL 按指针查最低价，真正的零与 NULL 保持不同。结算仍需查订单权威价格。本例只证明两个读视图不会混版；跨请求翻页、历史版清理及多副本延迟另验。

从仓库根运行，环境同原 MySQL Lab，使用 Python 3.10+、pip、curl 和对应系统的解包与校验工具：

```sh
sh labs/mysql-sku-price-publication/verify.sh --staged-release
sh labs/mysql-sku-price-publication/verify-batch.sh
```

**2026-12-17 云端实测**：Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。[断言](verify_staged_release.py)覆盖 284 个 SKU 的分页封版、缺行与等量错 SKU 拒绝、异内容分块回滚；各批可见仍为 500/700 分。同基线两候选在真实指针锁上等待，先提交者整版切到 800/900 分、未定价 NULL、免费 0；等待者拒绝，原事务仍见旧版。注入切换回滚后原版未变。没有规模压测、实际推荐接口、缓存、外部源授权或垃圾回收。

官方资料：[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [源码](https://github.com/mysql/mysql-server)。
