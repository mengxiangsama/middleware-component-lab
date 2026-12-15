# 批量复制 SKU：原 ID 加 10，不能用条码猜源行

**解决什么？** 19 位 ID 经过 JavaScript 浮点可能失真；相同条码可能有多个不同 SPU 或报价。复制时必须分别解决算术精度和商品身份。

**建议怎么用？** 用十进制字符串输出预览，绑定租户和显式源 SKU ID。确认后用 MySQL 事务写目的行及批次回执。已有目标而无同操作回执就整批拒绝，不覆盖；同请求重放读原回执。若新流程没有固定偏移要求，改用分配新 ID 并保留映射；供货方只给条码且命中多候选时先待人工选 SKU。

[步骤、运行与证据](../../labs/mysql-sku-copy/README.md) · [Node 精确运算](../../labs/mysql-sku-copy/plan.mjs) · [MySQL 事务](../../labs/mysql-sku-copy/verify_copy.py)。真实 MySQL 8.0.46 与 Node 验证长 ID 回读、同码两候选、冲突回滚及原批重放；未验证任何真实目录、店铺或生产导入。展示最低价是[另一个场景](catalog-sku-price-publication.md)。
