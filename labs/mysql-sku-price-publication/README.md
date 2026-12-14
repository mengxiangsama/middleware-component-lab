# MySQL：商城未定价的 SKU 别混进最低价

**解决什么问题？** 历史礼品 SKU 被关联到商城商品，新增字段读到默认的 0 元和上架；推荐查询把这个 0 当成真价。

**怎么用？** 为商城价单独加发布状态。使用真实、已核准的商城报价进行回填；不拿礼品价当商城价。发布和回填由 MySQL 校验版本，原子更新 SPU、价格、状态与版本。推荐 SQL 只看已发布上架的 SKU。

1. **迁移和切换。** [夹具](schema.sql)先写旧行，后跑 [扩列](migrate.sql)。旧字段为兼容保留原默认，新状态默认为 PENDING。上线应先盘点所有读写方，确认实际在售老价的来源，填好这些老价的发布状态；启用有门禁的读路径，再允许新老 SKU 的待定迁移扩量。否则旧查询仍可能暴露零价，或新查询因老价未标记而短暂无价。在生产先验证表限制、元数据锁与版本，不能把夹具的 INSTANT 成功视为无阻塞承诺。
2. **查询。** 检查 [READ 查询](verify_price.py)，将 `mall_status` 和 `price_state` 条件都写在 LEFT JOIN 的 ON 中，保留没有可展示价的 SPU。非空零价是合法示例，不要用 `COALESCE(MIN(...),0)` 混淆。
3. **更新。** [LIVE 与 BACKFILL](verify_price.py)都按 SKU 和预期版本更新。回填额外检查 PENDING，只做首次初始化。先由业务确认回填来源和批次；SQL 不自动判断数据是否可信。写入 0 行代表当前操作未写入，按原 SKU 查状态、版本、实际售价；已发布就跳过或核对，不放开条件覆盖。

```sh
sh labs/mysql-sku-price-publication/verify.sh
```

需要非 root Linux x86_64、Python 3.12、pip、curl、dpkg-deb。临时回环实例，无实际商城凭据。2026-12-14 在 OpenAI 托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB／回环 TLS 独立实测：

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
3. 运行：`sh labs/mysql-sku-price-publication/verify.sh --dto`。需要 x86_64 Linux、JDK 21（含 keytool）、Python 3、MySQL 8.0.46、Connector/J 8.4.0、Jackson Databind/Core 3.3.0 与 annotations 2.23。脚本用隔离 MySQL、回环 TLS；复用[依赖清单](../mysql-jackson-box-drilldown/artifacts.txt)并验 SHA-256，无需 Maven 缓存。

2026-12-15：真实 MySQL → Connector/J → DTO → Jackson，再读取实际 JSON 核对字段类型及是否存在。负对照 `getDouble` 将真零、SQL NULL 都读成 0，只有 `wasNull()` 区分。好路径读到 “19.99”、合法 “0.00” 与显式 JSON null；另一个连接尚未提交价格时仍为空，提交后是 “17.49”，下架后又为 null，独立免费商品始终保留 “0.00”。未验证 HTTP、MyBatis 映射、旧前端兼容、缓存和真实结算。

[JDBC ResultSet](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/ResultSet.html) · [Connector/J 类型转换](https://dev.mysql.com/doc/connector-j/en/connector-j-reference-type-conversions.html) · [Jackson 3.3](https://github.com/FasterXML/jackson/wiki/Jackson-Release-3.3)
