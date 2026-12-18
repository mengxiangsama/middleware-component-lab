# 批量复制 SKU：原 ID 加 10，不能用条码猜源行

**解决什么业务问题？** 19 位 ID 经过 JavaScript 浮点可能失真；相同条码可能有多个不同 SPU 或报价。复制时必须分别解决算术精度和商品身份。

**建议怎么使用？** 用十进制字符串输出预览，绑定租户和显式源 SKU ID。先问清确认的是编号映射还是整批报价。只确认编号时，按写入时的商城价复制。承诺按预览价导入时，用[保存预览和锁后验版](#reviewed-copy)。已有目标而无同操作回执就整批拒绝，不覆盖；同请求重放读原回执。若新流程没有固定偏移要求，改用分配新 ID 并保留映射；供货方只给条码且命中多候选时先待人工选 SKU。

[步骤、运行与证据](../../labs/mysql-sku-copy/README.md) · [Node 精确运算](../../labs/mysql-sku-copy/plan.mjs) · [MySQL 事务](../../labs/mysql-sku-copy/verify_copy.py)。2026-12-15，Linux x86_64、MySQL 8.0.46 与 Node.js 24.24.0 验证长 ID 回读、同码两候选、冲突回滚及原批重放；未验证任何真实目录、店铺或生产导入。展示最低价是[另一个场景](catalog-sku-price-publication.md)。

<a id="reviewed-copy"></a>

## 运营预览了两件商品，复制为礼品前第二件改了价，能否整批停下？

**解决什么业务问题？** 两个同条码 SKU 已明确选定，预览第二件商城价为 9200 分，确认前变成 8900 分。只核对编号会按 8900 分复制。如果业务要求操作者看到并批准实际写入的价格，就要让旧预览失效，第一件也不能先落库。

**建议怎么使用？** 选用 [Node.js 精确编号计划](../../labs/mysql-sku-copy/plan.mjs) 和 [MySQL 预览与确认](../../labs/mysql-sku-copy/preview.py)。如果接受写入时的最新价格，使用上方[原入口](../../labs/mysql-sku-copy/verify_copy.py)即可。复制本身不发布列表价格，也不根据条码猜源 SKU。

1. 在批量复制服务保存租户、操作号、源与目标编号、源修订、SPU、条码和价格。操作者核对期间不持有锁。确认时带上原操作号和预览号，不接收客户端改写的价格。
2. 按[基础表](../../labs/mysql-sku-copy/schema.sql)和[修订表及触发器](../../labs/mysql-sku-copy/preview.sql)准备同库环境。确认事务先看回执，再按源编号顺序锁行核对。变更过即整批 STALE，改回原价或删除后同号重建也要换操作号重新预览。成功重试直接读旧回执。
3. 在仓库根运行 `sh labs/mysql-sku-copy/verify.sh --preview`。见[运行条件、接入样例、核账 SQL](../../labs/mysql-sku-copy/README.md#reviewed-copy)和[真实锁等待与失败断言](../../labs/mysql-sku-copy/verify_preview.py)。改价先提交时写入 0 件。确认先提交时两次点击只复制一批，目标为 7500 和 8900 分，源价随后涨到 9700 分。

2026-12-18，macOS arm64，Node.js 22.16.0、MySQL 8.0.46 InnoDB。已验证锁等待、目标冲突、超时重试及提交后应用中断。前提是所有源写入维护同一份修订历史。未验真实审批、回档、跨库或生产迁移。
