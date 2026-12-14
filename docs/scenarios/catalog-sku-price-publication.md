# 商城 SKU 补价格时，推荐页最低价为什么变成 0 元？

**解决什么业务问题？** 老 SKU 扩字段后默认商城价 0、默认上架。一旦提前关联到 SPU，即使另一件实际卖 ¥19.99，推荐页只按上架算最低价也会显示 ¥0。

**建议怎么使用？** 将「价格已确认发布」与「是否上架」分开。MySQL 只对关联到该 SPU、仍上架、已发布的 SKU 取 `MIN`。有意发布的零价可保留（前提是产品规则允许）；完全没有可显示价格时保留 `NULL`，接口不要转成零。

| 方案 | 适用与取舍 | 证据 |
| --- | --- | --- |
| 只按上架取最低价，或过滤所有 0 | 前者会混入未定价 SKU；后者只适用于确认禁用零价的系统，但仍不能代替发布状态 | [反例实测](../../labs/mysql-sku-price-publication/README.md) |
| 发布标志 + 版本化回填 + 已发布集合取最低价 | 对已有零价默认的表，不用先区分零的来源就能让未完成的行不参加展示；须安排旧价确认和读写切换 | [MySQL 实测与命令](../../labs/mysql-sku-price-publication/README.md) · [测试代码与查询](../../labs/mysql-sku-price-publication/verify_price.py) |
| 使用可空的新商城价，并发布时联合校验上架 | 新表或能改读写契约时可避免用 0 作占位符；仍要定义草稿、版本与权威价格 | 本例未验证可空字段迁移，不能假定旧客户端能读空 |

接入位置：发布服务把 SPU 关联、商城价、上架状态和版本一笔写入；回填仅填「仍待确认且版本未变」的 SKU；推荐列表从已发布集合取价。排队回填影响 0 行就重新读版本，不能盲换版本强写。商品报价与库存结算是不同检查；会员券排序见[列表按当前访客报价](box-list-price-view.md)。

`sh labs/mysql-sku-price-publication/verify.sh` 在 MySQL 8.0.46 真实扩列和行锁等待中复现：¥19.99 不被占位 0 压低，明确发布的 ¥0 保留，未定价为 NULL，旧回填无法覆盖更新价 ¥17.49。无生产价格迁移、MyBatis/DTO 映射、缓存或结算联调。

<a id="nullable-price-page"></a>

## 价格升序翻页，真正的 0 元在前、未定价在最后

先聚合，再按「是否无价 → 实际价格 → SPU ID」排序。用带类型的游标分别处理有价和无价，别把空价转成零或用一个普通的价格区间跨过去。要求跨页一致时固定报价版本；同一实时 SQL 无法约束两次请求之间的发布顺序。

[SQL、运行命令及前后对照](../../labs/mysql-sku-price-publication/README.md#nullable-price-page) · [可运行代码](../../labs/mysql-sku-price-publication/verify_page.py)。MySQL 8.0.46 实测真正零价和无价分别保留、同价不丢、续页跨进无价区；发布变价后的实时游标可能重漏，同一只读快照保持原结果。未验分布式快照、真实 API 或性能。

<a id="nullable-price-dto"></a>

## 推荐接口区分真正免费和未定价

**建议**：MySQL 返回可空 DECIMAL，Java 用可空 BigDecimal，不将 NULL 读成基础类型零。展示 DTO 单独表达 `UNPRICED` 与 `PRICED`；若 API 约定显式 null，独立保护该字段免被全局非空过滤。已有客户端不应直接换金额字段类型。

[接入、命令及验证范围](../../labs/mysql-sku-price-publication/README.md#nullable-price-dto) · [聚合 SQL](../../labs/mysql-sku-price-publication/display-price.sql) · [Java/Jackson 代码](../../labs/mysql-sku-price-publication/PriceResponse.java)。真实 MySQL 8.0.46、Connector/J 8.4.0、Jackson 3.3.0 验证 ¥19.99、免费 ¥0.00 和未定价 null；价格发布提交后才可见，下架恢复未定价。未验 HTTP、现有 MyBatis/前端映射或缓存。
