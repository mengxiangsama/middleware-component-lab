# 商城订单拆成多个包裹，如何按原订单行分配？

**解决什么业务问题？** 商城订单要保留 SKU、价格和数量快照，又想复用原有发货系统。单有订单头 ID 并不能知道包裹装的是哪条明细；同 SKU 不同价或分次发货时，按 SKU 关联会连重复，甚至发超该行原数量。

**建议怎么使用？** 订单和发货是两个生命周期。订单行保留不可变 ID，包裹只记录分配给原行的数量；支付和折扣不能从包裹反推。仓储系统原来按背包/礼品发货，可以复用仓储流程，不要将假背包 ID 填进商城发货。

| 方案 | 适用条件和取舍 | 证据 |
| --- | --- | --- |
| 复用已有发货明细的订单行键 | 每条商城明细已能可靠指向一条原行，且数量是本实际包裹分配量；更少表，但仍要防跨域和超量 | 等价建模选择；本轮未验证任何现网表 |
| 保留原发货链路，商城新增订单行分配 | 既有明细只能标识奖品/背包，或一个订单要拆包；可保留原明细语义，需要多一层关联及对账 | [MySQL 8.0.46 联调例程](../../labs/mysql-shipment-line-allocation/README.md) |
| WMS 跨库 | 发货系统独立部署，MySQL 本地分配不能原子提交外部效果；需发货意图、消息幂等和原引用对账 | [发货 Outbox](shipment-outbox-event.md)和[原引用查单](carrier-create-unknown.md)分别参考；下文已验同库分配＋合成回环查询，未接外部 WMS |

接入 Java 发货服务：鉴权和核对可履约订单 → 按原行组装同一个包裹的分配 → 一个短事务核对包裹和租户/订单、更新余量并写分配 → 提交后另行确认真实出库。原请求重复或结果未知用原键和内容恢复。包裹列表的数量和费用另走[发货头分页](shipment-header-pagination.md)，不要把上面每件的分配额当成实付。

从仓库根运行 `sh labs/mysql-shipment-line-allocation/verify.sh`。[事务](../../labs/mysql-shipment-line-allocation/check.py) · [建表](../../labs/mysql-shipment-line-allocation/schema.sql) · [核对 SQL](../../labs/mysql-shipment-line-allocation/parcel-values.sql)。实测原行 3 件 ¥28、错按 SKU 得 ¥54，最后一件只有一个分配成功，另验重放、行范围及整包回滚。未执行承运商、老表迁移或真实支付。取消未交运包裹参见下节。


<a id="cancel-unhanded-parcel"></a>
## 取消未交运包裹：只退该包裹占的原订单行

**解决什么问题？** 同一 SKU 可能在两条原订单行上。一个还没交运的包裹取消时，必须准确释放它占用的两条明细，不影响其他包裹；取消重试也不能多退，交运状态不明不能当没发。

**建议怎么使用？** 取消和交运入口先锁同一包裹。取消先赢，按不可变原行明细释放余量、将包裹标成取消，原明细保留审计；交运开始先赢，已承诺发出的包裹继续占用，取消不释放，另走原引用对账。状态和数量都在同一 InnoDB 事务提交。

[例程与实际争锁](../../labs/mysql-shipment-line-allocation/README.md#cancel-unhanded-parcel) · [事务代码](../../labs/mysql-shipment-line-allocation/lifecycle.py)。MySQL 8.0.46 实测两个方向都发生真实锁等待；取消放回 2 件，重放不多放，重新组包用新身份。只验同库取消/交运门禁，不证明真实的下单、撤单、库存退款或承运商状态。


<a id="handoff-original-reference"></a>
## 运单创建回包丢失：只查原承运引用，不退原订单行

**解决什么问题？** 重新组好的包裹已用两条原行各 1 件。发了承运创建请求却断线时，仓库既不能把包裹当未发释放余量，也不能换个号码再建。

**建议怎么使用？** MySQL 同事务保存包裹门禁、原承运引用和预期件数，提交后才发送。接手连接从数据库查原引用；未找到或回执不匹配时维持待核对，取消继续不释放。准确的回执只更新「运单已创建」，不更新实际已交运。外部查询不要占着数据库锁；写回前再锁包裹校验并拒绝覆盖已保存的不同号码。

[最小运行和结果](../../labs/mysql-shipment-line-allocation/README.md#handoff-original-reference) · [真实 MySQL＋回环 HTTP 代码](../../labs/mysql-shipment-line-allocation/handoff_http.py)。实际断开后仅 1 次创建、3 次只读查询；404 和错误件数不推进，完全匹配才保存运单，两件都保持占用。不证明任一真实承运商的查询协议、物流状态或撤销。

<a id="child-waybill-signoff"></a>

## 子母单只签一件，按原行显示部分到货

**建议**：商城订单行与物理包裹分配保持独立；运单号码只负责找包裹，不计算商品数量。仅有分组号不能自动把全部包裹设为签收，除非真实承运合同明确它代表该范围；没有历史包裹分配则保留未知。

[接入和实测](../../labs/mysql-shipment-line-allocation/README.md#child-waybill-signoff) · [标签与签收表](../../labs/mysql-shipment-line-allocation/carrier-label.sql) · [MySQL 断言](../../labs/mysql-shipment-line-allocation/verify_waybill.py)。真实 MySQL 8.0.46 验证合成子单、重复、分组、最后一件依次为 2、2、2、3，别名不多算。未验证任何外部承运商的签收语义或 B 站部分发货协议。

<a id="order-fulfillment-milestones"></a>

## 订单头怎么分清首发、发齐与取消余量？

按原订单行核对已交运数量，只接受物理交运事实，不把运单创建计成发货。首次交运取所有已确认事实的最早发生时间；只有原订件数全发才设置全部发齐时间。尾件取消包裹会继续待发，尾件订单行正式取消可以结单但不是全发。接在订单详情读取端，先逐行核对数量，再汇总，不用总量抵消一行超发。

[MySQL 运行和实测](../../labs/mysql-shipment-line-allocation/README.md#order-fulfillment-milestones) · [按行汇总 SQL](../../labs/mysql-shipment-line-allocation/fulfillment-summary.sql)。未验证生产承运事件、SLA 或历史订单迁移；原头字段含义须由产品先确认。

<a id="scoped-label-identity"></a>

## 运单号相同或复用，迟到签收不能认最新包裹

运单号是展示和查找线索，不是全局身份。保存并核对可信的承运商、签约账号、原签发引用与原运单号；找不到唯一可信原签发时入待核对，不猜最新包裹。MySQL 同事务写事件回执与包裹状态，商品数量继续来自原订单行分配。

[接入与实测](../../labs/mysql-carrier-label-identity/README.md) · [启动](../../labs/mysql-carrier-label-identity/verify.sh) · [表结构](../../labs/mysql-carrier-label-identity/schema.sql) · [事务断言](../../labs/mysql-carrier-label-identity/verify_label.py)。MySQL 8.0.46 实测合成旧签发、同号范围隔离、冲突及前导零；没有联调真实渠道或验证其是否复用号码。
