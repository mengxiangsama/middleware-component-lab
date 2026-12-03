# Redisson + Valkey + JDBC 拒绝过期持锁者扣库存

## 在项目中解决什么问题

两个发货实例协作扣减同一个 SKU 的可用库存。实例 A 持锁后暂停，租约先到期，实例 B 拿到锁并完成扣减。A 恢复时仍持有早先的业务上下文，可能继续发出请求。`RFencedLock` 为持锁者返回递增的 fencing token，库存数据库用已接受的 token 拒绝迟到写入。[Redisson 锁可靠性与 fencing](https://redisson.pro/docs/data-and-services/locks-and-synchronizers/#lock-reliability-and-fencing)

## 各组件怎么一起用

1. 两个应用实例用独立的 `RedissonClient` 连接同一 Valkey，为同一 SKU 使用同一个锁名。用 `getFencedLock(name)` 取得锁句柄，然后用 `tryLockAndGetToken(等待时间, 租约时间, TimeUnit.SECONDS)` 获取有期限的 token。返回 `null` 时结束本次写入流程。本例用 `remainTimeToLive()` 确认 A 的 2 秒租约实际写入 Valkey。[Redisson Fenced Lock](https://redisson.pro/docs/data-and-services/locks-and-synchronizers/#fenced-lock)
2. 在库存表中保存 `last_fence BIGINT NOT NULL`，新行从 `0` 开始。每次提交库存变化时，在同一条语句里检查 token、库存余量并记录新 token。以下示意使用具名参数，测试用 JDBC 的 `?` 占位符。[H2 UPDATE](https://h2database.com/html/commands.html#update)

   ```sql
   UPDATE inventory
   SET available = available - :quantity, last_fence = :token
   WHERE sku_id = :sku
     AND last_fence < :token
     AND available >= :quantity;
   ```

3. 以更新行数判断是否提交了库存变动。返回 1 表示该行已更新，返回 0 时可以按业务需要查询 SKU、余量和已保存的 token，区分过期请求与其他条件未满足。实验用真实 H2 事务保存库存，A 和 B 各自打开 JDBC 连接。[JDBC 事务](https://docs.oracle.com/javase/tutorial/jdbc/basics/transactions.html)

`last_fence` 比较的是已提交的写入。更大的 token 被数据库接受后，更小的 token 会被拒绝。本例的严格比较让每个 token 在同一行只接受一次更新。Redisson 4.8.0 在 Valkey 中对每把锁的计数键执行 `INCR`，计数键缺失时重新从 `1` 开始。恢复 Valkey 数据或迁移锁键时，要核对 token 序列和库存表中的 `last_fence`，让两者继续对应。[Redisson 4.8.0 实现](https://github.com/redisson/redisson/blob/redisson-4.8.0/redisson/src/main/java/org/redisson/RedissonFencedLock.java) · [Valkey INCR](https://valkey.io/commands/incr/) · [Valkey 持久化](https://valkey.io/topics/persistence/)

## 怎么运行和验证

准备 Java 17、Python 3 和 Docker，从仓库根目录运行。脚本启动按摘要固定的 Valkey 容器，把端口发布到 `127.0.0.1`，再通过 Maven Wrapper 执行 H2 集成测试。退出时清理容器和临时测试输出。[Valkey 9.2.1](https://github.com/valkey-io/valkey/releases/tag/9.2.1) · [Redisson 4.8.0](https://github.com/redisson/redisson/releases/tag/redisson-4.8.0) · [H2 2.5.252](https://github.com/h2database/h2database/releases/tag/version-2.5.252)

```sh
python3 -B -u labs/redisson-fenced-inventory/verify.py
```

2026-12-03 在 macOS 26.5 ARM64、Java 17.0.16、Docker Engine 27.3.1、Valkey 9.2.1、Redisson 4.8.0 和 H2 2.5.252 上，两次独立运行通过。

| 阶段 | 实测结果 |
| --- | --- |
| A 获取锁后暂停 | 拿到 token `1`，查到剩余租约 `1999 ms`。 |
| 租约到期后 B 获取锁并扣减 3 件 | 拿到 token `2`，JDBC 更新并提交 1 行。 |
| A 恢复，携带 token `1` 尝试扣减 2 件 | 余量足够，token `1` 小于已保存的 `2`，数据库更新 0 行。 |
| 重新查询库存 | `available = 7`，`last_fence = 2`。 |
