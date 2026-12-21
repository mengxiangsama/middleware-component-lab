# 商城可选规格与加购 SKU 要分开查

**解决什么问题？** 用户只选白色，可选尺码是 45、46；45 即使是唯一有库存的，也不能由系统替用户选择。筛选过的规格行计数仅证明包含关系，不能保证选齐。

**建议怎么使用？** 商品详情先找部分规格兼容项，提示还要选哪一轴。加购时校验当前商品的必选轴各选一项、值确实属于该轴，匹配 SKU 的完整集合；同组合多报价必须指定报价 SKU。没有规格的商品可用显式空数组加唯一默认 SKU，省略规格或用不完整输入不自动猜。

| 方案 | 适用条件 |
| --- | --- |
| MySQL 按允许规格和值精确匹配 | 已有关系映射表，详情和加购用不同模式；下面已实测。 |
| 写入时用规范化组合键 | 同组合只允许一个 SKU，读写频繁；适合在导入和发布时阻止重复。本轮未验证组合键迁移。 |
| 前端提交 SKU ID | 不用再按文字猜规格；服务端仍核对 SKU 属于商品、租户、选定组合与发布版本，再验当前上架、库存。 |

接入购物车服务先校验完整选择再核对可售性；详情候选和库存提示本身不能替代加购或预留。SKU ID 的复制见[另一个场景](catalog-sku-copy-identity.md)。[MySQL 运行与验证](../../labs/mysql-sku-spec-resolution/README.md) · [兼容与精确模式 SQL](../../labs/mysql-sku-spec-resolution/resolve.sql)。2026-12-15 原版仅在 MySQL 8.0.46 上验证选规格和可售性。

<a id="cart-add"></a>
## 选了白色 45，商家把同一个 SKU 改成 46，重试会加错吗？

**建议先确认加购是否占库存。** 普通购物车只记购买意向时，把用户看到的版本和选择一起交给购物车服务。一次加购的重发共用请求号。已经成功就返回当时的回执，第一次到达但版本过期就提示重新选择。按当前 SKU 编号直接合并会把旧尺码和新尺码混为一行。

| 业务动作 | 方案与取舍 |
| --- | --- |
| 只在商品页筛选规格 | 复用前面的兼容查询。不会写购物车，也不能保证下次仍然有货 |
| 增加 N 件，暂不占库存 | 推荐[同库加购与回执](../../labs/mysql-sku-spec-resolution/README.md#cart-add)。按买家和商品加锁，换取规格、数量和回执一致。热点商品要评估锁等待 |
| 加购就要为用户留货 | 查[限时预留与回执](cart-hold-quantity.md#stock-receipt)。要另外管理归还和到期，不能把普通购物车当成预留凭证 |
| 到结算才竞争最后一件 | 查[下单库存事务](checkout-stock-reservation.md)。结算时重验规格、价格与库存，普通加购成功不保证下单成功 |

1. 在[商品表](../../labs/mysql-sku-spec-resolution/schema.sql)旁增加[购物车根行、明细和回执](../../labs/mysql-sku-spec-resolution/cart.sql)。先预建买家根行，所有购物车写入口都锁同一根行。请求号只对认证租户和买家有效。
2. [加购入口](../../labs/mysql-sku-spec-resolution/cart.py)独立开启事务。先比对原回执的完整参数，再对新请求锁商品、验版、[精确选规格](../../labs/mysql-sku-spec-resolution/selection.py)、锁 SKU 复查可售性。规格发布方也须先锁商品，改映射与递增版本同事务完成。
3. 同版同 SKU 累加，保留当时的轴值 ID，行和回执一起提交。`view` 标记过期版本要求重选，不能拿新版映射替换旧选择。提交结果未知时用原号和相同参数在主库重试。不同请求号代表不同动作，无法合并两次独立点击。

从仓库根目录运行下方命令。需本机 Docker、预置的官方 `mysql:8.4` 镜像和 Python 3.10+ 环境中的 `PyMySQL==1.1.2`。临时安装驱动和完整输出见[环境准备与核对](../../labs/mysql-sku-spec-resolution/README.md#cart-add)。

```sh
python3 -B -u labs/mysql-sku-spec-resolution/verify_docker.py
```

**验证范围**　2026-12-19 在 macOS arm64、MySQL 8.4.13、PyMySQL 1.1.2 上用[本机容器](../../labs/mysql-sku-spec-resolution/verify_docker.py)两次跑通[并发与恢复断言](../../labs/mysql-sku-spec-resolution/check_cart.py)。发布先完成，旧请求没有新增行。加购先完成，同号并发得到 `added + replay + conflict`，换版后 45 和 46 各一件，原 45 需重选。回执写失败时明细回滚，重发回执数量 2、当前数量 3、库存仍为 4。另复现旧事务混读新版本和旧映射的误判，见 [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html)。丢响应是提交后忽略结果，未测真实网络中断、前端、跨库预留或扣款。历史和本轮验证见[维护记录](../maintenance-log.md)。

<a id="cart-generation"></a>

## 清空开了新购物车，旧加购还会加进来吗？

**解决什么业务问题？** 买家刚清空普通购物车，旧的成功重试和首次迟到的新请求同时进来。只比较商品规格版本，不能判断它们是不是针对新车。

**建议怎么使用？** 另传购物车代次。清空明细与代次递增同事务；已成功的请求回原历史数量，不写新车；旧代尚无回执则拒绝刷新。商品版本仍负责确认尺码，新车代次不替代规格校验，也不代表预占库存。

运行 `sh labs/mysql-sku-spec-resolution/verify.sh --rollover`。2026-12-21 托管 Linux、MySQL 8.0.46 实测清空回滚保留旧件数、实际等锁后旧请求拒绝、历史回执仍为 2 件而新车只有 1 件，库存未变。见[依赖、流程和运行](../../labs/mysql-sku-spec-resolution/README.md#cart-generation)与[验证代码](../../labs/mysql-sku-spec-resolution/verify_rollover.py)。仅合成普通购物车，未验既有回执迁移、实际结算和网络断线。

<a id="cart-receipt-archive"></a>

## 清掉热表里的旧加购回执，重试如何拿回当时的数量？

**解决什么业务问题？** 普通购物车已换代，旧回执需要移出热表。如果重试只查当前明细或热表，就无法确认旧操作成功。

**建议怎么使用？** 若热表和历史表同在 MySQL，保留同一原请求键和内容，两表共同提供查回。归档和加购都锁买家根行，移回执用单事务；用新购物车代次拒绝首次迟到请求，不替代原回执。没有必要拆表时先用一张，跨库和永久清除不套用本例。

运行 `sh labs/mysql-sku-spec-resolution/verify.sh --receipt-archive`。[依赖、流程、核对](../../labs/mysql-sku-spec-resolution/README.md#cart-receipt-archive) · [验证代码](../../labs/mysql-sku-spec-resolution/verify_receipt_archive.py)。2026-12-21 MySQL 8.0.46 托管 Linux 实测：归档回滚不丢原回执；并发重试真正等锁，迁移后返回旧 2 件，新车仍 1 件，双表异常重复停写。未验证跨库、真实保留策略或发货/下单。

<a id="switch-cart-sku"></a>

## 缺货 A 换成购物车里已有的 B，要加几件？

**解决什么业务问题？** A 缺货 2 件要换成同商品的 B，B 已有 3 件。直接覆盖会少算，原请求重试会重复加，旧行删除重建后还可能误换新行。

**建议怎么使用？** MySQL 同库先查原请求回执，再锁活动车和原行 ID/版本。A 缺货但仍上架可换，A 下架则按此政策拒绝。合并量为 5，目标库存不足则两行保留；通过后更新 B、删除 A、保存原结果，一起提交。只改购买意向，不扣库存。

运行 `sh labs/mysql-cart-switch-sku/verify.sh`。[依赖、接入及核对](../../labs/mysql-cart-switch-sku/README.md) · [Java/JDBC 实测](../../labs/mysql-cart-switch-sku/Verify.java)。2026-12-21 在托管 Linux 用 MySQL 8.0.46、Connector/J 8.4.0 测到 B5 只生成一次，回执失败保持原明细，旧行删后重建不接受旧换规格请求。未接线上定价、结算或客户端。
