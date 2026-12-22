# 订单表即时加列，为什么普通查询也开始等？

**解决什么问题？** 新版要读发货状态。旧事务读过订单后未结束，即时加列仍可能等待拿表元数据锁，后到的普通查询也开始排队。

**怎么使用？** 先验目标表支持 MySQL InnoDB 的 `ALGORITHM=INSTANT`。用专用迁移连接的 `lock_wait_timeout` 限制单次锁获取的等待，超时查实际结构，等旧事务正常释放后再重试。确认旧读写路径与新默认值后再放新版。若不支持即时加列，另安排发布窗口或评估变更工具，不接受悄悄回退。

MySQL 8.0.46 实测：迁移返回 1205 后，旧事务仍开着，后到普通查询已恢复。释放旧事务后加列成功，旧订单和旧写法新建的订单都读到 PENDING。[接入与运行](../../labs/mysql-instant-ddl-metadata-lock/README.md) · [实测断言](../../labs/mysql-instant-ddl-metadata-lock/check.py)。[Flyway 订单迁移](../../labs/flyway/README.md)是 H2 独立实验，不能替代本次 MySQL 锁验证。
